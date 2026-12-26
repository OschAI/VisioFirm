"""The vendored MoGe-2 code and the utils3d slice it is wired to.

The risk this file covers is drift: `visiofirm/inference/moge/_utils3d` stands
in for a package MoGe normally imports, and a convention mismatch there would
not crash -- it would quietly bias the focal length MoGe solves for, and every
3D box would lean. See ``visiofirm/inference/moge/VENDOR.md``.
"""

from __future__ import annotations

import importlib.util

import pytest
from cached_models import moge_cached

torch = pytest.importorskip("torch", reason="depth needs the inference extra")

from visiofirm.inference.depth import DEFAULT_MODEL, DEPTH_MODELS, model_named  # noqa: E402
from visiofirm.inference.moge import _utils3d as shim  # noqa: E402
from visiofirm.inference.moge.estimating import REPOSITORIES  # noqa: E402

# Installed only when someone is comparing against upstream; see VENDOR.md.
HAS_REFERENCE = importlib.util.find_spec("utils3d_moge") is not None


# --------------------------------------------------------------- the vendored tree
def test_the_vendored_model_imports_without_the_moge_package() -> None:
    """The whole point of vendoring: no `moge`, no `utils3d`, no flex-gemm."""
    from visiofirm.inference.moge.vendor.model.v2 import MoGeModel

    assert hasattr(MoGeModel, "from_pretrained")
    assert importlib.util.find_spec("moge") is None, "a real moge install would mask the vendored one"


def test_every_catalogue_entry_resolves() -> None:
    names = [spec.name for spec in DEPTH_MODELS]
    assert len(names) == len(set(names)), "duplicate model name"
    assert DEFAULT_MODEL in names
    assert model_named(DEFAULT_MODEL).backend == "moge", "the default must be the metric backend"
    for spec in DEPTH_MODELS:
        if spec.backend == "moge":
            assert spec.name in REPOSITORIES, f"{spec.name} has no checkpoint"
            assert spec.predicts_intrinsics
        else:
            assert not spec.predicts_intrinsics


def test_an_unknown_model_is_rejected_with_the_list_of_known_ones() -> None:
    from visiofirm.errors import ValidationFailed

    with pytest.raises(ValidationFailed) as caught:
        model_named("midas-v3")
    assert "moge-2-vitl" in caught.value.context["supported"]


# ------------------------------------------------------------------ conventions
def test_uv_map_samples_pixel_centres() -> None:
    """Half a pixel of offset here biases MoGe's focal solve."""
    uv = shim.pt.uv_map((4, 8))
    assert uv.shape == (4, 8, 2)
    assert uv[0, 0].tolist() == pytest.approx([0.5 / 8, 0.5 / 4])
    assert uv[-1, -1].tolist() == pytest.approx([1 - 0.5 / 8, 1 - 0.5 / 4])


def test_pixel_coord_map_uses_the_integer_centre_convention() -> None:
    coords = shim.pt.pixel_coord_map((4, 8))
    assert coords[0, 0].tolist() == [0.0, 0.0]
    assert coords[3, 7].tolist() == [7.0, 3.0]


def test_sliding_window_resolves_negative_axes_against_the_input_rank() -> None:
    """Each unfold appends an axis, so a negative index would drift mid-loop."""
    windows = shim.pt.sliding_window(torch.arange(2 * 5 * 7).reshape(2, 5, 7), 3, 1, dim=(-2, -1))
    assert windows.shape == (2, 3, 5, 3, 3)
    assert torch.equal(windows[0, 0, 0], torch.tensor([[0, 1, 2], [7, 8, 9], [14, 15, 16]]))


def test_intrinsics_broadcast_a_scalar_principal_point_over_a_batch() -> None:
    focal = torch.tensor([1.0, 2.0])
    centre = torch.tensor(0.5)
    matrices = shim.pt.intrinsics_from_focal_center(focal, focal, centre, centre)
    assert matrices.shape == (2, 3, 3)
    assert matrices[1].tolist() == [[2.0, 0.0, 0.5], [0.0, 2.0, 0.5], [0.0, 0.0, 1.0]]


