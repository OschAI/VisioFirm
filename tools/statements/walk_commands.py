"""The same product from a terminal and from a Python script on the server."""

from __future__ import annotations

from tools.statements.pictures import BUS, CAR, guess, picture
from tools.statements.session import Session
from visiofirm.blindtrust import VFBlindTrust
from visiofirm.exporter import VFExporter
from visiofirm.projects import VFProjects
from visiofirm.services.media.remover import VFImageRemover


def scripts(at: Session) -> None:
    folder = at.folder / "local"
    folder.mkdir()
    for index in range(3):
        (folder / f"l{index}.png").write_bytes(picture(index))
    (folder / "l0.txt").write_text("0 0.5 0.5 0.25 0.25\n", encoding="utf-8")
    with at.step("Make a project from a local folder"):
        project = VFProjects.new_project(["car", "bus"], str(folder), "Bounding Box", name="Local")
    with at.step("List every project on the server"):
        VFProjects.list()
    with at.step("Get a project's figures"):
        VFProjects.get_project_overview("Local")
    body = {"predictions": [guess(CAR, 0.9), guess(BUS, 0.2)], "origin": "model:yolo"}
    at.ask("PUT", "/projects/Local/images/l1.png/predictions", json=body)
    with at.step("Trust the sure predictions of a whole project"):
        VFBlindTrust(project, confidence_threshold=0.5).run()
    with at.step("Export a project from Python"):
        VFExporter(project=project, path=str(at.folder), format="PASCAL_VOC").export()
    with at.step("Remove an image by its name"):
        VFImageRemover(project, image_name="l2").remove()


def commands(at: Session) -> None:
    with at.step("List the projects from the server's terminal"):
        at.command("projects", "list")
    with at.step("Show a project in the server's terminal"):
        at.command("projects", "show", "Local")
    with at.step("Add an account from the server's terminal"):
        at.command(
            "users",
            "add",
            "--username",
            "eve",
            "--email",
            "eve@test.local",
            "--password",
            "correct horse",
            "--first-name",
            "Eve",
            "--last-name",
            "Extra",
        )
    with at.step("See the class balance in a terminal"):
        at.command("balance", "--project", "Local")
    with at.step("Accept predictions from a terminal"):
        at.command("accept", "--project", "Local", "--min-confidence", "0.1")
    with at.step("Commit from a terminal"):
        at.command("commit", "--project", "Local", "-m", "From here")
    with at.step("Clone a project at a version"):
        at.command("clone", "Local", str(at.folder / "clone"))
    with at.step("Delete a project from the server's terminal"):
        at.command("projects", "delete", "Local", "--yes")
