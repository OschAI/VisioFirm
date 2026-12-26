"""MoGe-2 monocular geometry, wrapped for VisioFirm.

MoGe-2 returns three things VisioFirm's 3D editor needs and YOLO26's depth
heads do not: metric depth that does not saturate, a validity mask, and the
camera intrinsics it inferred for the shot.  Measured on sample photographs
the YOLO heads top out around 51 m, so a road
running to the horizon came back as a wall; MoGe-2 resolves the same scene to
several hundred metres.

The model code lives under ``vendor/`` and is third-party; see ``VENDOR.md``.
``estimating`` is the adapter between it and VisioFirm.
"""
