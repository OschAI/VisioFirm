"""Evaluating a prediction run against the Final (human) annotations.

Each task is measured the way its annotation type can be measured: boxes,
polygons and 3D boxes by IoU, keypoints by OKS, video events by frame and
segments by temporal IoU, image classes by label sets, and OCR text regions
both as detections and by CER and WER (per language too). For every object
task the result includes per-class precision, recall, F1, AP, mAP@0.5 and
mAP@0.5:.95, a confusion matrix with a background row and column, and per-item
TP/FP/FN counts. Evaluations are stored as JSON so they read back unchanged.
"""
