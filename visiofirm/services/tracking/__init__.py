"""Tracking the objects of a video's keyframes, and storing what is found.

``running`` gives the video's frames (``frames``) to one of the ways of
:mod:`visiofirm.inference.tracking`, after ``linking`` gave every object a
track, the same one on each keyframe.

Results are stored as predictions with origin ``tracker:<method>`` so the
editor can tell them from the keyframes. A run replaces the tracked labels'
predictions over its range; human annotations are never touched.
"""
