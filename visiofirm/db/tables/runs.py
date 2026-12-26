"""Prediction runs: what they wrote, how they measure up and what people made of it."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, ForeignKey, Index, Integer, String, Table, Text

from visiofirm.db.tables.base import Timestamp, _now, metadata

# One write of model predictions: a pre-annotation job, a one-image detection,
# a tracker, an agent tool call or a dataset import. Predictions carry its id
# (``annotation.run_id``), so filters, custom columns and evaluation can pick
# one run apart from another.
prediction_run = Table(
    "prediction_run",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="SET NULL")),
    Column("kind", String(24), nullable=False, default="model", server_default="model"),
    Column("model", String(255), nullable=False, default="", server_default=""),
    Column("version", String(120)),
    Column("parameters", Text, nullable=False, default="{}", server_default="{}"),
    Column("origin", String(120)),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Column("image_count", Integer, nullable=False, default=0, server_default="0"),
    Column("prediction_count", Integer, nullable=False, default=0, server_default="0"),
    Column("by_class", Text),
    Index("ix_prediction_run_project", "project_id", "created_at"),
    Index("ix_prediction_run_task", "project_id", "task_id"),
)

# What each run wrote on each image, as it wrote it. A pending proposal is an
# ``annotation`` row a person accepts, edits or clears; this copy stays, so a
# run can be evaluated on the images they have approved. Never shown to
# annotators; a new run that replaces pending proposals replaces it too.
run_prediction = Table(
    "run_prediction",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", String(32), ForeignKey("prediction_run.id", ondelete="CASCADE"), nullable=False),
    Column("image_id", Integer, ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("label", String(255), nullable=False),
    Column("confidence", Float, nullable=False),
    # The geometry and text columns of ``annotation``.
    Column("x", Float),
    Column("y", Float),
    Column("width", Float),
    Column("height", Float),
    Column("rotation", Float, nullable=False, default=0.0),
    Column("segmentation", Text),
    Column("box3d", Text),
    Column("geometry", Text),
    Column("text", Text),
    Index("ix_run_prediction_run", "run_id", "task_id"),
    Index("ix_run_prediction_image", "image_id", "run_id"),
)

# A run measured against the Final (human) annotations, optionally beside a baseline run. The full
# result is stored as JSON so old evaluations read back exactly as they were computed.
evaluation = Table(
    "evaluation",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("run_id", String(32), ForeignKey("prediction_run.id", ondelete="CASCADE"), nullable=False),
    Column("baseline_run_id", String(32), ForeignKey("prediction_run.id", ondelete="SET NULL")),
    Column("task_id", Integer, ForeignKey("project_task.id", ondelete="SET NULL")),
    Column("parameters", Text, nullable=False, default="{}", server_default="{}"),
    Column("result", Text, nullable=False),
    Column("baseline_result", Text),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_at", Timestamp, nullable=False, default=_now),
    Index("ix_evaluation_project", "project_id", "created_at"),
    Index("ix_evaluation_run", "run_id"),
)

# What happened to each model or agent proposal: the input to acceptance-rate
# metrics. Written by the accept and discard paths.
prediction_decision = Table(
    "prediction_decision",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("project_id", Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
    Column("origin", String(120)),
    Column("label", String(255), nullable=False),
    Column("confidence", Float),
    Column("accepted", Boolean, nullable=False),
    Column("user_id", Integer),
    Column("ts", Timestamp, nullable=False, default=_now),
    Index("ix_prediction_decision_project", "project_id"),
)
