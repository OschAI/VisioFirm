"""Models that annotate: which one, asked for what, and its answers as predictions.

``choosing`` tells which model a request names and loads it, ``prompting`` what
it is asked for, ``results`` turns its objects into the task's annotations.
``running`` does that for a project's pictures, with ``text`` for OCR;
:mod:`visiofirm.services.detect` does it for one picture and stores nothing.
"""
