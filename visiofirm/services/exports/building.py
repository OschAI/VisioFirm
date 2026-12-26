"""The archive of one export, as it is asked for."""

from __future__ import annotations

from pathlib import Path

from visiofirm.db.repository import ProjectRepository
from visiofirm.schemas.exports import ExportRequest
from visiofirm.services.versions.snapshots import source_at


def build_export(repo: ProjectRepository, body: ExportRequest, directory: Path) -> Path:
    """Write the dataset archive for ``body`` into ``directory`` and return its path."""
    from visiofirm.exporter import VFExporter

    exporter = VFExporter(
        project=source_at(repo, body.ref),
        path=str(directory),
        format=body.format,
        tasks=body.tasks,
        selected_images=body.images or None,
        split_choices=body.split_choices,
        split_ratios=body.split_ratios,
        videos=body.videos or None,
        extract_frames=body.extract_frames,
        semantic=body.semantic,
        unannotated=body.unannotated,
    )
    return Path(exporter.export())
