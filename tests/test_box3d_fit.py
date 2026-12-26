"""One-click fitting of a 3D box to the points of an outline."""

from __future__ import annotations

import math

import box3d_fixtures
import numpy as np
import pytest

from visiofirm.domain import Box3D
from visiofirm.inference.depth import DepthMap, Intrinsics

project = box3d_fixtures.project


# ------------------------------------------------------------- one-click fit
def _visible_surface(box: Box3D, per_face: int = 1500) -> np.ndarray:
    """Points on the faces of ``box`` that a camera at the origin can see."""
    rng = np.random.default_rng(7)
    rotation = np.array(box.rotation())
    centre = np.array([box.cx, box.cy, box.cz])
    half = np.array([box.width, box.height, box.length]) / 2
    seen = []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            normal = rotation[:, axis] * sign
            face_centre = centre + normal * half[axis]
            if normal @ face_centre >= 0:  # faces away from the camera
                continue
            local = rng.uniform(-1, 1, (per_face, 3)) * half
            local[:, axis] = sign * half[axis]
            seen.append(centre + local @ rotation.T)
    return np.concatenate(seen)


def _same_heading(a: float, b: float) -> bool:
    """Yaws equal up to a half turn: a box has no front a fit could see."""
    return abs((a - b + math.pi / 2) % math.pi - math.pi / 2) < math.radians(2)


def test_a_box_seen_corner_on_is_fitted_to_its_own_size_and_heading() -> None:
    from visiofirm.services.depth.fitting import fit_box

    truth = Box3D(cx=1.0, cy=0.4, cz=12.0, length=4.2, width=1.8, height=1.5, yaw=0.6)
    fitted = fit_box(_visible_surface(truth))

    assert _same_heading(fitted.yaw, truth.yaw)
    assert fitted.length == pytest.approx(4.2, rel=0.08)
    assert fitted.width == pytest.approx(1.8, rel=0.08)
    assert fitted.height == pytest.approx(1.5, rel=0.08)
    assert (fitted.cx, fitted.cy, fitted.cz) == pytest.approx((1.0, 0.4, 12.0), abs=0.15)
    assert (fitted.pitch, fitted.roll) == (0.0, 0.0)


def test_a_face_seen_square_on_gets_depth_behind_it_not_in_front() -> None:
    from visiofirm.services.depth.fitting import fit_box

    # A 2 m-wide wall at 10 m: only the front is visible, so nothing says how
    # deep it is. The box grows away from the camera, the face stays put.
    rng = np.random.default_rng(1)
    face = np.column_stack((rng.uniform(-1, 1, 4000), rng.uniform(-0.5, 0.5, 4000), np.full(4000, 10.0)))
    fitted = fit_box(face)

    assert fitted.length == pytest.approx(2.0, rel=0.05)
    assert fitted.width == pytest.approx(0.8, rel=0.05)
    near = fitted.cz - fitted.width / 2
    assert near == pytest.approx(10.0, abs=0.05)


def test_an_outline_lifts_to_the_object_and_ignores_the_wall_behind(project, monkeypatch) -> None:
    from visiofirm.services.depth import lifting

    # A 40x30 px object 8 m out, in front of a wall at 20 m, and an outline
    # drawn a few pixels too generously, so it catches some of the wall.
    camera = Intrinsics(fx=100.0, fy=100.0, cx=80.0, cy=60.0)
    data = np.full((120, 160), 20.0, dtype=np.float32)
    data[45:75, 60:100] = 8.0
    fake = DepthMap(data=data, model="test", intrinsics=camera)
    monkeypatch.setattr(lifting, "map_of", lambda *a, **k: fake)
    monkeypatch.setattr("visiofirm.db.depth.DepthMaps.get", lambda *_: None)

    image = project.images.all()[0]
    box = lifting.lift_mask(project, image.path, [(56, 41), (104, 41), (104, 79), (56, 79)])

    assert box.length == pytest.approx(40 * 8 / 100, rel=0.15)
    assert box.height == pytest.approx(30 * 8 / 100, rel=0.15)
    assert box.cz - box.width / 2 == pytest.approx(8.0, abs=0.1)
    assert abs(box.cx) < 0.1 and abs(box.cy) < 0.1


CAMERA = Intrinsics(fx=500.0, fy=500.0, cx=320.0, cy=240.0)


def test_a_box_that_already_fits_its_outline_is_left_alone() -> None:
    from visiofirm.services.depth.fitting import fit_to_silhouette, projected_bounds

    box = Box3D(cx=0.0, cy=0.0, cz=10.0, length=4.0, width=1.8, height=1.5, yaw=0.3)
    outline = projected_bounds(box, CAMERA)

    assert fit_to_silhouette(box, outline, CAMERA, (640, 480)) == box


def test_a_box_stretched_along_the_line_of_sight_is_cut_back_to_the_object() -> None:
    """Depth noise made a person forty metres deep; their outline says otherwise."""
    from visiofirm.services.depth.fitting import fit_to_silhouette, projected_bounds

    person = Box3D(cx=1.0, cy=0.0, cz=30.0, length=0.6, width=0.6, height=1.8, yaw=0.0)
    outline = projected_bounds(person, CAMERA)
    smeared = Box3D(cx=1.0, cy=0.0, cz=30.0, length=40.0, width=0.6, height=1.8, yaw=0.0)

    fitted = fit_to_silhouette(smeared, outline, CAMERA, (640, 480))

    assert fitted.length <= 1.5 * 1.8 + 1e-9, "the depth along the ray is what gave way"
    assert (fitted.width, fitted.height) == (0.6, 1.8), "the sides the photo measures are kept"
    left, top, right, bottom = projected_bounds(fitted, CAMERA)
    assert left >= 0 and top >= 0 and right <= 640 and bottom <= 480


def test_a_box_never_reaches_past_the_edge_of_the_image() -> None:
    """An object cut by the image's left edge, with the box running off it."""
    from visiofirm.services.depth.fitting import (
        SILHOUETTE_MARGIN,
        SILHOUETTE_PIXELS,
        fit_to_silhouette,
        projected_bounds,
    )

    box = Box3D(cx=-4.5, cy=0.5, cz=6.0, length=4.5, width=1.8, height=1.5, yaw=0.6)
    assert projected_bounds(box, CAMERA)[0] < 0, "the setup really runs off the image"

    fitted = fit_to_silhouette(box, (0.0, 150.0, 120.0, 330.0), CAMERA, (640, 480))

    left, _, right, _ = projected_bounds(fitted, CAMERA)
    assert left >= -0.5 and right <= 120 * (1 + SILHOUETTE_MARGIN) + SILHOUETTE_PIXELS + 0.5


def test_a_corner_behind_the_camera_is_brought_in_front_of_it() -> None:
    from visiofirm.services.depth.fitting import fit_to_silhouette, projected_bounds

    box = Box3D(cx=0.0, cy=0.3, cz=1.2, length=3.0, width=0.8, height=0.5, yaw=0.0)
    assert projected_bounds(box, CAMERA) is None

    fitted = fit_to_silhouette(box, (200.0, 200.0, 440.0, 400.0), CAMERA, (640, 480))

    assert projected_bounds(fitted, CAMERA) is not None
