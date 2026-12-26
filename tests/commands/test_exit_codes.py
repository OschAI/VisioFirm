"""How a command ends: 0 done, 1 failed, 2 used wrongly, and what went wrong on stderr."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.commands.conftest import Run, pictures
from tests.formats.golden import compare
from visiofirm import Client
from visiofirm.config import get_settings

GOLDEN = Path(__file__).parent / "golden"

# Run in one project, Ends, which has p0.png and a suggestion on it, with no terminal to ask in.
CASES = """
--version
nonsense
serve --port eighty
serve --interactive
setup
config set PORT
config set NO_SUCH_SETTING=1
config set PORT=eighty
config path
users add --username only
users add --username commander --email commander@test.local --password long-enough
users passwd nobody --password x
users sign-out nobody
users reset-2fa nobody
users api-key nobody
users enable nobody
users enable commander
users reset-2fa commander
workspaces invite nowhere commander
workspaces invite nowhere nobody
workspaces remove nowhere commander
workspaces remove nowhere nobody
projects show Nothing
projects archive Nothing
projects delete Nothing --yes
projects delete ../projects/Ends --yes
projects delete Ends
login http://127.0.0.1:9 --token x
login http://127.0.0.1:9
logout
whoami
whoami --server http://127.0.0.1:9
clone Nothing
clone Ends pics
pull
push
push missing.png
push pics
status --project Ends
status --project Nothing
log
log --ref nowhere
diff nowhere
commit
commit -m Again --branch side
tag v1
tag v1 --protected
tag --delete
tag --delete nowhere
prefs set nonsense
prefs set label_font_size=200
prefs shortcuts nonsense
assign nope.png --to commander
analytics --from yesterday
queue
tasks --add scene
tasks --add scene --type nonsense
tasks --update box
tasks --update nowhere --name X
tasks --remove nowhere
schema cat --if-match 1
schema cat --set missing.json
schema nothing
templates --show nothing
templates --save Kept --from-file missing.json
fields --add missing.json
fields --add list.json
columns --add missing.json
columns --remove nothing
evaluate
evaluate nothing
evaluate --evaluation 999999
webhooks create
webhooks create --url nonsense
webhooks update
webhooks delete 999999
webhooks redeliver 1
webhooks --org nowhere
webhooks --org nowhere --project Ends
response 999999
response 1 --write missing.json
ocr
ocr p0.png --region 1,2,three,4
videos
track 999999
track 999999 --to 5
track 999999 --to 5 --method flow
tracks 999999
track-attr 999999 speed slow
track-split 999999 3
track-merge 999999 1
track-delete 999999
track-delete 999999 --yes
track-class 999999 car
admin signup
admin overview --tz Nowhere
incidents show
incidents show nothing
support-bundle -o missing/there/bundle.zip
create Unsaid
create Unsaid --type OCR --template nothing
create Unsaid --type nonsense
create Unsaid --type OCR missing.png
uploads send missing.png
uploads status one two
uploads status nothing
uploads import nothing
preannotate --prompt nonsense
accept --run-id nothing
discard
discard --dry-run
uncertainty --task nothing
flags add p0.png
flags resolve p0.png
flags resolve 999999
comments add p0.png
comments resolve
comments resolve 999999
sets nope.png
compare nope.png
log-time p0.png -5
bulk split
bulk split --all --images p0.png
bulk delete --all
bulk discard_predictions --all
bulk tag --all --set nonsense
bulk tag --all --set bogus=1
bulk split --filter missing.json
similar
similar p0.png --text both
depth
document --version 999
document --apply missing.json
document --apply list.json
document --apply lossy.json
document --apply lossy.json --json
"""


@pytest.fixture
def project(sdk: Client, tmp_path: Path) -> Iterator[None]:
    photos = pictures(tmp_path / "pics", 1)
    made = sdk.create_project("Ends", setup_type="Bounding Box", classes=["cat"], files=[photos])
    (tmp_path / "list.json").write_text("[1]", encoding="utf-8")
    made.fields.add({"key": "weather", "type": "text"})
    made.respond(made.images()[0].id, values={"weather": "Wet"})
    lossy = made.schema().model_dump(mode="json") | {"fields": []}
    (tmp_path / "lossy.json").write_text(json.dumps(lossy), encoding="utf-8")
    yield
    made.delete()


def test_every_end_has_the_code_it_had(run: Run, project: None, tmp_path: Path) -> None:
    lines = [_end(run, "status")]
    for case in CASES.strip().splitlines():
        found = _end(run, case)
        lines += [_end(run, f"{case} --project Ends") if "Name the project" in found else found]
    found = "\n".join([*lines, ""]).replace(str(tmp_path.resolve()), "<here>")
    cache = get_settings().cache_dir
    for folder in (cache.resolve(), cache):
        found = found.replace(str(folder), "<cache>")
    if os.name == "nt":  # as the paths of its disk are written
        found = found.replace("\\", "/")
    compare("exit_codes", found, root=GOLDEN)


def _end(run: Run, case: str) -> str:
    try:
        code, _, err = run(*case.split())
    except Exception as exc:
        return f"{type(exc).__name__}  {case}"
    # What argparse says is worded by the version of Python.
    said = [line for line in err.splitlines() if line.startswith("✗")]
    return "  ".join([str(code), case, *said])
