"""Tables behind agents, dataset versioning and the plugin features.

Part of the one schema in :mod:`visiofirm.db.tables` (same ``metadata``),
kept in its own file only for size. Tables only plugins use live here too,
so installing a plugin gains features, not a migration.
"""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from visiofirm.db.tables import _now, _Timestamp, metadata


def _project_fk() -> ForeignKey:
    return ForeignKey("project.id", ondelete="CASCADE")


def _image_fk() -> ForeignKey:
    return ForeignKey("image.id", ondelete="CASCADE")


def _user_fk() -> ForeignKey:
    return ForeignKey("users.id", ondelete="CASCADE")


# ------------------------------------------------------------------ review flags
annotation_flag = Table(
    "annotation_flag",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("image_id", Integer, _image_fk(), nullable=False),
    # Annotation ids change when an image is saved whole, so the flag keeps
    # the id it was raised against for reference and is anchored to the image.
    Column("annotation_id", Integer),
    Column("reason", Text, nullable=False),
    Column("origin", String(120)),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("resolved_at", _Timestamp),
    Column("resolved_by", Integer),
    Column("resolution", Text),
    Index("ix_annotation_flag_project", "project_id", "resolved_at"),
)

# ------------------------------------------------------------- image embeddings
image_embedding = Table(
    "image_embedding",
    metadata,
    Column("image_id", Integer, _image_fk(), primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("model", String(120), nullable=False),
    Column("dim", Integer, nullable=False),
    # float32, L2-normalised, so similarity is one dot product.
    Column("vector", LargeBinary, nullable=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Index("ix_image_embedding_project", "project_id"),
)

# ----------------------------------------------------------------------- agents
agent_session = Table(
    "agent_session",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("project_id", Integer, _project_fk()),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("title", String(255), nullable=False, default=""),
    # "chat" for the in-app panel, "mcp" for an external client, "schedule"
    # for a run the scheduler started.
    Column("channel", String(16), nullable=False, default="chat"),
    Column("provider", String(120)),
    Column("model", String(255)),
    Column("ref", String(255)),
    Column("status", String(16), nullable=False, default="idle"),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("updated_at", _Timestamp, nullable=False, default=_now),
    Index("ix_agent_session_user", "user_id"),
)

agent_message = Table(
    "agent_message",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("session_id", String(36), ForeignKey("agent_session.id", ondelete="CASCADE"), nullable=False),
    Column("seq", Integer, nullable=False),
    # OpenAI chat roles plus "event" for things the UI shows but the model
    # never sees (an approval asked for, a tool refused by policy).
    Column("role", String(16), nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("session_id", "seq", name="uq_agent_message_session_id_seq"),
)

llm_provider = Table(
    "llm_provider",
    metadata,
    Column("id", Integer, primary_key=True),
    # A user's own endpoint or one an org admin set up for everyone (through
    # a plugin). Exactly one of the two is set.
    Column("user_id", Integer, _user_fk()),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE")),
    Column("name", String(120), nullable=False),
    Column("base_url", String(500), nullable=False),
    # Encrypted with a key derived from the install's secret.
    Column("api_key", Text),
    Column("model", String(255), nullable=False),
    Column("vision", Boolean, nullable=False, default=True),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

llm_usage = Table(
    "llm_usage",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", _Timestamp, nullable=False, default=_now),
    Column("user_id", Integer),
    Column("org_id", Integer),
    Column("project_id", Integer),
    Column("session_id", String(36)),
    Column("provider", String(120)),
    Column("model", String(255)),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("cost", Float, nullable=False, default=0.0),
    Index("ix_llm_usage_ts", "ts"),
)

# What happened to each model or agent proposal: the input to acceptance-rate
# metrics. Written by the accept and discard paths.
prediction_decision = Table(
    "prediction_decision",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("origin", String(120)),
    Column("label", String(255), nullable=False),
    Column("confidence", Float),
    Column("accepted", Boolean, nullable=False),
    Column("user_id", Integer),
    Column("ts", _Timestamp, nullable=False, default=_now),
    Index("ix_prediction_decision_project", "project_id"),
)

# ------------------------------------------------------------------- versioning
# Content-addressed per-image annotation sets: a commit is a manifest of
# image -> blob hash, so an unchanged image costs nothing in a new commit.
annotation_blob = Table(
    "annotation_blob",
    metadata,
    Column("project_id", Integer, _project_fk(), primary_key=True),
    Column("hash", String(64), primary_key=True),
    Column("content", Text, nullable=False),
)

dataset_commit = Table(
    "dataset_commit",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("sha", String(40), nullable=False),
    Column("parent_sha", String(40)),
    Column("merge_parent_sha", String(40)),
    Column("branch", String(255), nullable=False, default="main"),
    Column("message", Text, nullable=False, default=""),
    Column("author_id", Integer),
    Column("origin", String(120)),
    # zlib-compressed JSON {image path: blob hash}.
    Column("manifest", LargeBinary, nullable=False),
    Column("stats", Text, nullable=False, default="{}"),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "sha", name="uq_dataset_commit_project_id_sha"),
)

dataset_ref = Table(
    "dataset_ref",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("name", String(255), nullable=False),
    Column("kind", String(8), nullable=False),  # "branch" | "tag"
    Column("commit_sha", String(40)),
    Column("protected", Boolean, nullable=False, default=False),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "kind", "name", name="uq_dataset_ref_project_id_kind_name"),
)

# A branch's working state: images whose annotations differ from the commit
# the branch started at. Everything else reads through to that commit.
branch_entry = Table(
    "branch_entry",
    metadata,
    Column("project_id", Integer, _project_fk(), primary_key=True),
    Column("branch", String(255), primary_key=True),
    Column("image_id", Integer, _image_fk(), primary_key=True),
    Column("blob_hash", String(64), nullable=False),
    Column("updated_by", Integer),
    Column("updated_at", _Timestamp, nullable=False, default=_now),
)

merge_request = Table(
    "merge_request",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("number", Integer, nullable=False),
    Column("title", String(255), nullable=False),
    Column("description", Text, nullable=False, default=""),
    Column("source_branch", String(255), nullable=False),
    Column("target_branch", String(255), nullable=False, default="main"),
    Column("status", String(8), nullable=False, default="open"),  # open | merged | closed
    Column("required_approvals", Integer, nullable=False, default=1),
    Column("author_id", Integer),
    Column("origin", String(120)),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("merged_at", _Timestamp),
    Column("merged_by", Integer),
    Column("merge_commit_sha", String(40)),
    UniqueConstraint("project_id", "number", name="uq_merge_request_project_id_number"),
)

mr_approval = Table(
    "mr_approval",
    metadata,
    Column("mr_id", Integer, ForeignKey("merge_request.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, _user_fk(), primary_key=True),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

mr_comment = Table(
    "mr_comment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("mr_id", Integer, ForeignKey("merge_request.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer),
    Column("body", Text, nullable=False),
    Column("image", Text),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

# ------------------------------------------------------------- generic settings
# Policies (LLM gateway, agent tool rules, retention, storage, class locks,
# model pinning) are small JSON documents keyed by scope; one table instead of
# a table per policy.
platform_setting = Table(
    "platform_setting",
    metadata,
    Column("scope", String(16), primary_key=True),  # install | org | project
    Column("scope_id", Integer, primary_key=True),  # 0 for install
    Column("key", String(64), primary_key=True),
    Column("value", Text, nullable=False),
    Column("updated_at", _Timestamp, nullable=False, default=_now),
)

# ---------------------------------------------------------------- plugin tables
audit_event = Table(
    "audit_event",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", _Timestamp, nullable=False, default=_now),
    Column("org_id", Integer),
    Column("project_id", Integer),
    Column("user_id", Integer),
    Column("actor", String(16), nullable=False, default="human"),  # human | agent | service
    Column("session_id", String(36)),
    Column("action", String(64), nullable=False),
    Column("target", String(500)),
    Column("details", Text, nullable=False, default="{}"),
    Column("ip", String(64)),
    # How the request came in: web | api | mcp | agent | cli | system.
    Column("channel", String(16)),
    Index("ix_audit_event_ts", "ts"),
    Index("ix_audit_event_org", "org_id", "ts"),
)

# An invitation into an organisation: to one email address, or a link anyone
# holding it may use until it expires or an owner cancels it. Only the
# token's hash is kept, as for access tokens.
invitation = Table(
    "invitation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("email", String(255)),  # NULL for a link
    Column("role", String(16), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("expires_at", _Timestamp, nullable=False),
    Column("accepted_at", _Timestamp),
    Column("accepted_by", Integer),
    Column("cancelled_at", _Timestamp),
    Index("ix_invitation_org", "org_id"),
)

sso_identity = Table(
    "sso_identity",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("provider", String(64), nullable=False),
    Column("subject", String(255), nullable=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("provider", "subject", name="uq_sso_identity_provider_subject"),
)

# Tokens other than the account's single API key: personal access tokens,
# service-account tokens and OAuth access tokens, each scoped and expiring.
access_token = Table(
    "access_token",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("kind", String(16), nullable=False),  # pat | service | oauth
    Column("name", String(120), nullable=False, default=""),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("scopes", Text, nullable=False, default="[]"),
    Column("projects", Text),  # JSON list of folders, NULL = every project
    Column("client_id", String(64)),
    Column("expires_at", _Timestamp),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("last_used_at", _Timestamp),
    Column("revoked_at", _Timestamp),
)

# ------------------------------------------------------------- account security
# A signed-in browser. The session cookie carries ``sid``; deleting or revoking
# the row signs that browser out, which a bare signed cookie could not do.
user_session = Table(
    "user_session",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("sid", String(64), nullable=False, unique=True),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("method", String(16), nullable=False),  # password | passkey | sso
    Column("ip", String(64)),
    Column("user_agent", String(255)),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("last_seen_at", _Timestamp, nullable=False, default=_now),
    Column("expires_at", _Timestamp, nullable=False),
    Column("revoked_at", _Timestamp),
    Index("ix_user_session_user", "user_id"),
)

# Time-based one-time passwords. The secret is encrypted at rest; a row with no
# confirmed_at is an enrolment the user has not finished.
user_totp = Table(
    "user_totp",
    metadata,
    Column("user_id", Integer, _user_fk(), primary_key=True),
    Column("secret", Text, nullable=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("confirmed_at", _Timestamp),
    # The last time step accepted, so a code cannot be used twice, and the
    # failures since then, so six digits cannot be guessed at leisure.
    Column("last_step", Integer, nullable=False, default=0),
    Column("failures", Integer, nullable=False, default=0),
    Column("locked_until", _Timestamp),
)

recovery_code = Table(
    "recovery_code",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("code_hash", String(64), nullable=False),
    Column("used_at", _Timestamp),
    Index("ix_recovery_code_user", "user_id"),
)

passkey = Table(
    "passkey",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("credential_id", String(512), nullable=False, unique=True),  # base64url
    Column("public_key", LargeBinary, nullable=False),
    Column("sign_count", Integer, nullable=False, default=0),
    Column("name", String(120), nullable=False, default=""),
    Column("transports", Text, nullable=False, default="[]"),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("last_used_at", _Timestamp),
    Index("ix_passkey_user", "user_id"),
)

service_account = Table(
    "service_account",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    # A backing user row, so every existing authorisation path applies.
    Column("user_id", Integer, _user_fk(), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

oauth_client = Table(
    "oauth_client",
    metadata,
    Column("client_id", String(64), primary_key=True),
    Column("client_secret_hash", String(64)),
    Column("name", String(255), nullable=False, default=""),
    Column("redirect_uris", Text, nullable=False, default="[]"),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

oauth_code = Table(
    "oauth_code",
    metadata,
    Column("code_hash", String(64), primary_key=True),
    Column("client_id", String(64), nullable=False),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("redirect_uri", Text, nullable=False),
    Column("code_challenge", String(128), nullable=False),
    Column("scopes", Text, nullable=False, default="[]"),
    Column("resource", Text),
    Column("expires_at", _Timestamp, nullable=False),
)

# Per-project roles, overriding the organisation role for one project.
project_member = Table(
    "project_member",
    metadata,
    Column("project_id", Integer, _project_fk(), primary_key=True),
    Column("user_id", Integer, _user_fk(), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("added_at", _Timestamp, nullable=False, default=_now),
)

taxonomy = Table(
    "taxonomy",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(120), nullable=False),
    Column("classes", Text, nullable=False, default="[]"),
    Column("updated_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("org_id", "name", name="uq_taxonomy_org_id_name"),
)

class_change_request = Table(
    "class_change_request",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("action", String(16), nullable=False),  # add | rename | merge | delete
    Column("payload", Text, nullable=False),
    Column("status", String(10), nullable=False, default="pending"),
    Column("requested_by", Integer),
    Column("decided_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("decided_at", _Timestamp),
)

# One person's task on one image: to annotate it or to review it. The team
# workflow (``visiofirm.services.workflow``) opens it when a lead assigns the
# image, closes it when the person submits or decides, and marks it skipped
# when they skip; a skip without an assignment is recorded here too.
review_assignment = Table(
    "review_assignment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("image_id", Integer, _image_fk(), nullable=False),
    Column("assignee_id", Integer, _user_fk(), nullable=False),
    Column("kind", String(12), nullable=False, default="review"),  # review | annotate | consensus
    Column("assigned_by", Integer),
    Column("due_at", _Timestamp),
    Column("status", String(8), nullable=False, default="open"),  # open | done | skipped
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("completed_at", _Timestamp),
    UniqueConstraint("project_id", "image_id", "assignee_id", "kind", name="uq_review_assignment_unique"),
    Index("ix_review_assignment_assignee", "project_id", "assignee_id", "status"),
)

guide_version = Table(
    "guide_version",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("version", Integer, nullable=False),
    Column("body", Text, nullable=False),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("project_id", "version", name="uq_guide_version_project_id_version"),
)

guide_ack = Table(
    "guide_ack",
    metadata,
    Column("guide_version_id", Integer, ForeignKey("guide_version.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, _user_fk(), primary_key=True),
    Column("acked_at", _Timestamp, nullable=False, default=_now),
)

guide_quiz = Table(
    "guide_quiz",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("question", Text, nullable=False),
    Column("choices", Text, nullable=False),
    Column("answer", Integer, nullable=False),
)

quiz_attempt = Table(
    "quiz_attempt",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("user_id", Integer, _user_fk(), nullable=False),
    Column("score", Float, nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("created_at", _Timestamp, nullable=False, default=_now),
)

agent_schedule = Table(
    "agent_schedule",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, _project_fk(), nullable=False),
    Column("name", String(120), nullable=False),
    Column("trigger", String(12), nullable=False),  # cron | on_upload
    Column("cron", String(120)),
    Column("prompt", Text, nullable=False),
    Column("provider_id", Integer),
    Column("open_mr", Boolean, nullable=False, default=True),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_by", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("last_run_at", _Timestamp),
    Column("last_status", Text),
)

webhook = Table(
    "webhook",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    # A project-scoped subscription (None for an organisation-wide one).
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=True),
    Column("name", String(120), nullable=False, default="", server_default=""),
    Column("url", String(1000), nullable=False),
    Column("events", Text, nullable=False, default='["*"]'),
    # The signing secret, sealed with secretbox; 512 holds a Fernet token.
    Column("secret", String(512), nullable=False),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("last_status", String(120)),
    Column("last_delivery_at", _Timestamp),
    Index("ix_webhook_org", "org_id"),
    Index("ix_webhook_project", "project_id"),
)

webhook_delivery = Table(
    "webhook_delivery",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("webhook_id", Integer, ForeignKey("webhook.id", ondelete="CASCADE"), nullable=False),
    Column("event", String(120), nullable=False),
    Column("event_id", String(64), nullable=False),
    Column("payload", Text, nullable=False),
    Column("status", String(16), nullable=False, default="pending"),
    Column("attempts", Integer, nullable=False, default=0),
    Column("response_status", Integer),
    Column("response_excerpt", Text),
    Column("error", Text),
    Column("duration_ms", Integer),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    Column("completed_at", _Timestamp),
    Column("next_attempt_at", _Timestamp),
    CheckConstraint("status IN ('pending', 'success', 'failed')", name="status"),
    Index("ix_webhook_delivery_webhook_created", "webhook_id", "created_at"),
    Index("ix_webhook_delivery_status", "status"),
)

custom_tool = Table(
    "custom_tool",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("org_id", Integer, ForeignKey("organisation.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(64), nullable=False),
    Column("description", Text, nullable=False),
    Column("input_schema", Text, nullable=False),
    Column("url", String(1000), nullable=False),
    Column("headers", Text),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("created_at", _Timestamp, nullable=False, default=_now),
    UniqueConstraint("org_id", "name", name="uq_custom_tool_org_id_name"),
)

# -------------------------------------------------------------------- incidents
# Unexpected errors from the server, jobs, agents and browsers, grouped by
# fingerprint, which is the id: the same bug keeps its id.
incident = Table(
    "incident",
    metadata,
    Column("id", String(12), primary_key=True),
    Column("source", String(16), nullable=False),
    Column("status", String(16), nullable=False, default="open"),
    Column("title", String(255), nullable=False),
    Column("message", Text, nullable=False, default=""),
    Column("culprit", String(255), nullable=False, default=""),
    Column("release", String(64), nullable=False),
    Column("first_seen", _Timestamp, nullable=False, default=_now),
    Column("last_seen", _Timestamp, nullable=False, default=_now),
    Column("count", Integer, nullable=False, default=1),
    CheckConstraint("source IN ('server', 'browser', 'job', 'agent')", name="source"),
    CheckConstraint("status IN ('open', 'resolved', 'ignored')", name="status"),
    Index("ix_incident_status_last_seen", "status", "last_seen"),
)

incident_event = Table(
    "incident_event",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("incident_id", String(12), ForeignKey("incident.id", ondelete="CASCADE"), nullable=False),
    Column("ts", _Timestamp, nullable=False, default=_now),
    Column("request_id", String(64)),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="SET NULL")),
    Column("route", String(255)),
    Column("method", String(8)),
    Column("status", Integer),
    Column("duration_ms", Integer),
    Column("message", Text, nullable=False, default=""),
    # Redacted before it is stored, like everything else in these two tables.
    Column("traceback", Text, nullable=False, default=""),
    Column("breadcrumbs", Text, nullable=False, default="[]"),
    Column("context", Text, nullable=False, default="{}"),
    Column("user_agent", String(255)),
    Column("release", String(64), nullable=False),
    Column("trace_id", String(32)),
    Index("ix_incident_event_incident_ts", "incident_id", "ts"),
    Index("ix_incident_event_request_id", "request_id"),
    Index("ix_incident_event_ts", "ts"),
)

__all__ = [
    "access_token",
    "agent_message",
    "agent_schedule",
    "agent_session",
    "annotation_blob",
    "annotation_flag",
    "audit_event",
    "branch_entry",
    "class_change_request",
    "custom_tool",
    "dataset_commit",
    "dataset_ref",
    "guide_ack",
    "guide_quiz",
    "guide_version",
    "image_embedding",
    "incident",
    "incident_event",
    "invitation",
    "llm_provider",
    "llm_usage",
    "merge_request",
    "mr_approval",
    "mr_comment",
    "oauth_client",
    "oauth_code",
    "passkey",
    "platform_setting",
    "prediction_decision",
    "project_member",
    "quiz_attempt",
    "recovery_code",
    "review_assignment",
    "service_account",
    "sso_identity",
    "taxonomy",
    "user_session",
    "user_totp",
    "webhook",
    "webhook_delivery",
]
