"""Webhooks and LLM endpoints connect to the very address that was checked, on every attempt.

A name may lead elsewhere a moment later (DNS rebinding). ``names`` answers each lookup
in turn, and everything it leads to is a receiver on this machine, the "forbidden" one included.
"""

from __future__ import annotations

import datetime
import errno
import ipaddress
import json
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import webhooking
from webhooking import last_delivery, new_hook, new_project, save, wait_delivery

from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
from visiofirm.agent import llm
from visiofirm.core import netguard
from visiofirm.errors import InferenceFailed
from visiofirm.services.webhooks import sending

pytestmark = pytest.mark.slow

install = webhooking.install

GOOD, OTHER, SILENT = "127.0.0.1", "127.0.0.2", "127.0.0.3"
COMPLETION = {"choices": [{"message": {"content": "ready"}}], "data": [{"id": "small"}]}


class Place:
    """A receiver on one address of this machine: what it was sent, as (Host header, path)."""

    def __init__(self, address: str, port: int = 0, context: ssl.SSLContext | None = None) -> None:
        self.received: list[tuple[str, str]] = []
        self.statuses: list[int] = []
        place = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                place.received.append((self.headers["Host"], self.path))
                answer = json.dumps(COMPLETION).encode()
                self.send_response(place.statuses.pop(0) if place.statuses else 200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST  # noqa: N815

            def log_message(self, *args: object) -> None:
                return

        self.server = ThreadingHTTPServer((address, port), Handler)
        self.server.handle_error = lambda *args: None  # a refused certificate is the client's to report
        if context is not None:
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def places():
    """The receiver names lead to, and the one on the same port that nothing may reach."""
    good = Place(GOOD)
    try:
        other = Place(OTHER, good.port)
    except OSError as exc:
        good.close()
        if exc.errno != errno.EADDRNOTAVAIL:
            raise
        pytest.skip(f"this system has no {OTHER}: macOS sets up 127.0.0.1 alone")
    yield good, other
    good.close()
    other.close()


class Names:
    """Each name's answers, one per lookup; the last one stands."""

    def __init__(self) -> None:
        self.answers: dict[str, list[list[str]]] = {}
        self.lookups: list[str] = []

    def resolve(self, host, port, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in self.answers:
            self.lookups.append(name)
            left = self.answers[name]
            found = left.pop(0) if len(left) > 1 else left[0]
        else:
            ipaddress.ip_address(name)  # no test looks up a real name
            found = [name]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, int(port or 0))) for address in found]


@pytest.fixture
def names(monkeypatch) -> Names:
    known = Names()
    monkeypatch.setattr(socket, "getaddrinfo", known.resolve)
    for variable in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(variable, raising=False)
        monkeypatch.delenv(variable.upper(), raising=False)
    return known


@pytest.fixture
def forbidden(monkeypatch) -> None:
    """Treat the other receiver as a metadata service, so that the tests never call a real one."""
    monkeypatch.setattr(netguard, "_refused", lambda address: str(address) == OTHER)


def _webhook(url: str) -> None:
    assert sending.post(url, content=b"{}", headers={}).status_code == 200


def _endpoint(url: str) -> llm.Provider:
    return llm.Provider(name="Local", base_url=url, model="small")


def _completion(url: str) -> None:
    assert llm.complete(_endpoint(url), [{"role": "user", "content": "hi"}]).content == "ready"


def _models(url: str) -> None:
    assert llm.list_models(_endpoint(url)) == ["small"]


senders = pytest.mark.parametrize("send", [_webhook, _completion, _models])


@senders
def test_a_request_goes_to_the_address_that_was_checked(names, places, send):
    good, other = places
    names.answers["moving.test"] = [[GOOD], [OTHER]]
    send(f"http://moving.test:{good.port}/v1")
    assert [host for host, _ in good.received] == [f"moving.test:{good.port}"]
    assert other.received == [] and names.lookups == ["moving.test"]


@senders
def test_one_refused_address_among_several_refuses_them_all(names, places, forbidden, send):
    good, other = places
    names.answers["mixed.test"] = [[GOOD, OTHER]]
    with pytest.raises((httpx.ConnectError, InferenceFailed)):
        send(f"http://mixed.test:{good.port}/v1")
    assert good.received == other.received == []


@senders
def test_an_address_that_does_not_answer_gives_way_to_the_next(names, places, send):
    good, _ = places
    names.answers["several.test"] = [[SILENT, GOOD]]
    send(f"http://several.test:{good.port}/v1")
    assert len(good.received) == 1 and names.lookups == ["several.test"]


def test_the_families_take_turns():
    found = [ipaddress.ip_address(a) for a in ("2001:db8::1", "2001:db8::2", "192.0.2.1", "2001:db8::1")]
    assert [str(a) for a in netguard._in_turn(found)] == ["2001:db8::1", "192.0.2.1", "2001:db8::2"]


def test_each_retry_of_a_delivery_checks_the_address_it_connects_to(
    install, names, places, forbidden, monkeypatch
):
    monkeypatch.setenv("VISIOFIRM_WEBHOOK_BACKOFF", "0,0,0")
    good, other = places
    client = install["client"]
    folder = new_project(client)
    names.answers["hook.test"] = [[GOOD]]
    hook = new_hook(client, folder, f"http://hook.test:{good.port}/cb")

    # The name moves between the attempts: the second one is sent nowhere.
    names.answers["hook.test"], names.lookups = [[GOOD], [OTHER]], []
    good.statuses = [503]
    save(client, folder)
    done = wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])
    assert (done["status"], done["attempts"]) == ("failed", 1) and "disallowed" in done["error"]
    assert good.received == [(f"hook.test:{good.port}", "/cb")] and other.received == []
    assert names.lookups == ["hook.test"] * 2

    # It moves while an attempt is being made: the checked address gets it, and the next ones as well.
    names.answers["hook.test"], names.lookups = [[GOOD], [GOOD], [OTHER]], []
    good.received.clear()
    good.statuses = [503]
    save(client, folder)
    done = wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])
    assert (done["status"], done["attempts"], len(good.received)) == ("success", 2, 2)
    assert other.received == [] and names.lookups == ["hook.test"] * 2


