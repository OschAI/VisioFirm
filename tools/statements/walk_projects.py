"""People, workspaces and projects: their settings, classes, tasks and schema."""

from __future__ import annotations

from tools.statements.pictures import BUS, CAR, pictures
from tools.statements.session import Session
from visiofirm.accounts import tokens

YARD = "/projects/Yard"


def people(at: Session) -> None:
    with at.step("Ask who I am"):
        at.ask("GET", "/me")
    with at.step("Create a workspace"):
        at.ask("POST", "/orgs", json={"name": "Field Lab"})
    with at.step("Add someone to a workspace"):
        at.ask("PUT", "/orgs/field-lab/members", json={"username": "ben", "role": "editor"})
    with at.step("Add someone who may only look"):
        at.ask("PUT", "/orgs/field-lab/members", json={"username": "cyd", "role": "viewer"})
    with at.step("See who belongs to a workspace"):
        at.ask("GET", "/orgs/field-lab/members")
    with at.step("Invite someone by e-mail"):
        at.ask("POST", "/orgs/field-lab/invitations", json={"email": "dee@test.local", "role": "editor"})
    with at.step("Change my preferences"):
        at.ask("PATCH", "/me/preferences", json={"show_confidence": False})
    with at.step("Read my preferences"):
        at.ask("GET", "/me/preferences")
    secret, _ = tokens.create(at.ask("GET", "/me").json()["id"], "script", scopes=["read"])
    with at.step("Sign in with an access token for the first time"):
        at.ask("GET", "/me", headers={"Authorization": f"Bearer {secret}"})


def projects(at: Session) -> None:
    with at.step("Create a project"):
        body = {"name": "Yard", "setup_type": "Bounding Box", "classes": ["car", "bus"], "org": "field-lab"}
        at.ask("POST", "/projects", json=body)
    with at.step("See a project's classes"):
        at.ask("GET", f"{YARD}/classes")
    with at.step("Open a project"):
        at.ask("GET", YARD)
    with at.step("List my projects"):
        at.ask("GET", "/projects")
    with at.step("Be refused a project of someone else's"):
        at.ask("POST", "/projects", json={"name": "Private", "setup_type": "Bounding Box", "classes": ["a"]})
        at.ask("GET", "/projects/Private", who="ben", refused=404)
    with at.step("Be refused a change by a viewer"):
        at.ask("POST", f"{YARD}/classes", who="cyd", json={"classes": ["van"]}, refused=403)


def settings(at: Session) -> None:
    with at.step("Read a project's settings"):
        at.ask("GET", f"{YARD}/settings")
    with at.step("Rename a project and describe it"):
        at.ask("PATCH", f"{YARD}/settings", json={"name": "The yard", "description": "Behind the shed"})
    with at.step("Change how annotations are drawn"):
        style = {"defaults": {"stroke_width": 3}, "classes": {"car": {"stroke_color": "#ff8800"}}}
        at.ask("PUT", f"{YARD}/style", json={"style": style})
    with at.step("Write the labelling guide"):
        at.ask("PUT", f"{YARD}/guide", json={"guide": "Label the whole car."})
    with at.step("Read the labelling guide"):
        at.ask("GET", f"{YARD}/guide", who="ben")
    with at.step("Confirm having read the guide"):
        at.ask("POST", f"{YARD}/guide/ack", who="ben", json={})
    with at.step("Set overlap and who may see whose work"):
        body = {"workflow": {"overlap": 2, "review": "all"}, "annotators": {"blind": False}}
        at.ask("PATCH", f"{YARD}/settings", json=body)
        at.ask("PATCH", f"{YARD}/settings", json={"workflow": {"overlap": 1}})
    with at.step("Define a class's attributes"):
        colour = {"key": "colour", "type": "choice", "options": ["red", "blue"], "default": "red"}
        seats = {"key": "seats", "type": "number"}
        at.ask("PUT", f"{YARD}/classes/car/schema", json={"attributes": [colour, seats]})
    with at.step("Read a class's attributes"):
        at.ask("GET", f"{YARD}/classes/car/schema")
    with at.step("Subscribe to a project's events"):
        body = {"url": "http://127.0.0.1:9/hook", "events": ["class.renamed"], "project": "Yard"}
        at.ask("POST", "/webhooks", json=body)


