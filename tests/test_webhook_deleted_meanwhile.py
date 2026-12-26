"""A webhook or its project goes at the moment something is to be stored for it."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation
from in_between import between, tried

from visiofirm import events
from visiofirm.db import webhooks
from visiofirm.db.engine import atomic
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.webhook_deliveries import queue
from visiofirm.domain import SetupType
from visiofirm.errors import NotFound
from visiofirm.schemas.webhooks import WebhookCreate
from visiofirm.services.webhooks import endpoints, queueing

ADDRESS = WebhookCreate(url="https://hooks.example.com/x", events=["*"])


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    name = f"Hooked{uuid.uuid4().hex[:8]}"
    kind = SetupType.BOUNDING_BOX
    return ProjectRepository.create(tmp_path / name, name=name, setup_type=kind, org_id=ensure_organisation())


def test_a_save_stands_when_the_webhook_that_hears_of_it_is_deleted(repo: ProjectRepository) -> None:
    hook = endpoints.create_webhook(ADDRESS, org_id=ensure_organisation(), project_id=repo.project_id).id

    def save() -> list[int]:
        with atomic():
            repo.classes.add(["car"])
            event = events.Event(
                action="annotations.saved",
                project_id=repo.project_id,
                org_id=ensure_organisation(),
                target=None,
                details={},
            )
            return queueing.on_event(event)

    between(save, "FROM webhook", lambda: webhooks.remove(hook))
    assert webhooks.listening(ensure_organisation(), repo.project_id) == []
    assert repo.classes.names() == ["car"]


def test_nothing_is_queued_for_a_webhook_that_is_gone() -> None:
    with pytest.raises(NotFound):
        queue(987654321, event="image.updated", event_id="1", payload="{}")


def test_a_webhook_of_a_project_deleted_meanwhile_is_refused(repo: ProjectRepository) -> None:
    organisation, project_id = ensure_organisation(), repo.project_id
    repo.delete()
    made = tried(lambda: endpoints.create_webhook(ADDRESS, org_id=organisation, project_id=project_id))()
    assert isinstance(made, NotFound)
