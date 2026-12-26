"""Builders of the events and segments of a video's response."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from visiofirm.core.fields import ShowIf

ShowIfInput = ShowIf | dict[str, JsonValue] | None


class Event(BaseModel):
    """One video timeline event: a moment at ``frame`` with a label and its fields."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    frame: int = Field(ge=0, description="Frame number, from 0.")
    values: dict[str, JsonValue] = Field(
        default_factory=dict, description="Values for the label class's attributes."
    )
    task: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, max_length=120)

    def __init__(
        self,
        label: str,
        frame: int | None = None,
        *,
        values: Mapping[str, JsonValue] | None = None,
        task: str | None = None,
        confidence: float | None = None,
        origin: str | None = None,
        **extra: object,
    ) -> None:
        if not isinstance(frame, int):
            raise ValueError("Event needs a frame number")
        if extra:
            raise TypeError(f"Unexpected arguments: {', '.join(sorted(extra))}")
        super().__init__(
            label=label,
            frame=frame,
            values=dict(values or {}),
            task=task,
            confidence=confidence,
            origin=origin,
        )


class Segment(BaseModel):
    """One video timeline segment: ``frame`` to ``end_frame`` with a label and its fields."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    frame: int = Field(ge=0, description="First frame, from 0.")
    end_frame: int = Field(gt=0, description="Last frame of the span (exclusive), greater than frame.")
    values: dict[str, JsonValue] = Field(default_factory=dict)
    task: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    origin: str | None = Field(default=None, max_length=120)

    def __init__(
        self,
        label: str,
        start: int | None = None,
        end: int | None = None,
        *,
        frame: int | None = None,
        end_frame: int | None = None,
        start_frame: int | None = None,
        stop: int | None = None,
        values: Mapping[str, JsonValue] | None = None,
        task: str | None = None,
        confidence: float | None = None,
        origin: str | None = None,
        **extra: object,
    ) -> None:
        if extra:
            raise TypeError(f"Unexpected arguments: {', '.join(sorted(extra))}")
        first = next((v for v in (frame, start, start_frame) if v is not None), None)
        last = next((v for v in (end_frame, end, stop) if v is not None), None)
        if first is None or last is None:
            raise ValueError("Segment needs a start/frame and an end/end_frame")
        if last <= first:
            raise ValueError("A segment's end must be after its start")
        super().__init__(
            label=label,
            frame=first,
            end_frame=last,
            values=dict(values or {}),
            task=task,
            confidence=confidence,
            origin=origin,
        )
