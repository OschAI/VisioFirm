"""An exported archive as a text to read and compare: its files in their order, and all that is in them."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path

import cv2
import numpy as np
from numbered_clips import number_in
from PIL import Image

from formats.pictures import cut_from

WIDEST = 100
IDS = {71_000_000: "image", 72_000_000: "object", 73_000_000: "track"}  # where each kind's numbers begin
_ID = re.compile(r"(?<![\d.])7[123]\d{6}(?![\d.])")
_INVISIBLE = re.compile("[^\n -~\xa1-\u2027\u2030-\U0010ffff]")


def written(archive: Path, inputs: Mapping[str, bytes], places: Mapping[int, int]) -> str:
    """The whole archive. ``inputs`` are the files it may copy, ``places`` each id's place in its project."""
    copied = {hashlib.sha256(data).hexdigest(): name for name, data in inputs.items()}
    parts = []
    with zipfile.ZipFile(archive) as opened:
        for name in opened.namelist():
            data = opened.read(name)
            copy = copied.get(hashlib.sha256(data).hexdigest())
            style, text = (f"copy of {copy}", "") if copy else _described(name, data)
            parts.append(f"==== {_visible(name)} ({style})\n{_visible(text)}")
    return _without_date(_ID.sub(lambda found: _named(int(found[0]), places), "".join(parts)))


