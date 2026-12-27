"""Wire contracts for your own account and preferences."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from visiofirm.schemas.base import Schema


class Account(Schema):
    id: int
    username: str
    email: str
    first_name: str
    last_name: str
    company: str = ""
    avatar: str
    has_api_key: bool = Field(default=False, description="The key itself is shown once, when it is issued.")


class ApiKey(Schema):
    api_key: str


class Preferences(Schema):
    """How the annotation canvas looks and behaves for one person, on every project.

    The project's annotation layout decides each class's colour, line width,
    fill and render mode. These preferences are applied on top of it: opacity
    fades a whole shape, thickness multiplies the project's line width, and
    the outline style tells suggestions apart. At the defaults you see the
    project's layout unchanged.
    """

    annotation_opacity: float = Field(default=1.0, ge=0.1, le=1.0, description="Opacity of annotations.")
    annotation_thickness: float = Field(
        default=1.0, ge=0.25, le=4.0, description="Multiplies the project's line width for annotations."
    )
    prediction_opacity: float = Field(default=1.0, ge=0.1, le=1.0, description="Opacity of suggestions.")
    prediction_thickness: float = Field(
        default=1.0, ge=0.25, le=4.0, description="Multiplies the project's line width for suggestions."
    )
    prediction_outline: Literal["dashed", "dotted", "solid"] = Field(
        default="dashed", description="How a suggestion's outline is drawn."
    )
    show_labels: bool = Field(
        default=False, description="Write the class beside every shape, not only on hover."
    )
    show_confidence: bool = Field(
        default=True, description="Add a suggestion's confidence to its class name."
    )
    label_font_size: int = Field(default=12, ge=9, le=28, description="Label text size, in pixels.")
    handle_size: int = Field(
        default=4, ge=2, le=14, description="Radius of vertex and resize handles, in pixels."
    )
    crosshair: bool = Field(default=False, description="Guide lines across the image at the pointer.")
    dim_unselected: bool = Field(default=False, description="Fade every shape but the selected one.")
    initial_zoom: Literal["fit", "actual"] = Field(
        default="fit", description="Open each image fitted to the view, or at 100%."
    )
    autosave: bool = Field(
        default=True,
        description="Save your edits as a draft a second after the last one, and when you leave the image or the video. "
        "What is approved waits for a save of your own.",
    )
    confirm_delete: bool = Field(default=False, description="Ask before the Delete key removes a shape.")
    theme: Literal["light", "dark", "system"] = Field(
        default="light", description="The look of every page; `system` follows the computer's own."
    )
    browser_layout: Literal["grid", "list"] = Field(
        default="grid", description="How the image browser opens."
    )
    thumbnail_size: Literal["small", "medium", "large"] = Field(
        default="medium", description="Thumbnail size in the image browser's grid."
    )
    workspace: str | None = Field(
        default=None,
        max_length=120,
        description="The workspace (its slug) the dashboard shows and new projects go to; "
        "none for all of them.",
    )
    offer_tour: bool = Field(
        default=False,
        description="A new account is offered a guided tour, once; the app sets this to false when it has been.",
    )
    tours_seen: list[Annotated[str, Field(max_length=40)]] = Field(
        default_factory=list, max_length=40, description="The guided tours you have started, by name."
    )
    shortcuts: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Your own keys for the editors' actions, by action id: the ones you changed, replacing "
        "that set. GET /me/shortcuts lists every action, its keys and its default.",
    )
