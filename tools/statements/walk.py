"""Walk through the product and write down what each step asked: ``python -m tools.statements``."""

from __future__ import annotations

import sys
from pathlib import Path

from tools.statements import (
    walk_annotations,
    walk_changes,
    walk_commands,
    walk_images,
    walk_media,
    walk_projects,
)
from tools.statements.session import Session
from tools.statements.text import text


def walk(at: Session) -> None:
    walk_projects.people(at)
    walk_projects.projects(at)
    walk_projects.settings(at)
    walk_projects.first_images(at)
    walk_annotations.by_hand(at)
    walk_annotations.with_predictions(at)
    walk_annotations.assisted(at)
    walk_projects.schema(at)
    walk_images.values(at)
    walk_images.lists(at)
    walk_images.remarks(at)
    walk_annotations.by_several(at)
    walk_annotations.versions(at)
    walk_images.queue(at)
    walk_images.selections(at)
    walk_images.imports(at)
    walk_projects.classes_and_tasks(at)
    walk_projects.closing(at)
    walk_media.videos(at)
    walk_media.texts(at)
    walk_media.depths(at)
    walk_media.masks(at)
    walk_changes.changes(at)
    walk_projects.sample(at)
    walk_commands.scripts(at)
    walk_commands.commands(at)


def main() -> None:
    out = Path(sys.argv[1])
    at = Session()
    walk(at)
    out.write_text(text(at.steps), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
