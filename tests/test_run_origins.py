"""What a prediction run is said to be when the write names only its origin."""

from __future__ import annotations

import pytest

from visiofirm.core.actor import Actor
from visiofirm.services.runs import infer_kind, infer_model

PERSON = Actor(user_id=1)


@pytest.mark.parametrize(
    ("origin", "kind", "model"),
    [
        ("model:yolo26n.pt", "manual", "yolo26n.pt"),
        ("model:a:b", "manual", "a:b"),
        ("model:", "manual", "model"),
        ("tracker:sam2", "track", "sam2"),
        ("tracker:", "track", "tracker"),
        ("agent:claude", "agent", "agent"),
        ("import", "import", "import"),
        ("human", "manual", "manual"),
        ("", "manual", "manual"),
        ("my-script", "manual", "my-script"),
    ],
)
def test_the_kind_and_the_model_come_from_the_origin(origin: str, kind: str, model: str) -> None:
    assert (infer_kind(origin, PERSON), infer_model(origin, PERSON)) == (kind, model)


def test_what_an_agent_writes_is_an_agents_run_whatever_it_says() -> None:
    agent = Actor(user_id=1, kind="agent")
    assert (infer_kind("model:yolo26n.pt", agent), infer_model("model:yolo26n.pt", agent)) == (
        "agent",
        "agent",
    )