@pytest.fixture
def administrator(install):
    """The fixture's owner, who is an administrator by default only as the first account."""
    from visiofirm.accounts.administrators import admins, set_admins

    before = admins()
    set_admins([get_user_by_username(install["owner"]).id])
    yield
    set_admins(before)


def test_an_ordinary_users_endpoint_cannot_move_into_the_local_network(install, administrator, names, places):
    good, _ = places
    client = install["client"]
    if get_user_by_username("outsidellm") is None:
        create_user("Out", "Side", "outsidellm", "outsidellm@hook.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username("outsidellm").id)
    headers = {"Authorization": f"Bearer {key}"}
    body = {"name": "Mine", "base_url": f"http://model.test:{good.port}/v1", "model": "small"}
    names.answers["model.test"] = [["8.8.8.8"]]  # only looked up, never called
    made = client.post("/agent/providers", json=body, headers=headers)
    assert made.status_code == 201, made.text
    names.answers["model.test"] = [[GOOD]]
    path = f"/agent/providers/{made.json()['id']}"
    tried = client.post(f"{path}/test", headers=headers)
    assert tried.status_code == 200 and not tried.json()["ok"] and "private address" in tried.json()["reason"]
    served = client.get(f"{path}/models", headers=headers)
    assert served.status_code == 502 and served.json()["error"] == "endpoint_failed"
    assert good.received == []

    # An administrator's may be local, as when it is added.
    made = client.post("/agent/providers", json=body)
    assert client.post(f"/agent/providers/{made.json()['id']}/test").json()["ok"]
    assert good.received == [(f"model.test:{good.port}", "/v1/chat/completions")]


NAT64 = "64:ff9b::"


@pytest.mark.parametrize(
    ("carried", "refused", "local"),
    [
        ("808:808", False, False),  # 8.8.8.8
        ("a9fe:a9fe", True, False),  # 169.254.169.254
        ("e000:1", True, False),  # 224.0.0.1
        ("7f00:1", False, True),  # 127.0.0.1
        ("a00:1", False, True),  # 10.0.0.1
    ],
)
def test_an_address_behind_nat64_is_judged_by_the_ipv4_one_it_carries(names, carried, refused, local):
    names.answers["six.test"] = [[f"{NAT64}{carried}"]]
    assert netguard.refused("http://six.test/v1") is refused
    assert netguard.refused(f"http://[{NAT64}{carried}]/v1") is refused
    if not refused:
        assert netguard.is_local(ipaddress.ip_address(f"{NAT64}{carried}")) is local


def test_a_public_name_with_a_nat64_address_stays_usable(names):
    names.answers["both.test"] = [["8.8.8.8", f"{NAT64}808:808"], ["8.8.8.8", f"{NAT64}a9fe:a9fe"]]
    assert [netguard.refused("http://both.test/v1") for _ in range(2)] == [False, True]


@pytest.mark.parametrize("exempt", ["::1", "[::1]", "localhost,127.0.0.1,::1"])
def test_no_proxy_covers_an_ipv6_address_with_or_without_brackets(names, monkeypatch, exempt):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("no_proxy", exempt)
    assert netguard._proxy_for(httpx.URL("http://[::1]:8080/v1")) is None
    assert netguard._proxy_for(httpx.URL("http://[::2]:8080/v1")) == "http://127.0.0.1:9"


@pytest.fixture
def certified(tmp_path, monkeypatch) -> ssl.SSLContext:
    """A server context for secure.test, whose certificate this process trusts."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "secure.test")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("secure.test")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = tmp_path / "secure.pem"
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + certificate.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
    return context


@senders
def test_https_names_the_host_and_checks_its_certificate(names, certified, send):
    asked: list[str | None] = []
    certified.sni_callback = lambda _socket, name, _context: asked.append(name)
    place = Place(GOOD, context=certified)
    try:
        names.answers |= {"secure.test": [[GOOD], [OTHER]], "wrong.test": [[GOOD]]}
        send(f"https://secure.test:{place.port}/v1")
        assert asked == ["secure.test"] and place.received[0][0] == f"secure.test:{place.port}"
        with pytest.raises((httpx.ConnectError, InferenceFailed)) as refused:
            send(f"https://wrong.test:{place.port}/v1")
        assert "CERTIFICATE_VERIFY_FAILED" in f"{refused.value} {getattr(refused.value, 'context', '')}"
        assert asked == ["secure.test", "wrong.test"] and len(place.received) == 1
    finally:
        place.close()


@senders
def test_a_proxy_from_the_environment_is_used_and_still_checked(names, places, forbidden, monkeypatch, send):
    proxy, direct = places
    monkeypatch.setenv("http_proxy", f"http://{GOOD}:{proxy.port}")
    names.answers |= {"far.test": [[GOOD]], "bad.test": [[OTHER]]}
    send("http://far.test/v1")
    # The proxy is asked by name: it looks the name up itself.
    ((host, target),) = proxy.received
    assert host == "far.test" and target.startswith("http://far.test/v1")
    with pytest.raises((httpx.ConnectError, InferenceFailed)):
        send("http://bad.test/v1")
    assert len(proxy.received) == 1 and direct.received == []

    monkeypatch.setenv("no_proxy", "far.test")
    send(f"http://far.test:{proxy.port}/v1")
    assert proxy.received[1][1].startswith("/v1")
