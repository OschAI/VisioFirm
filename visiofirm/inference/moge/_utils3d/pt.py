"""Torch helpers, matching `utils3d_moge.pt` for the arguments MoGe passes.

Every function here is reached from `MoGeModel.infer`; nothing else is
implemented, so a future MoGe version that calls something new fails with an
AttributeError at the call site rather than quietly returning the wrong
geometry.

Conventions follow utils3d exactly, because MoGe's recovered focal length and
shift depend on them:

* `uv_map` is normalised to [0, 1] at *pixel centres* -- the first column is
  at 0.5/width, not 0.  Half a pixel of offset here biases the focal solve.
* `pixel_coord_map` uses the "integer-center" convention: pixel [i][j] has
  integer coordinates (j, i).
* Intrinsics are OpenCV layout, x right and y down, and normalised by the
  image size rather than given in pixels.
"""

from __future__ import annotations

import torch


def uv_map(
    size: tuple[int, int],
    *,
    dtype: torch.dtype = torch.float32,
    device: torch.device | None = None,
) -> torch.Tensor:
    """Normalised pixel-centre coordinates, shape ``(height, width, 2)``.

    ``uv[i][j]`` is ``((j + 0.5) / width, (i + 0.5) / height)``, so the map
    spans (0, 0) at the image's top-left corner to (1, 1) at its bottom-right.
    """
    height, width = size
    u = torch.linspace(0.5 / width, 1.0 - 0.5 / width, width, dtype=dtype, device=device)
    v = torch.linspace(0.5 / height, 1.0 - 0.5 / height, height, dtype=dtype, device=device)
    return torch.stack(torch.meshgrid(u, v, indexing="xy"), dim=-1)


def pixel_coord_map(
    size: tuple[int, int],
    *,
    dtype: torch.dtype = torch.float32,
    device: torch.device | None = None,
) -> torch.Tensor:
    """Integer pixel coordinates, shape ``(height, width, 2)``.

    ``coords[i][j]`` is ``(j, i)``: the centre of the pixel, under utils3d's
    "integer-center" convention.
    """
    height, width = size
    u = torch.arange(width, dtype=dtype, device=device)
    v = torch.arange(height, dtype=dtype, device=device)
    return torch.stack(torch.meshgrid(u, v, indexing="xy"), dim=-1)


def sliding_window(
    x: torch.Tensor,
    window_size: int | tuple[int, ...],
    stride: int | tuple[int, ...] = 1,
    *,
    dim: tuple[int, ...],
) -> torch.Tensor:
    """Windows over ``dim``, appended as trailing axes. A view, not a copy.

    ``dim`` is resolved against the *input* rank up front: each `unfold` adds
    an axis, so a negative index would move under the loop's feet.
    """
    axes = tuple(axis % x.ndim for axis in dim)
    sizes = (window_size,) * len(axes) if isinstance(window_size, int) else window_size
    strides = (stride,) * len(axes) if isinstance(stride, int) else stride
    if not len(sizes) == len(strides) == len(axes):
        raise ValueError(f"window_size {sizes}, stride {strides} and dim {axes} must agree in length")
    for axis, size, step in zip(axes, sizes, strides):
        x = x.unfold(axis, size, step)
    return x


def intrinsics_from_focal_center(
    fx: torch.Tensor, fy: torch.Tensor, cx: torch.Tensor, cy: torch.Tensor
) -> torch.Tensor:
    """An OpenCV intrinsics matrix, shape ``(..., 3, 3)``.

    The four arguments are broadcast against each other, which is how MoGe
    pairs per-image focal lengths with a scalar principal point.
    """
    shape = torch.broadcast_shapes(fx.shape, fy.shape, cx.shape, cy.shape)
    fx, fy, cx, cy = (value.expand(shape) for value in (fx, fy, cx, cy))
    zeros, ones = torch.zeros_like(fx), torch.ones_like(fx)
    return torch.stack(
        [fx, zeros, cx, zeros, fy, cy, zeros, zeros, ones],
        dim=-1,
    ).reshape(*shape, 3, 3)


def depth_map_to_point_map(depth: torch.Tensor, intrinsics: torch.Tensor) -> torch.Tensor:
    """Lift a depth map through normalised intrinsics, shape ``(..., H, W, 3)``.

    Reached only when `MoGeModel.infer` is called with ``force_projection``;
    VisioFirm leaves that off and unprojects with its own pixel intrinsics in
    :meth:`visiofirm.inference.depth.DepthMap.unproject`.
    """
    height, width = depth.shape[-2:]
    uv = uv_map((height, width), dtype=depth.dtype, device=depth.device)
    rays = torch.cat([uv, torch.ones_like(uv[..., :1])], dim=-1)
    return (rays * depth[..., None]) @ torch.inverse(intrinsics)[..., None, :, :].mT
