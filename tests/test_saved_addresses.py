"""An address saved while it led outside is not called once it leads to the server's own network."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import test_checked_addresses
import webhooking
from sqlalchemy import insert, select, update
from test_checked_addresses import GOOD, Place
from webhooking import last_delivery, new_hook, new_project, save, wait_delivery

from visiofirm.accounts.administrators import admins, set_admins
from visiofirm.accounts.user import create_user, get_user_by_username
from visiofirm.agent import llm, providers
from visiofirm.core import netguard
from visiofirm.core.actor import Actor, acting_as
from visiofirm.db import saved_addresses
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import llm_provider, organisation, webhook
from visiofirm.errors import InferenceFailed

pytestmark = pytest.mark.slow

install = webhooking.install
names = test_checked_addresses.names
OUTSIDE = "8.8.8.8"  # only looked up, never called


@pytest.fixture
def inside():
    """A service on the server's own network."""
    found = Place(GOOD)
    yield found
    found.close()


@pytest.fixture
def people(install):
    """The install's administrator, and the owner of an organisation who is not one."""
    before = admins()
    if get_user_by_username("orgowner") is None:
        create_user("Org", "Owner", "orgowner", "orgowner@hook.test", "pw-long-enough", "acme")
    administrator = get_user_by_username(install["owner"]).id
    set_admins([administrator])
    yield administrator, get_user_by_username("orgowner").id
    set_admins(before)


def _org_id() -> int:
    with connection() as conn:
        return conn.execute(select(organisation.c.id).order_by(organisation.c.id).limit(1)).scalar_one()


def _organisation_endpoint(url: str, saved_by: int) -> llm.Provider:
    """As a plugin saves one: it belongs to no user."""
    with acting_as(Actor(user_id=saved_by, channel="web")):
        made = providers.create(
            None, name="Ours", base_url=url, model="small", api_key=None, vision=False, org_id=_org_id()
        )
    return next(each for each in providers.org_providers([_org_id()]) if each.id == made)


def test_a_webhook_that_moves_inside_is_not_called(install, names, inside):
    client = install["client"]
    folder = new_project(client)
    names.answers["hook.test"] = [[OUTSIDE]]
    hook = new_hook(client, folder, f"http://hook.test:{inside.port}/cb")
    names.answers["hook.test"] = [[GOOD]]
    save(client, folder)
    done = wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])
    assert done["status"] == "failed" and "disallowed" in done["error"] and inside.received == []

    # Saved again by somebody who sees where it leads now, it is a local receiver like any other.
    assert client.patch(f"/webhooks/{hook['id']}", json={"url": hook["url"]}).status_code == 200
    save(client, folder)
    done = wait_delivery(client, hook["id"], last_delivery(client, hook["id"])["id"])
    assert done["status"] == "success" and len(inside.received) == 1


@pytest.mark.parametrize("whose", ["organisation", "administrator"])
def test_an_endpoint_that_moves_inside_is_not_called(people, names, inside, whose):
    administrator, _ = people
    names.answers["model.test"] = [[OUTSIDE]]
    url = f"http://model.test:{inside.port}/v1"
    if whose == "organisation":
        endpoint = _organisation_endpoint(url, administrator)
    else:
        made = providers.create(
            administrator, name="Mine", base_url=url, model="small", api_key=None, vision=False
        )
        endpoint = next(each for each in providers.user_providers(administrator) if each.id == made)
    names.answers["model.test"] = [[GOOD]]
    with pytest.raises(InferenceFailed) as refused:
        llm.list_models(endpoint)
    assert "private address" in refused.value.detail and inside.received == []


def test_an_administrators_local_endpoint_keeps_working(people, names, inside):
    administrator, owner = people
    names.answers["ollama.test"] = [[GOOD]]
    url = f"http://ollama.test:{inside.port}/v1"
    assert llm.list_models(_organisation_endpoint(url, administrator)) == ["small"]
    # One that is not running yet, such as a container that starts later.
    names.answers["ollama.test"] = [[]]
    later = _organisation_endpoint(url, administrator)
    from_owner = _organisation_endpoint(url, owner)
    names.answers["ollama.test"] = [[GOOD]]
    assert llm.list_models(later) == ["small"]
    with pytest.raises(InferenceFailed):
        llm.list_models(from_owner)
    # An owner of an organisation who does not administer the server cannot vouch for a local address.
    assert _organisation_endpoint(url, owner).inside is False


def test_a_redirect_into_the_own_network_is_not_followed(names, inside, monkeypatch):
    """For a plugin that follows redirects: each one is checked as the first address is."""

    class Redirecting(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(302)
            self.send_header("Location", f"http://intranet.test:{inside.port}/secret")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirecting)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        names.answers |= {"tool.test": [[GOOD]], "intranet.test": [[GOOD]]}
        # Both are on this machine here: the first is taken for a public one.
        url = f"http://tool.test:{server.server_address[1]}/"
        lookup = netguard._checked
        monkeypatch.setattr(
            netguard, "_checked", lambda asked, *, local: lookup(asked, local=local or "tool.test" in asked)
        )
        with netguard.client(url, local=False, timeout=5, follow_redirects=True) as client:
            with pytest.raises(netguard.AddressRefused):
                client.get(url)
        assert inside.received == []
        with netguard.client(url, local=True, timeout=5, follow_redirects=True) as client:
            assert client.get(url).status_code == 200
        with netguard.client(url, local=False, timeout=5) as client:
            assert client.get(url).status_code == 302
    finally:
        server.shutdown()
        server.server_close()


def test_what_was_saved_before_is_looked_up_once_at_the_start(install, names):
    names.answers |= {"out.test": [[OUTSIDE]], "in.test": [["10.0.0.7"]], "gone.test": [[]]}
    with transaction() as conn:
        conn.execute(update(webhook).values(inside=False))
        made = [
            conn.execute(
                insert(webhook).values(org_id=_org_id(), url=f"http://{name}/cb", secret="x", enabled=False)
            ).inserted_primary_key[0]
            for name in ("out.test", "in.test", "gone.test")
        ]
        conn.execute(update(llm_provider).values(inside=False))
    saved_addresses.settle()
    with connection() as conn:
        found = dict(conn.execute(select(webhook.c.id, webhook.c.inside)).all())
    assert [found[each] for each in made] == [False, True, None]


def test_addresses_shared_between_a_provider_and_its_customers_are_local(names):
    names.answers["overlay.test"] = [["100.64.3.4"]]
    assert netguard.leads_inside("http://overlay.test/") is True
    assert netguard.leads_inside("http://100.128.0.1/") is False
    assert netguard.leads_inside("http://[fec0::7]/") is True  # site-local, the older private range
    with (
        pytest.raises(netguard.AddressRefused),
        netguard.client("http://overlay.test/", local=False, timeout=1) as c,
    ):
        c.get("http://overlay.test/")
    assert issubclass(netguard.AddressRefused, httpx.ConnectError)  # what a caller handles anyway
