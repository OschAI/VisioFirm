"""An address is shown without what is secret in it, wherever it is shown."""

from __future__ import annotations

import json
import logging
import timeit
from pathlib import Path

import httpx
import pytest

from visiofirm import Client
from visiofirm.config import Settings
from visiofirm.core.addresses import shown, shown_in
from visiofirm.errors import Unreachable
from visiofirm.observability.bundle import about
from visiofirm.observability.logs import ConsoleFormatter, JsonFormatter
from visiofirm.observability.redact import redact

SECRET = "hunter2"
WITH_A_SECRET = [
    "redis://ada:hunter2@h/0",
    "redis://:hunter2@h/0",
    "redis://hunter2@h",
    "redis://ada:pa/hunter2@h/0",
    "redis://ada:pa?hunter2@h/0",
    "redis://ada:pa#hunter2@h/0",
    "redis://ada:pa@hunter2@h/0",
    "redis://h/0?password=hunter2",
    "redis://h/0?password=hunter2@x",
    "redis://h/0?password=x@hunter2",
    "redis://h/0&password=x@hunter2",
    "redis://h/0&password=hunter2",
    "postgresql+psycopg://h/x?user=u@corp&password=hunter2",
    "postgresql+psycopg://h/x?user=u%40corp&password=hunter2",
    "postgresql+psycopg://h/x%3Fuser=u%40corp&password=hunter2",
    "https://h/t?hunter2",
    "https://h/t#hunter2",
    "https://ada:hunter2%40h/x",
    "https://ada%40corp:hunter2",
    "https://ada%40corp:1234hunter2/x",
    "https://ada:hunter2",
    "https://ada:hunter2/x",
    "http://ada:hunter2@[h",
    "HTTPS://ada:hunter2@h/x",
    "ada:hunter2@h/x",
    "ada:hunter2",
]


@pytest.mark.parametrize("address", WITH_A_SECRET)
def test_the_secret_in_an_address_is_not_shown(address: str) -> None:
    assert SECRET not in shown(address)
    assert shown(shown(address)) == shown(address)
    if "://" in address:
        said = redact(f"Cannot reach {address} (try again), or ask")
        assert SECRET not in said and said.startswith("Cannot reach ") and said.endswith("or ask")


@pytest.mark.parametrize(
    ("address", "said"),
    [
        ("http://localhost:8000", "http://localhost:8000"),
        ("https://labels.example/a/b", "https://labels.example/a/b"),
        ("http://[::1]:8000/x", "http://[::1]:8000/x"),
        ("https://h/trace/{trace_id}", "https://h/trace/{trace_id}"),
        ("sqlite+pysqlite:////data/visiofirm.db", "sqlite+pysqlite:////data/visiofirm.db"),
        ("postgresql+psycopg://vf:hunter2@db:5432/vf", "postgresql+psycopg://***@db:5432/vf"),
        ("postgresql://one:5432,two:5432/vf?sslmode=require", "postgresql://one:5432,two:5432/vf?***"),
        ("redis://h/0?password=hunter2@x", "redis://***"),
        ("localhost:6379/0", "***"),
    ],
)
def test_the_rest_of_an_address_is_shown(address: str, said: str) -> None:
    assert shown(address) == said


def test_the_sentence_around_an_address_stays() -> None:
    said = "See https://labels.example/x, or (http://localhost:8000). At http://h:1: refused"
    assert shown_in(said) == said


@pytest.mark.parametrize("word", ["a", "a-", "a://", "a://@", "a://%40?", "a://a:"])
def test_it_takes_time_that_grows_with_the_text(word: str) -> None:
    def took(times: int) -> float:
        text = word * times
        return min(timeit.repeat(lambda: shown_in(text), number=1, repeat=3))

    assert took(40_000) < 8 * took(10_000) + 0.01


def test_a_server_that_does_not_answer_is_named_without_its_password() -> None:
    with Client("http://u:hunter2@127.0.0.1:1", retries=0) as client:
        assert SECRET not in repr(client)
        with pytest.raises(Unreachable) as raised:
            client.me()
    assert SECRET not in f"{raised.value.detail} {raised.value.context}"


@pytest.mark.parametrize("formatter", [JsonFormatter(), ConsoleFormatter()])
def test_no_password_is_logged(formatter: logging.Formatter) -> None:
    try:
        raise httpx.InvalidURL("No port in redis://ada:hunter2@h")
    except httpx.InvalidURL as exc:
        info = (httpx.InvalidURL, exc, exc.__traceback__)
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "At %s", ("https://h/?key=hunter2",), info)
    said = formatter.format(record)
    assert SECRET not in said and "https://h/?***" in said and "InvalidURL" in said


@pytest.mark.parametrize("address", WITH_A_SECRET)
def test_no_password_is_in_the_bundle(address: str, tmp_path: Path) -> None:
    settings = Settings(cache_dir=tmp_path, redis_url=address, trace_url=address)
    assert SECRET not in json.dumps(about(settings))
