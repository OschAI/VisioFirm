"""A project in numbers, as ``VFProjects.get_project_overview`` gives them and ``plot_project_overview`` draws them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from typing_extensions import TypedDict

from visiofirm.db.repository import ProjectRepository

if TYPE_CHECKING:
    from matplotlib.figure import Figure


class ProjectOverview(TypedDict, total=False):
    """What ``VFProjects.get_project_overview`` counts, or only the ``error``."""

    error: str
    name: str
    description: str
    setup_type: str
    classes: list[str]
    total_images: int
    annotated_images: int
    non_annotated_images: int
    class_distribution: dict[str, int]
    annotations_per_image: list[int]


def overview_of(repo: ProjectRepository, name: str) -> ProjectOverview:
    info = repo.project.info()
    stats = repo.statistics.summary()
    return ProjectOverview(
        name=name,
        description=info.description,
        setup_type=str(info.setup_type),
        classes=repo.classes.names(),
        total_images=stats.total_images,
        annotated_images=stats.annotated_images,
        non_annotated_images=stats.non_annotated_images,
        class_distribution=stats.class_distribution,
        annotations_per_image=stats.annotations_per_image,
    )


def drawn(overview: ProjectOverview) -> Figure:
    """Its images, classes and annotations per image, side by side."""
    import matplotlib.pyplot as plt

    fig, axs = plt.subplots(1, 3, figsize=(15, 5))

    # Pie: Annotation status
    axs[0].pie(
        [overview["annotated_images"], overview["non_annotated_images"]],
        labels=["Annotated", "Non-annotated"],
        autopct="%1.1f%%",
    )
    axs[0].set_title("Image Annotation Status")

    # Bar: Class distribution
    classes = list(overview["class_distribution"].keys())
    counts = list(overview["class_distribution"].values())
    axs[1].bar(classes, counts)
    axs[1].set_title("Class Distribution")
    axs[1].tick_params(axis="x", rotation=45)

    # Hist: Annotations per image
    unique_counts = len(set(overview["annotations_per_image"]))
    bins = min(10, unique_counts) if unique_counts > 0 else 1
    axs[2].hist(overview["annotations_per_image"], bins=bins)
    axs[2].set_title("Annotations per Image")
    axs[2].set_xlabel("Number of Annotations")
    axs[2].set_ylabel("Number of Images")

    plt.tight_layout()
    return fig
