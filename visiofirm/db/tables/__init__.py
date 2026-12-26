"""The database schema, as one dialect-neutral definition.

SQLAlchemy Core -- not the ORM. The repository still writes its own queries;
Core is here to render them for whichever dialect is configured, and to give
Alembic something to diff against. VisioFirm runs on SQLite with no
configuration and on PostgreSQL when a deployment outgrows a single file, and
both come from this file.

Everything lives in one database. Before 1.4 each project carried its own
SQLite file, which made "list the projects this account may open" a directory
walk and cross-project questions unanswerable. A ``project_id`` column answers
both, and is the only shape PostgreSQL could have taken anyway.

A module per feature defines its tables on the one ``metadata`` of
:mod:`visiofirm.db.tables.base`, and names those of others only in foreign
keys. All of them are importable from here, the ones that only plugins use
included: installing a plugin gains features, not a migration.
"""

from __future__ import annotations

from visiofirm.db.tables.accounts import users
from visiofirm.db.tables.agent import (
    agent_message,
    agent_schedule,
    agent_session,
    custom_tool,
    llm_provider,
    llm_usage,
)
from visiofirm.db.tables.analytics import annotation_time
from visiofirm.db.tables.annotations import annotation, annotation_flag, annotation_save
from visiofirm.db.tables.audit import audit_event
from visiofirm.db.tables.base import _now, metadata
from visiofirm.db.tables.classes import class_change_request, project_class, taxonomy
from visiofirm.db.tables.columns import column_value, project_column
from visiofirm.db.tables.comments import comment_mention, image_comment
from visiofirm.db.tables.guide import guide_ack, guide_quiz, guide_version, quiz_attempt
from visiofirm.db.tables.images import depth_map, image, image_embedding
from visiofirm.db.tables.incidents import incident, incident_event
from visiofirm.db.tables.labels import project_schema, template
from visiofirm.db.tables.organisations import invitation, membership, organisation
from visiofirm.db.tables.projects import project, project_member
from visiofirm.db.tables.responses import item_response
from visiofirm.db.tables.runs import evaluation, prediction_decision, prediction_run, run_prediction
from visiofirm.db.tables.security import (
    access_token,
    oauth_client,
    oauth_code,
    passkey,
    recovery_code,
    service_account,
    sign_in_attempt,
    sso_identity,
    user_session,
    user_totp,
)
from visiofirm.db.tables.sets import annotation_set, set_annotation
from visiofirm.db.tables.settings import platform_setting
from visiofirm.db.tables.tasks import project_task
from visiofirm.db.tables.versions import (
    annotation_blob,
    branch_entry,
    dataset_commit,
    dataset_ref,
    merge_request,
    mr_approval,
    mr_comment,
)
from visiofirm.db.tables.videos import frame, timeline_item, video, video_track
from visiofirm.db.tables.webhooks import webhook, webhook_delivery
from visiofirm.db.tables.workflow import image_claim, review_assignment

__all__ = [
    "_now",
    "access_token",
    "agent_message",
    "agent_schedule",
    "agent_session",
    "annotation",
    "annotation_blob",
    "annotation_flag",
    "annotation_save",
    "annotation_set",
    "annotation_time",
    "audit_event",
    "branch_entry",
    "class_change_request",
    "column_value",
    "comment_mention",
    "custom_tool",
    "dataset_commit",
    "dataset_ref",
    "depth_map",
    "evaluation",
    "frame",
    "guide_ack",
    "guide_quiz",
    "guide_version",
    "image",
    "image_claim",
    "image_comment",
    "image_embedding",
    "incident",
    "incident_event",
    "invitation",
    "item_response",
    "llm_provider",
    "llm_usage",
    "membership",
    "merge_request",
    "metadata",
    "mr_approval",
    "mr_comment",
    "oauth_client",
    "oauth_code",
    "organisation",
    "passkey",
    "platform_setting",
    "prediction_decision",
    "prediction_run",
    "project",
    "project_class",
    "project_column",
    "project_member",
    "project_schema",
    "project_task",
    "quiz_attempt",
    "recovery_code",
    "review_assignment",
    "run_prediction",
    "service_account",
    "set_annotation",
    "sign_in_attempt",
    "sso_identity",
    "taxonomy",
    "template",
    "timeline_item",
    "user_session",
    "user_totp",
    "users",
    "video",
    "video_track",
    "webhook",
    "webhook_delivery",
]