def test_unprojection_inverts_the_intrinsics_it_was_given() -> None:
    depth = torch.full((1, 6, 8), 3.0)
    camera = shim.pt.intrinsics_from_focal_center(
        torch.tensor([1.2]), torch.tensor([1.2]), torch.tensor(0.5), torch.tensor(0.5)
    )
    points = shim.pt.depth_map_to_point_map(depth, camera)

    assert points.shape == (1, 6, 8, 3)
    assert torch.allclose(points[..., 2], depth)
    # Reproject: x * fx / z + cx must land back on the pixel centre it came from.
    uv = shim.pt.uv_map((6, 8))
    back_x = points[0, ..., 0] * 1.2 / points[0, ..., 2] + 0.5
    assert torch.allclose(back_x, uv[..., 0], atol=1e-5)


# ------------------------------------------------------ parity with the real package
@pytest.mark.skipif(not HAS_REFERENCE, reason="utils3d_moge is not installed")
def test_every_shimmed_function_matches_utils3d() -> None:
    """Run after re-vendoring: `pip install 'utils3d_moge @ git+...'` first."""
    import utils3d_moge

    window_input = torch.randn(2, 9, 11)
    grid_input = torch.randn(13, 17, 2)
    focal, centre = torch.rand(4) + 0.5, torch.tensor(0.5)
    camera = shim.pt.intrinsics_from_focal_center(focal, focal, centre, centre)
    depth = torch.rand(4, 6, 8) + 1.0

    checks: list[tuple[str, torch.Tensor, torch.Tensor]] = [
        ("uv_map", shim.pt.uv_map((7, 5)), utils3d_moge.pt.uv_map((7, 5))),
        ("pixel_coord_map", shim.pt.pixel_coord_map((7, 5)), utils3d_moge.pt.pixel_coord_map((7, 5))),
        (
            "sliding_window keyword",
            shim.pt.sliding_window(window_input, window_size=3, stride=1, dim=(-2, -1)),
            utils3d_moge.pt.sliding_window(window_input, window_size=3, stride=1, dim=(-2, -1)),
        ),
        (
            "sliding_window positional",
            shim.pt.sliding_window(grid_input, (3, 5), 1, dim=(0, 1)),
            utils3d_moge.pt.sliding_window(grid_input, (3, 5), 1, dim=(0, 1)),
        ),
        (
            "intrinsics_from_focal_center",
            camera,
            utils3d_moge.pt.intrinsics_from_focal_center(focal, focal, centre, centre),
        ),
        (
            "depth_map_to_point_map",
            shim.pt.depth_map_to_point_map(depth, camera),
            utils3d_moge.pt.depth_map_to_point_map(depth, intrinsics=camera),
        ),
    ]
    for label, mine, theirs in checks:
        assert mine.shape == theirs.shape, label
        assert torch.allclose(mine.float(), theirs.float(), atol=1e-6), label


# --------------------------------------------------------------- the real thing
@pytest.mark.skipif(
    not moge_cached("moge-2-vits-normal"), reason="moge-2-vits is not among the model weights"
)
def test_moge_returns_metric_depth_and_a_camera() -> None:
    """The claim the 3D feature rests on: metres, not disparity."""
    import numpy as np

    from visiofirm.inference.depth import estimate

    rng = np.random.default_rng(0)
    image = rng.integers(0, 255, (180, 240, 3), dtype=np.uint8)
    depth = estimate(image, model="moge-2-vits", device="cpu")

    assert depth.data.shape == (180, 240)
    assert depth.intrinsics is not None, "MoGe must report the camera it inferred"
    assert 10.0 < depth.intrinsics.hfov_degrees < 170.0
    assert depth.valid.any(), "no usable pixel at all"
    assert depth.range[0] > 0.0
