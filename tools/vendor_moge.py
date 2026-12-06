"""Refresh the vendored MoGe-2 inference code under ``visiofirm/inference/moge/vendor``.

    python tools/vendor_moge.py                 # clone the pinned commit, then copy
    python tools/vendor_moge.py --from ../MoGe  # copy from a checkout you already have

MoGe is not published on PyPI, and its ``pyproject.toml`` pulls gradio, trimesh
and a CUDA extension (``flex-gemm``, needed only by MoGe-3's sparse refinement)
that VisioFirm neither uses nor can compile on a CPU-only box.  Vendoring the
MoGe-2 forward pass keeps ``pip install 'visiofirm[inference]'`` to one command
and keeps the wheel free of direct-URL dependencies, which PyPI rejects.

Everything this script copies is third-party and stays byte-identical to
upstream apart from `REWRITES` below, so re-running it against a newer commit
is the whole update procedure.  See ``visiofirm/inference/moge/VENDOR.md``.
"""

from __future__ import annotations

import argparse
import ast
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

UPSTREAM = "https://github.com/microsoft/MoGe.git"
COMMIT = "74fbce054ebed49800de42d0ad0e83495065719a"

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "visiofirm" / "inference" / "moge" / "vendor"

# The import closure of `moge.model.v2`, nothing else.  A missing file shows up
# immediately as an ImportError from tests/test_moge_vendor.py.
FILES = (
    "moge/model/v2.py",
    "moge/model/utils.py",
    "moge/model/modules/mlp.py",
    "moge/model/modules/conv_stack.py",
    "moge/model/modules/dinov2_encoder.py",
    "moge/model/modules/dinov2/__init__.py",
    "moge/model/modules/dinov2/layers/__init__.py",
    "moge/model/modules/dinov2/layers/attention.py",
    "moge/model/modules/dinov2/layers/block.py",
    "moge/model/modules/dinov2/layers/dino_head.py",
    "moge/model/modules/dinov2/layers/drop_path.py",
    "moge/model/modules/dinov2/layers/layer_scale.py",
    "moge/model/modules/dinov2/layers/mlp.py",
    "moge/model/modules/dinov2/layers/patch_embed.py",
    "moge/model/modules/dinov2/layers/swiglu_ffn.py",
    "moge/model/modules/dinov2/models/__init__.py",
    "moge/model/modules/dinov2/models/vision_transformer.py",
    # DINOv2Encoder reaches these through importlib rather than an import
    # statement, so they do not show up in a static closure.
    "moge/model/modules/dinov2/hub/__init__.py",
    "moge/model/modules/dinov2/hub/backbones.py",
    "moge/model/modules/dinov2/hub/utils.py",
    "moge/utils/geometry_torch.py",
    "moge/utils/geometry_numpy.py",
)

# utils3d is likewise absent from PyPI under the name MoGe wants, and MoGe uses
# five of its functions.  Those five live in `visiofirm/inference/moge/_utils3d`
# and are checked against the real package by tests/test_moge_vendor.py.
REWRITES = (
    (
        "try:\n    import utils3d_moge as utils3d\nexcept ImportError:\n    import utils3d\n",
        "from visiofirm.inference.moge import _utils3d as utils3d\n",
    ),
    # Imported by both geometry modules and used by neither; dropping it leaves
    # out `moge/utils/tools.py` and the tqdm and json machinery it carries.
    ("from .tools import timeit\n", ""),
)

# `geometry_numpy` contributes two scipy solvers to the forward pass.  The rest
# of the module is depth-of-field and occlusion-edge code MoGe-2 inference never
# reaches, and it is the only caller of utils3d's numpy half -- so trimming it
# is what keeps `_utils3d` down to the five torch functions it implements.
# Each entry is the import header to emit, then the top-level names to keep.
TRIM = {
    "moge/utils/geometry_numpy.py": (
        "from functools import partial\n\nimport numpy as np\n",
        ("solve_optimal_focal_shift", "solve_optimal_shift"),
    ),
}

TRIM_NOTE = (
    '"""Trimmed from microsoft/MoGe by tools/vendor_moge.py; see ../VENDOR.md.\n\n'
    'Only the definitions MoGe-2 inference reaches are kept.\n"""\n'
)

# `moge/model/__init__.py` upstream imports v1 and v3 as well; v3 needs the CUDA
# extension, so the vendored package gets bare namespace files instead.
PACKAGE_STUBS = ("__init__.py", "model/__init__.py",
                 "model/modules/__init__.py", "utils/__init__.py")

STUB = '"""Vendored from microsoft/MoGe; see ../VENDOR.md."""\n'


def _trim(text: str, header: str, keep: tuple[str, ...]) -> str:
    """Reduce a module to `keep` plus a fixed import header."""
    tree = ast.parse(text)
    kept = [node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in keep]
    missing = set(keep) - {node.name for node in kept}
    if missing:
        raise SystemExit(f"upstream no longer defines {sorted(missing)}")
    bodies = [ast.get_source_segment(text, node) for node in kept]
    return TRIM_NOTE + "\n" + header + "\n\n" + "\n\n\n".join(bodies) + "\n"


def _checkout(destination: Path) -> Path:
    subprocess.run(["git", "clone", "--quiet", UPSTREAM, str(destination)], check=True)
    subprocess.run(["git", "-C", str(destination), "checkout", "--quiet", COMMIT], check=True)
    return destination


def _copy(source: Path) -> None:
    head = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    if head != COMMIT:
        raise SystemExit(f"checkout is at {head}, expected the pinned {COMMIT}")

    if TARGET.exists():
        shutil.rmtree(TARGET)

    for name in FILES:
        # Drop the leading "moge/" so vendor/ *is* the package root and the
        # upstream relative imports ("..utils.geometry_torch") still resolve.
        target = TARGET / Path(name).relative_to("moge")
        target.parent.mkdir(parents=True, exist_ok=True)
        text = (source / name).read_text(encoding="utf-8")
        for old, new in REWRITES:
            text = text.replace(old, new)
        if name in TRIM:
            header, keep = TRIM[name]
            text = _trim(text, header, keep)
        target.write_text(text, encoding="utf-8")

    for stub in PACKAGE_STUBS:
        path = TARGET / stub
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(STUB, encoding="utf-8")

    shutil.copy(source / "LICENSE", TARGET / "LICENSE")
    print(f"vendored {len(FILES)} files from MoGe@{COMMIT[:12]} into {TARGET.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="source", type=Path,
                        help="an existing MoGe checkout, already at the pinned commit")
    arguments = parser.parse_args()

    if arguments.source is not None:
        _copy(arguments.source)
        return 0
    with tempfile.TemporaryDirectory() as scratch:
        _copy(_checkout(Path(scratch) / "MoGe"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
