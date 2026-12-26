"""What of the SDK can be pickled comes back as it was; the rest says why not. No token is ever in a pickle."""

from __future__ import annotations

import copy
import pickle

import pytest
from pydantic import BaseModel

from visiofirm import schemas, sdk
from visiofirm.schemas.security import TokenCreated
from visiofirm.sdk import AsyncClient, AsyncProject, Client, Project
from visiofirm.sdk._async import records as awaited
from visiofirm.sdk._sync import records as blocking
from visiofirm.sdk.config import Credentials, ServerLogin
from visiofirm.sdk.models import Record, record

NAMES = ["Image", "Video", "Queue", "Track", "Run", "Incident"]
KINDS = [getattr(blocking, name) for name in NAMES] + [getattr(awaited, f"Async{name}") for name in NAMES]
each = pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)


def tied(kind: type[Record]) -> Record:
    """One as a project, or the administrator's part, gives it."""
    client_type, project_type = (
        (AsyncClient, AsyncProject) if kind.__name__.startswith("Async") else (Client, Project)
    )
    client = client_type("http://vf.test", api_key="vfp_SECRET")
    found = kind.model_construct(id=1)
    return found.bind(client.admin if kind.__name__.endswith("Incident") else project_type(client, "Cars"))


def test_every_answer_with_methods_is_looked_at():
    found = {
        kind
        for module in (blocking, awaited)
        for kind in vars(module).values()
        if isinstance(kind, type) and issubclass(kind, Record) and kind is not Record
    }
    assert {kind for kind in found if not issubclass(kind.__bases__[-1], Record)} == set(KINDS)


@each
@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_an_answer_on_its_own_comes_back_as_it_was(kind, protocol):
    """``Image`` came back as the schema's ``ImageOut``, without its methods."""
    alone = kind.model_construct(id=1)
    again = pickle.loads(pickle.dumps(alone, protocol))
    assert type(again) is kind and again.model_dump(warnings=False) == alone.model_dump(warnings=False)


@each
def test_an_answer_tied_to_a_project_says_why_it_cannot_be_pickled(kind):
    found = tied(kind)
    for one in (found, [found]):
        with pytest.raises(TypeError, match=r"model_dump\(\)") as refused:
            pickle.dumps(one)
        assert kind.__name__ in str(refused.value) and "SECRET" not in str(refused.value)
    assert type(copy.copy(found)) is kind  # a copy in this process stays tied


@pytest.mark.parametrize("client_type", [Client, AsyncClient])
def test_no_client_nor_what_holds_one_puts_its_token_in_a_pickle(client_type):
    client = client_type("http://vf.test", api_key="vfp_SECRET")
    project = (AsyncProject if client_type is AsyncClient else Project)(client, "Cars")
    for held in (client, project, client.job("j1"), client.admin, client.me, project.tasks, project.columns):
        with pytest.raises(TypeError, match="connection") as refused:
            pickle.dumps(held)
        assert "SECRET" not in str(refused.value)


def test_stored_tokens_are_not_pickled():
    with pytest.raises(TypeError, match="token"):
        pickle.dumps(Credentials(servers={"http://vf.test": ServerLogin(token="vfp_SECRET")}))


def test_what_a_script_makes_can_be_pickled():
    box = sdk.Box("car", 1, 2, 3, 4)
    again = pickle.loads(pickle.dumps(box))
    assert again == box and type(again) is type(box)


SECRETS = [
    schema
    for schema in vars(schemas).values()
    if isinstance(schema, type)
    and issubclass(schema, BaseModel)
    and {"token", "secret", "api_key"} & {*schema.model_fields}
]


@pytest.mark.parametrize("schema", [TokenCreated, *SECRETS])
def test_an_answer_that_is_a_secret_is_not_pickled(schema):
    """What ``create_token`` gives holds the token itself."""
    with pytest.raises(TypeError, match="secret") as refused:
        pickle.dumps(record(schema).model_construct(token="vfp_SECRET"))
    assert "SECRET" not in str(refused.value)
