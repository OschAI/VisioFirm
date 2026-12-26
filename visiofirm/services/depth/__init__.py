"""Depth maps, point clouds and 3D boxes for a project's photographs.

A depth estimate is cached on disk beside the image it describes (``maps``),
because the model costs a second or two per image and the 3D view asks for the
same map every time it opens. ``clouds`` lifts a map into points, ``colours``
shows it on the picture, and ``lifting`` stands a 3D box where the object of a
2D outline is, with the geometry in ``fitting``.
"""