def classes_and_tasks(at: Session) -> None:
    """On a project with annotations: a change to a class has to reach them."""
    with at.step("Add classes"):
        at.ask("POST", f"{YARD}/classes", json={"classes": ["van", "bike", "tram"]})
    with at.step("Reorder classes"):
        at.ask("PUT", f"{YARD}/classes", json={"classes": ["bus", "car", "tram", "van", "bike", "lorry"]})
    with at.step("See the class balance"):
        at.ask("GET", f"{YARD}/class-balance")
    with at.step("Try out renaming a class"):
        at.ask("POST", f"{YARD}/classes/bus/rename", json={"new_name": "coach", "dry_run": True})
    with at.step("Let an assistant try out renaming a class"):
        at.tool("rename_class", project="Yard", name="bus", new_name="coach")
    with at.step("Rename a class"):
        at.ask("POST", f"{YARD}/classes/bus/rename", json={"new_name": "coach"})
    with at.step("Try out merging classes"):
        body = {"sources": ["coach"], "target": "car", "dry_run": True}
        at.ask("POST", f"{YARD}/classes/merge", json=body)
    with at.step("Merge classes"):
        at.ask("POST", f"{YARD}/classes/merge", json={"sources": ["coach", "van"], "target": "tram"})
    with at.step("Delete a class with its annotations"):
        at.ask("DELETE", f"{YARD}/classes/tram", params={"delete_annotations": True})
    with at.step("Add a task"):
        body = {"key": "outline", "type": "polygon", "name": "Outlines", "classes": ["car", "roof"]}
        at.ask("POST", f"{YARD}/tasks", json=body)
    with at.step("Annotate in one task of several"):
        shape = {"label": "roof", "segmentation": [4, 4, 30, 6, 28, 30, 6, 26]}
        at.ask(
            "PUT",
            f"{YARD}/images/a1.png/annotations",
            params={"task": "outline"},
            json={"annotations": [shape]},
        )
    with at.step("Rename a class of one task"):
        at.ask("POST", f"{YARD}/classes/roof/rename", params={"task": "outline"}, json={"new_name": "top"})
    with at.step("Rename a task"):
        at.ask("PATCH", f"{YARD}/tasks/outline", json={"name": "Contours", "position": 0})
    with at.step("List a project's tasks"):
        at.ask("GET", f"{YARD}/tasks", params={"archived": True})
    with at.step("Archive a task"):
        at.ask("DELETE", f"{YARD}/tasks/outline", params={"archive": True})
    with at.step("Add and remove an unused task"):
        at.ask("POST", f"{YARD}/tasks", json={"key": "spare", "type": "box", "classes": ["car"]})
        at.ask("DELETE", f"{YARD}/tasks/spare")


def schema(at: Session) -> None:
    document = at.ask("GET", f"{YARD}/schema").json()
    document["fields"] = [
        {"key": "weather", "type": "choice", "options": ["sun", "rain"], "group": "Tags"},
        {"key": "people", "type": "number"},
        {"key": "checked", "type": "bool"},
        {"key": "seen", "type": "date"},
        {"key": "notes", "type": "text"},
        {"key": "marks", "type": "multi", "options": ["blur", "glare"]},
    ]
    task = document["tasks"][0]["key"]
    document["columns"] = [
        {"key": "cars", "name": "Cars", "source": {"type": "count", "task": task, "class": "car"}},
        {"key": "weather", "name": "Weather", "source": {"type": "field", "field": "weather"}},
        {"key": "site", "name": "Site", "source": {"type": "meta", "meta": "site"}},
        {"key": "sure", "name": "Sure", "source": {"type": "prediction", "task": task}},
        {"key": "agreed", "name": "Agreed", "source": {"type": "agreement", "task": task}},
        {
            "key": "seats",
            "name": "Seats",
            "source": {"type": "aggregate", "task": task, "field": "seats", "op": "mean"},
        },
    ]
    with at.step("Try out a new project.json"):
        at.ask("PUT", f"{YARD}/schema", json={"document": document, "dry_run": True})
    with at.step("Apply a new project.json"):
        at.ask("PUT", f"{YARD}/schema", json={"document": document, "confirm": True})
    with at.step("Read project.json"):
        at.ask("GET", f"{YARD}/schema")
    with at.step("List the versions of project.json"):
        at.ask("GET", f"{YARD}/schema/versions")
    with at.step("Save a project as a template"):
        at.ask("POST", "/templates", json={"name": "Yards", "project": "Yard"})
    with at.step("Add a column"):
        source = {"type": "count", "task": task}
        at.ask("POST", f"{YARD}/columns", json={"key": "objects", "name": "Objects", "source": source})
    with at.step("Rename a column"):
        at.ask("PATCH", f"{YARD}/columns/objects", json={"name": "All objects"})
    with at.step("Remove a column"):
        at.ask("DELETE", f"{YARD}/columns/objects")


def closing(at: Session) -> None:
    with at.step("Make a project private"):
        at.ask("PUT", f"{YARD}/visibility", json={"visibility": "private"})
    with at.step("Archive a project and take it back"):
        at.ask("POST", f"{YARD}/archive")
        at.ask("POST", f"{YARD}/unarchive")
    with at.step("Move a project to another workspace"):
        at.ask("POST", "/orgs", json={"name": "Other Lab"})
        at.ask("POST", f"{YARD}/transfer", json={"org": "other-lab"})
    with at.step("Take someone out of a workspace"):
        at.ask("DELETE", "/orgs/field-lab/members/cyd")
    with at.step("Delete a project"):
        at.ask("DELETE", YARD)


def first_images(at: Session) -> None:
    with at.step("Add images"):
        at.ask("POST", f"{YARD}/images", files=pictures("a", 8))
    with at.step("Annotate an image"):
        at.ask("PUT", f"{YARD}/images/a0.png/annotations", json={"annotations": [CAR, BUS]})


def sample(at: Session) -> None:
    with at.step("Create the sample project"):
        at.ask("POST", "/projects/sample", json={})
