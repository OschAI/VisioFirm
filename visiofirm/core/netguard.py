"""Addresses the server never sends a request to on someone's behalf.

Webhooks and LLM endpoints are addresses people type in, so the server must
not be talked into reaching a cloud's metadata service, which hands out the
machine's credentials. Loopback and private addresses are a caller's decision:
a local receiver or model is an ordinary thing to name on a self-hosted install.

A name can lead elsewhere a moment after it was checked, so checking an address
someone types in (:func:`refused`) only tells them early. What protects is the
transport each request goes through: it looks the name up once, checks every
address, and connects to one of those.

For a request to an address somebody saved, here or in a plugin: keep what
:func:`leads_inside` says when it is saved, and send with :func:`client`, whose
``local`` is what was kept. The name may then never move into the server's own
network, and one that was there from the start keeps working.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import urllib.request
from collections import Counter
from collections.abc import Iterable

import httpx

Address = ipaddress.IPv4Address | ipaddress.IPv6Address

# Cloud services that answer at an ordinary-looking address; the usual
# 169.254.169.254 is link-local and refused as such.
METADATA = frozenset(
    ipaddress.ip_address(address)
    for address in (
        "fd00:ec2::254",  # AWS
        "fd20:ce::254",  # Google Cloud
        "100.100.100.200",  # Alibaba Cloud
        "168.63.129.16",  # Azure
        "192.0.0.192",  # Oracle Cloud
    )
)
METADATA_NAMES = frozenset({"metadata", "metadata.google.internal", "instance-data"})


def host_of(url: str) -> str:
    """The host a request to ``url`` goes to, as the HTTP client reads the address."""
    return httpx.URL(url).raw_host.decode("ascii").lower().rstrip(".")


def _literal(host: str) -> Address | None:
    """The address ``host`` spells, in any form the resolver takes: 0xa9fea9fe and 2852039166 are one too."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.inet_aton(host))
    except OSError:
        return None


def addresses_of(host: str) -> list[Address]:
    """Where ``host`` leads now; nothing when it does not resolve."""
    spelled = _literal(host)
    if spelled is not None:
        return [spelled]
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return [ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in found]


# How a network without IPv4 reaches it: NAT64 puts the IPv4 address in the last 32 bits.
NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def _carried(address: Address) -> Address:
    """The IPv4 address an IPv6 one stands for, if it does."""
    if not isinstance(address, ipaddress.IPv6Address):
        return address
    if address in NAT64:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address.ipv4_mapped or address.sixtofour or address


def _refused(address: Address) -> bool:
    address = _carried(address)
    return not address.is_loopback and (
        address in METADATA
        or address.is_link_local
        or address.is_multicast
        or address.is_unspecified
        or address.is_reserved
    )


# Between a provider and its customers, and what private overlay networks use.
SHARED = ipaddress.IPv4Network("100.64.0.0/10")
SITE_LOCAL = ipaddress.IPv6Network("fec0::/10")  # what private IPv6 networks had before fc00::/7


def is_local(address: Address) -> bool:
    """Whether it is this machine or a private network."""
    address = _carried(address)
    return address.is_loopback or address.is_private or address in SHARED or address in SITE_LOCAL


def leads_inside(url: str) -> bool | None:
    """Whether ``url`` leads to this machine or a private network now; None when it leads nowhere yet."""
    found = addresses_of(host_of(url))
    return any(map(is_local, found)) if found else None


class AddressRefused(httpx.ConnectError):
    """The host leads to an address no request may go to; nothing was sent."""


def _checked(url: str, *, local: bool = True) -> list[Address]:
    """Where ``url`` leads now, if every one of its addresses may be sent to."""
    host = host_of(url)
    found = addresses_of(host)
    if host in METADATA_NAMES or any(map(_refused, found)):
        raise AddressRefused("The host leads to a disallowed address")
    if not local and any(map(is_local, found)):
        raise AddressRefused("The host leads to a private address, where it did not when it was saved")
    return found


def refused(url: str) -> bool:
    """Whether no request may go to ``url``: its host is, spells or resolves to a refused address."""
    try:
        _checked(url)
    except (AddressRefused, httpx.InvalidURL):  # the client would refuse an invalid one as well
        return True
    return False


# ------------------------------------------------------------------ connecting
def _proxy_for(url: httpx.URL) -> str | None:
    """The proxy the environment sets for ``url``."""
    # The host alone as well: NO_PROXY names an IPv6 address without the brackets a URL has.
    if any(map(urllib.request.proxy_bypass, (url.netloc.decode("ascii"), url.host))):
        return None
    proxies = urllib.request.getproxies()
    proxy = proxies.get(url.scheme) or proxies.get("all")
    return proxy if not proxy or "://" in proxy else f"http://{proxy}"


def _in_turn(found: Iterable[Address]) -> list[Address]:
    """Each address once, IPv6 and IPv4 by turns: where one of them leads nowhere, the other is tried next."""
    seen: Counter[int] = Counter()
    place: dict[Address, int] = {}
    for address in dict.fromkeys(found):
        seen[address.version] += 1
        place[address] = seen[address.version]
    return sorted(place, key=place.__getitem__)


def _requests(request: httpx.Request, *, local: bool, proxied: bool) -> list[httpx.Request]:
    """``request`` once for each address it may go to, to be tried in order.

    Each names its address in place of the host, which stays in the Host header
    and is what TLS asks for (SNI) and holds the certificate to. A proxy connects
    by itself and looks the name up again, so it is given the name.
    """
    found = _checked(str(request.url), local=local)
    if proxied:
        return [request]
    if not found:
        raise httpx.ConnectError("The host name does not resolve")
    name = request.url.raw_host.decode("ascii")
    return [
        httpx.Request(
            request.method,
            request.url.copy_with(host=str(address)),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": name},
        )
        for address in _in_turn(found)
    ]


class CheckedTransport(httpx.BaseTransport):
    """Connects only to an address that was checked for this very request.

    With ``local`` false, this machine and private networks are refused as well.
    """

    def __init__(self, url: str, *, local: bool = True) -> None:
        self._local = local
        self._proxy = _proxy_for(httpx.URL(url))
        self._inner = httpx.HTTPTransport(proxy=self._proxy)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        *others, last = _requests(request, local=self._local, proxied=self._proxy is not None)
        for attempt in others:
            try:
                return self._inner.handle_request(attempt)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue  # nothing was sent
        return self._inner.handle_request(last)

    def close(self) -> None:
        self._inner.close()


def client(url: str, *, local: bool, timeout: float, follow_redirects: bool = False) -> httpx.Client:
    """A client for ``url`` whose every connection, a redirect's too, goes to an address checked for it."""
    return httpx.Client(
        transport=CheckedTransport(url, local=local), timeout=timeout, follow_redirects=follow_redirects
    )


class AsyncCheckedTransport(httpx.AsyncBaseTransport):
    """:class:`CheckedTransport` for an :class:`httpx.AsyncClient`."""

    def __init__(self, url: str, *, local: bool = True) -> None:
        self._local = local
        self._proxy = _proxy_for(httpx.URL(url))
        self._inner = httpx.AsyncHTTPTransport(proxy=self._proxy)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        *others, last = await asyncio.to_thread(
            _requests, request, local=self._local, proxied=self._proxy is not None
        )
        for attempt in others:
            try:
                return await self._inner.handle_async_request(attempt)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue  # nothing was sent
        return await self._inner.handle_async_request(last)

    async def aclose(self) -> None:
        await self._inner.aclose()
