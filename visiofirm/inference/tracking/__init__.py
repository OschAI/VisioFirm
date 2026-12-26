"""Following objects through the frames of a video, from boxes and poses a person drew on some of them.

* ``interpolation`` blends each object linearly from one keyframe to the next.
* ``opencv`` follows each box with an OpenCV tracker, forward from the first
  keyframe. With ``use_keyframes`` it restarts on every later keyframe and
  spreads the drift it finds there back over the segment, so the track meets
  each keyframe exactly.
* ``sam2`` follows objects with SAM 2.1's video model from the earliest
  keyframe; every keyframe's boxes prompt it on their frame.
* ``flow`` moves each joint of a pose with the pixels around it, and ``pose``
  finds the poses of every frame with a YOLO model and pairs them (``poses``).

``methods`` tells which of them this host can run. No torch before a model is
loaded. :mod:`visiofirm.services.tracking` reads the frames and stores the
tracks.
"""
