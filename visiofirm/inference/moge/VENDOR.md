# Vendored MoGe-2

`vendor/` holds the MoGe-2 forward pass, copied from
[microsoft/MoGe](https://github.com/microsoft/MoGe) at commit
`74fbce054ebed49800de42d0ad0e83495065719a` (2026-08-19).

Regenerate it with:

```bash
python tools/vendor_moge.py                 # clones the pinned commit
python tools/vendor_moge.py --from ../MoGe  # or use a checkout you have
```

That script is the only thing that should ever write into `vendor/`. Point it
at a newer commit by editing `COMMIT` at the top, run it, and run
`pytest tests/test_moge_vendor.py`.

## Why vendor instead of depending on it

MoGe is not published on PyPI, so the only way to depend on it is a direct URL
(`moge @ git+https://github.com/microsoft/MoGe.git`) — and PyPI rejects
packages whose metadata carries direct-URL dependencies, which would mean
VisioFirm itself could no longer be published. Beyond that, installing the
upstream package pulls gradio, trimesh, matplotlib and **flex-gemm**, a Triton
and CUDA extension compiled with `nvcc`. flex-gemm exists for MoGe-3's sparse
volumetric refinement, which VisioFirm does not use; requiring it would mean no
depth at all on a CPU-only or compiler-less machine.

Copying the ~1 000 lines of MoGe-2 model code and the DINOv2 backbone it
already vendors itself keeps `pip install 'visiofirm[inference]'` to one
command on every platform.

## Licences

| Code | Upstream | Licence |
| --- | --- | --- |
| `vendor/model/v2.py`, `vendor/model/utils.py`, `vendor/model/modules/{mlp,conv_stack,dinov2_encoder}.py`, `vendor/utils/*` | Microsoft, MoGe | MIT — `vendor/LICENSE` |
| `vendor/model/modules/dinov2/**` | Meta Platforms, DINOv2 | Apache 2.0 — headers in each file |

Both are compatible with VisioFirm's own Apache 2.0 licence.

## What the script changes

Files are copied byte-for-byte apart from these, all applied by
`tools/vendor_moge.py` so they are reproducible rather than hand-edited:

1. **The `utils3d` import.** Upstream imports `utils3d_moge`, a pinned git fork
   that is not on PyPI; the `utils3d` that *is* on PyPI is an unrelated project
   that would install open3d and scikit-learn. The import is rewritten to
   `visiofirm.inference.moge._utils3d`, which implements the five torch
   functions the forward pass reaches. `tests/test_moge_vendor.py` compares all
   five against the real `utils3d_moge` whenever it is installed.

2. **`from .tools import timeit` is dropped.** Both geometry modules import it
   and neither uses it; removing it leaves out `moge/utils/tools.py` along with
   the json, tqdm and importlib machinery it carries.

3. **`utils/geometry_numpy.py` is trimmed** to `solve_optimal_focal_shift` and
   `solve_optimal_shift`, the two scipy solvers `recover_focal_shift` calls.
   The rest of that module is depth-of-field and occlusion-edge code inference
   never reaches, and it was the only caller of utils3d's numpy half.

4. **Namespace `__init__.py` files are generated.** Upstream's
   `moge/model/__init__.py` imports v1 and v3 as well, and v3 needs flex-gemm.

5. **The leading `moge/` path component is dropped**, so `vendor/` is itself the
   package root and upstream's relative imports resolve unchanged.

Nothing else is edited. In particular the vendored code uses `getattr`/`hasattr`
on module attributes and `from typing import *`, neither of which VisioFirm's
own code does — that is upstream's style and is left alone so the diff against
a new commit stays empty.

## Weights

Checkpoints are pulled from the Hugging Face Hub on first use into
`<weights_dir>/moge/`, alongside every other model VisioFirm downloads. The
repositories are listed in `REPOSITORIES` in `__init__.py`; all are MIT.
