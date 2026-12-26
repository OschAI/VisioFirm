"""What scripts and plugins import from the documented modules: each name, and how it is called.

A type may be said more exactly. A line of :data:`CALLED` changes only with an entry in the changelog.
"""

from __future__ import annotations

import inspect
from dataclasses import fields, is_dataclass
from types import ModuleType

import pytest

from visiofirm import exporter, plugins, projects
from visiofirm.config import PROJECTS_FOLDER

CALLED = {
    exporter: """
VFExporter(project, path, format=None, selected_images=None, split_choices=None, split_ratios=None, videos=None, extract_frames=False, semantic=False, tasks=None, unannotated=False)
VFExporter.export(self)
""",
    plugins: """
LoginProvider: key label url
NavItem: label url feature icon admin_only
Refused: reason
Registry.add_router(self, router, **kwargs)
Registry: plugins routers app_setup startup shutdown authenticators account_checks project_authorizers login_providers nav_items settings_panels guide_first tool_providers tool_policies provider_sources llm_guards cli_commands storage open_storage job_router keep_segmenter_loaded feature_check
SettingsPanel: key title body icon script
StorageBackend.delete_many(self, paths)
StorageBackend.fetch_to(self, path, target)
StorageBackend.upload(self, path)
feature_enabled(name)
load_plugins(*, force=False)
nav_items_for(is_admin)
require_feature(name, label)
require_whole_storage()
""",
    projects: """
VFProjects.add_classes_to_project(name, classes, projects_folder=PROJECTS_FOLDER)
VFProjects.delete_project(name, projects_folder=PROJECTS_FOLDER)
VFProjects.get_project(name, projects_folder=PROJECTS_FOLDER, strict=False)
VFProjects.get_project_overview(name, projects_folder=PROJECTS_FOLDER)
VFProjects.list(projects_folder=PROJECTS_FOLDER)
VFProjects.new_project(classes, data, setup_type, name=None, description='', projects_folder=PROJECTS_FOLDER)
VFProjects.plot_project_overview(name, projects_folder=PROJECTS_FOLDER, output_dir=None, show=True)
VFProjects.require_project(name, projects_folder=PROJECTS_FOLDER)
ensure_unique_project_name(proposed_name, projects_folder=PROJECTS_FOLDER)
extract_archive(file_path, extract_path)
generate_unique_project_name(projects_folder=PROJECTS_FOLDER)
process_local_data_path(project, source_path, class_list=None)
""",
}


def _signature(function: object) -> str:
    """The arguments with their defaults, without types: a type said more exactly breaks nobody's call."""
    assert callable(function)
    said = []
    for one in inspect.signature(function).parameters.values():
        default = "PROJECTS_FOLDER" if one.default == PROJECTS_FOLDER else repr(one.default)
        shown = one.name if one.default is one.empty else f"{one.name}={default}"
        if one.kind is one.KEYWORD_ONLY and "*" not in said:
            said.append("*")
        said.append({one.VAR_KEYWORD: "**", one.VAR_POSITIONAL: "*"}.get(one.kind, "") + shown)
    return f"({', '.join(said)})"


def _public(module: ModuleType) -> list[str]:
    lines = []
    for name, value in vars(module).items():
        if name.startswith("_") or getattr(value, "__module__", None) != module.__name__:
            continue
        if not inspect.isclass(value):
            if inspect.isfunction(value):
                lines.append(name + _signature(value))
            continue
        if is_dataclass(value):
            lines.append(f"{name}: {' '.join(one.name for one in fields(value))}")
        elif "__init__" in vars(value) and not getattr(value, "_is_protocol", False):
            lines.append(name + _signature(value))
        for method in vars(value):
            if not method.startswith("_") and inspect.isroutine(getattr(value, method)):
                lines.append(f"{name}.{method}{_signature(getattr(value, method))}")
    return sorted(lines)


@pytest.mark.parametrize("module", CALLED, ids=lambda module: module.__name__)
def test_names_and_arguments_are_as_documented(module: ModuleType) -> None:
    assert _public(module) == sorted(CALLED[module].split("\n")[1:-1])


def test_the_names_that_are_neither_functions_nor_classes_are_there() -> None:
    assert isinstance(plugins.registry, plugins.Registry)
    assert plugins.Authenticator and plugins.ProjectAuthorizer