def _named(number: int, places: Mapping[int, int]) -> str:
    kind = IDS[number // 1_000_000 * 1_000_000]
    return f"<{kind} {places.get(number, 'of nobody')}>"


def _visible(text: str) -> str:
    """Line ends as they are; every other character one would not see, by its number."""
    return _INVISIBLE.sub(lambda found: f"<U+{ord(found[0]):04X}>", text)


def _without_date(text: str) -> str:
    """The day of the export, which must be today."""
    today = datetime.datetime.now()
    for day in (today, today - datetime.timedelta(minutes=5)):  # exported before midnight
        text = re.sub(rf"(date_created\W+){day:%Y-%m-%d}", r"\1<today>", text)
        text = re.sub(rf"(\byear\W+){day.year}\b", r"\1<this year>", text)
    return text


def _described(name: str, data: bytes) -> tuple[str, str]:
    describe = _KINDS.get(Path(name).suffix, _text)
    return describe(data)


def _text(data: bytes) -> tuple[str, str]:
    text = data.decode()
    if not text:
        return "empty", ""
    if text.endswith("\n"):
        return "text", text
    return "text without a line end", f"{text}\n"


def _json(data: bytes) -> tuple[str, str]:
    """Laid out to be read; how it is laid out in the file is said beside its name."""
    text = data.decode()
    value = json.loads(text)
    for ascii_only in (True, False):
        for indent in (2, None):
            if text == json.dumps(value, indent=indent, ensure_ascii=ascii_only):
                letters = "ASCII" if ascii_only else "UTF-8"
                return f"JSON, indent {indent}, {letters}", f"{laid_out(value)}\n"
    return _text(data)


def _json_lines(data: bytes) -> tuple[str, str]:
    lines = data.decode().split("\n")
    values = [json.loads(line) for line in lines[:-1]]
    for ascii_only in (True, False):
        for separators in ((",", ":"), (", ", ": ")):
            again = [json.dumps(v, separators=separators, ensure_ascii=ascii_only) for v in values]
            if [*again, ""] == lines:
                letters = "ASCII" if ascii_only else "UTF-8"
                style = f"JSON lines with {separators[0]!r} and {separators[1]!r}, {letters}"
                return style, "".join(f"{laid_out(value)}\n" for value in values)
    return _text(data)


def laid_out(value: object, indent: str = "") -> str:
    """JSON with whatever fits on a line on one, and plain values side by side."""
    line = json.dumps(value, ensure_ascii=False)
    if len(indent) + len(line) <= WIDEST or not isinstance(value, dict | list) or not value:
        return line
    deeper = f"{indent}  "
    named = value.items() if isinstance(value, dict) else [(None, item) for item in value]
    rows: list[str] = []
    fits = False
    for key, item in named:
        text = laid_out(item, deeper)
        if key is not None:
            text = f"{json.dumps(key, ensure_ascii=False)}: {text}"
        plain = not isinstance(item, dict | list) or not item
        if plain and fits and len(deeper) + len(rows[-1]) + len(text) + 3 <= WIDEST:
            rows[-1] += f", {text}"
        else:
            rows.append(text)
        fits = plain
    opening, closing = "{}" if isinstance(value, dict) else "[]"
    return f"{opening}\n" + ",\n".join(f"{deeper}{row}" for row in rows) + f"\n{indent}{closing}"


def _parquet(data: bytes) -> tuple[str, str]:
    import pyarrow.parquet

    table = pyarrow.parquet.read_table(io.BytesIO(data))
    columns = "".join(f"{field.name}: {_column(field.type)}\n" for field in table.schema)
    return "Parquet", columns + "".join(f"{laid_out(row)}\n" for row in table.to_pylist())


def _column(kind: object) -> str:
    """A column's type, spelled the same by every version of pyarrow."""
    import pyarrow

    if pyarrow.types.is_struct(kind):
        return "{" + ", ".join(f"{field.name}: {_column(field.type)}" for field in kind) + "}"
    if pyarrow.types.is_list(kind):
        return f"[{_column(kind.value_type)}]"
    return str(kind)


def _png(data: bytes) -> tuple[str, str]:
    """A mask: one character for a pixel, or for every fourth of a large one, whose pixels are hashed too."""
    with Image.open(io.BytesIO(data)) as image:
        pixels = np.asarray(image)
        colours = image.getpalette()
        style = f"PNG {image.width}x{image.height}, {image.mode}"
    if colours:
        style += f", colours {hashlib.sha256(bytes(colours)).hexdigest()[:12]}"
    step = 1 if pixels.shape[1] <= WIDEST else 4
    if step > 1:
        style += f", pixels {hashlib.sha256(pixels.tobytes()).hexdigest()[:12]}"
    return style, _drawn(pixels[::step, ::step])


def _drawn(pixels: np.ndarray) -> str:
    return "".join("".join(_character(value) for value in row) + "\n" for row in pixels.tolist())


def _character(value: int) -> str:
    return {0: ".", 255: "#"}.get(value, str(value) if value < 10 else "?")


def _jpeg(data: bytes) -> tuple[str, str]:
    with Image.open(io.BytesIO(data)) as image:
        size = image.size
    if size == (192, 64):
        return f"JPEG 192x64, picture {number_in(data)} of the clip", ""
    return cut_from(data), ""


def _video(data: bytes) -> tuple[str, str]:
    """Every sixteenth pixel of each picture that differs from the one before: the encoder blurs the edges."""
    pictures, rate = _pictures_of(data)
    shown = [_drawn(np.where(picture[8::16, 8::16, 0] > 127, 255, 0)) for picture in pictures]
    changes = [n for n in range(len(shown)) if not n or shown[n] != shown[n - 1]]
    text = "".join(f"from picture {n}\n{shown[n]}" for n in changes)
    return f"video, {len(pictures)} pictures at {rate:g} a second", text


def _pictures_of(data: bytes) -> tuple[list[np.ndarray], float]:
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        path = Path(folder) / "clip.mp4"
        path.write_bytes(data)
        opened = cv2.VideoCapture(str(path))
        pictures = []
        while (found := opened.read())[0]:
            pictures.append(found[1])
        rate = opened.get(cv2.CAP_PROP_FPS)
        opened.release()
    return pictures, rate


_KINDS: dict[str, Callable[[bytes], tuple[str, str]]] = {
    ".json": _json,
    ".jsonl": _json_lines,
    ".parquet": _parquet,
    ".png": _png,
    ".jpg": _jpeg,
    ".mp4": _video,
}
