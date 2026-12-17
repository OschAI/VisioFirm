import logging
import os
import warnings
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image

from visiofirm.config import WEIGHTS_FOLDER
from visiofirm.domain import BBox
from visiofirm.errors import InferenceFailed, ValidationFailed
from visiofirm.inference.detection import Detection
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.hub import DEFAULT_SAM2, sam2_checkpoint
from visiofirm.inference.registry import ULTRALYTICS_HINT, Segmenter, ultralytics_installed
from visiofirm.utils.downloader import get_or_download_model

os.makedirs(WEIGHTS_FOLDER, exist_ok=True)
logger = logging.getLogger(__name__)

# The TorchScript text encoders Ultralytics prompts YOLOE and YOLO-World with,
# by the model's `text_model` family. CLIP variants come from the `clip`
# package, which keeps its own cache.
_TEXT_ENCODERS = {"mobileclip": "mobileclip_blt.ts", "mobileclip2": "mobileclip2_b.ts"}


def class_name_map(mapping: dict[str, str], class_name: str) -> str:
    """The project's spelling of a class the model reported."""
    return mapping.get(class_name.lower(), class_name)


def _shared_result(detections: list[Detection]) -> dict[str, np.ndarray | list[str]]:
    """Detections in the result shape every model path returns."""
    return {
        "boxes": np.array([d.box.xyxy for d in detections], dtype=np.float32).reshape(-1, 4),
        "scores": np.array([d.score for d in detections], dtype=np.float32),
        "labels": [d.label for d in detections],
    }


class ImageProcessor:
    def __init__(
        self,
        model_type: str = "yolo",
        yolo_model_path: str = "yolov10x.pt",
        sam2_model_path: str = DEFAULT_SAM2,
        device: str = "auto",
        box_threshold: float = 0.2,
        text_threshold: float = 0.3,
        segmentation_min_area: int = 100,
        verbose: bool = False,
        segmenter: str = "auto",
    ):
        self.policy = DevicePolicy.resolve(device)
        self.device_str = self.policy.device
        self.device = self.policy.torch_device
        self.model_type = model_type.lower()
        self.yolo_model_path = yolo_model_path
        self.sam2_model_path = sam2_model_path
        self.box_threshold = box_threshold
        self.text_threshold = text_threshold
        self.segmentation_min_area = segmentation_min_area
        self.verbose = verbose
        self._clip: tuple | None = None
        self.segmenter_name = segmenter
        self._segmenter: Segmenter | None = None
        self._prompted: list[str] | None = None

        if self.model_type == "clip":
            # Skip loading YOLO/DINO/SAM for classification
            return

        if self.model_type == "rtdetr":
            from visiofirm.inference.detection import RTDetrDetector

            self.rtdetr = RTDetrDetector(weights=self.yolo_model_path, device=self.device_str)
        elif self.model_type == "yolo":
            if not ultralytics_installed():
                raise InferenceFailed(
                    "YOLO models need the Ultralytics extra", model=yolo_model_path, hint=ULTRALYTICS_HINT
                )
            from ultralytics import YOLO

            self.yolo_model_path = get_or_download_model(self.yolo_model_path)
            self.yolo_model = YOLO(model=self.yolo_model_path)
        elif self.model_type in ["grounding_dino_tiny", "grounding_dino_base"]:
            from visiofirm.inference.detection import GroundingDinoDetector

            variant = self.model_type.removeprefix("grounding_dino_")
            self.dino_model = GroundingDinoDetector(variant=variant, device=self.device_str)
        else:
            raise ValidationFailed(
                "Unsupported model type",
                model_type=model_type,
                supported=["rtdetr", "yolo", "clip", "grounding_dino_tiny", "grounding_dino_base"],
            )

    @property
    def segmenter(self) -> Segmenter:
        """Load the box-to-mask model on first use.

        Only segmentation projects turn boxes into masks, so a box project
        never pays for it. ``auto`` is EfficientSAM3 when it is installed and
        SAM 2.1 otherwise; passing an explicit SAM weight keeps SAM 2.1.
        """
        if self._segmenter is None:
            from visiofirm.inference import load

            if self.segmenter_name == "sam2" or sam2_checkpoint(self.sam2_model_path) != DEFAULT_SAM2:
                self._segmenter = load("sam2", weights=self.sam2_model_path, device=self.device_str)
            else:
                self._segmenter = load(self.segmenter_name, device=self.device_str)
            logger.info("Pre-annotation masks from %s", self._segmenter.name)
        return self._segmenter

    @property
    def clip(self):
        """Load CLIP on first use.

        It was previously loaded twice in ``__init__`` -- once before the early
        return taken by classification and again at the end -- and
        unconditionally, including for the Grounding DINO paths that never call
        it.  Only label disambiguation and classification need it.
        """
        if self._clip is None:
            from visiofirm.inference.clip import ClipLabeler

            self._clip = ClipLabeler(device=self.device_str)
        return self._clip

    @staticmethod
    def _parse_classes(classes_str: str):
        raw_classes = [c.strip() for c in classes_str.replace(";", ",").split(",") if c.strip()]
        clean_classes = [c.replace("picture of ", "").replace("photo of ", "").strip() for c in raw_classes]
        clean_classes = [c for c in clean_classes if c]
        prompts = [f"{'an' if c[0].lower() in 'aeiou' else 'a'} {c}" for c in clean_classes]
        return prompts, clean_classes

    def _prompt_open_vocabulary(self, labels: list[str]) -> None:
        """Tell an open-vocabulary detector which classes to look for.

        YOLO-World, YOLOE and the YOLO26 text heads detect what they are
        prompted with and nothing else. Without this they fall back to their
        pretrained vocabulary, and the project's own class names only filtered
        the results afterwards -- so asking for "forklift" returned nothing at
        all. A closed-vocabulary model has no ``set_classes`` and is left as
        it is.
        """
        if not labels or self._prompted == labels:
            return
        prompt = getattr(self.yolo_model, "set_classes", None)
        if prompt is not None:
            self._fetch_text_encoder()
            try:
                with warnings.catch_warnings():
                    # Ultralytics loads the encoder with torch.jit, which torch now
                    # flags as deprecated; there is nothing to act on from here.
                    warnings.filterwarnings(
                        "ignore", message=r"`torch\.jit\.load` is deprecated", category=FutureWarning
                    )
                    prompt(labels)
            except Exception as exc:  # noqa: BLE001 - some heads refuse a prompt
                logger.debug("Model %s takes no class prompt: %s", self.yolo_model_path, exc)
        self._prompted = labels

    def _fetch_text_encoder(self) -> None:
        """Put the model's text encoder in Ultralytics' weights folder, where it looks first.

        Left to itself, Ultralytics downloads the encoder (~600 MB) into the
        directory the server happened to start in.
        """
        from ultralytics.utils import SETTINGS
        from ultralytics.utils.downloads import attempt_download_asset

        family = str(getattr(self.yolo_model.model, "text_model", "")).split(":")[0]
        name = _TEXT_ENCODERS.get(family)
        if name is None:
            return
        folder = Path(SETTINGS["weights_dir"])
        if not (folder / name).exists():
            folder.mkdir(parents=True, exist_ok=True)
            attempt_download_asset(folder / name)

    def _run_grounding_dino(self, image, class_list, box_threshold, text_threshold):
        """Open-vocabulary detection, returned in the shared result shape."""
        return _shared_result(
            self.dino_model.detect(
                image, class_list, box_threshold=box_threshold, text_threshold=text_threshold
            )
        )

    def _run_yolo(self, image, class_list, conf_threshold):
        clean_class_set = {c.replace("a ", "").replace("an ", "").strip().lower() for c in class_list}
        class_mapping = {}
        for user_class in class_list:
            user_class_clean = (
                user_class.replace("a ", "")
                .replace("an ", "")
                .replace("photo of ", "")
                .replace("picture of ", "")
                .strip()
            )
            class_mapping[user_class_clean.lower()] = user_class_clean
        results = self.yolo_model.predict(image, conf=conf_threshold, verbose=self.verbose, retina_masks=True)
        boxes = []
        scores = []
        labels = []
        kept_idx = []
        oriented = []
        poses: list[np.ndarray] = []

        # Oriented-box heads (``-obb``, and the YOLO26 ``-text`` region
        # detectors) return their detections in ``obb`` and leave ``boxes``
        # empty, so reading ``boxes`` alone crashed every OBB model.
        if isinstance(results, list) and results and results[0].obb is not None:
            first = results[0]
            names = first.names
            corners = first.obb.xyxyxyxy.cpu().numpy()
            rotated = first.obb.xywhr.cpu().numpy()
            for idx in range(len(rotated)):
                class_name = names.get(int(first.obb.cls[idx])) if isinstance(names, dict) else None
                if not class_name or class_name.lower() not in clean_class_set:
                    continue
                xs, ys = corners[idx][:, 0], corners[idx][:, 1]
                boxes.append([float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())])
                cx, cy, w, h, radians = (float(v) for v in rotated[idx])
                # Ultralytics' angle turns clockwise in image coordinates (y
                # down), which is how the editor draws ``rotation`` too.
                oriented.append(
                    ([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], float(np.degrees(radians)))
                )
                scores.append(float(first.obb.conf[idx]))
                labels.append(class_name_map(class_mapping, class_name))
            return {
                "boxes": np.array(boxes, dtype=np.float32).reshape(-1, 4),
                "scores": np.array(scores, dtype=np.float32),
                "labels": labels,
                "masks": None,
                "oriented": oriented,
            }

        # Newer Ultralytics API (YOLOv5/8/9/10/11/12): list[Results]
        if isinstance(results, list) and len(results) > 0 and hasattr(results[0], "boxes"):
            first = results[0]
            names = first.names

            def resolve_name(idx):
                if isinstance(names, dict):
                    return names.get(idx)
                if isinstance(names, list) and 0 <= idx < len(names):
                    return names[idx]
                return None

            keypoint_xy = getattr(first, "keypoints", None)
            kp_xy = keypoint_xy.xy.cpu().numpy() if keypoint_xy is not None else None
            kp_conf = (
                keypoint_xy.conf.cpu().numpy()
                if keypoint_xy is not None and getattr(keypoint_xy, "conf", None) is not None
                else None
            )

            for idx, box in enumerate(first.boxes):
                x1, y1, x2, y2 = box.xyxy[0]
                conf = box.conf[0]
                cls = box.cls[0]
                icls = int(cls)
                class_name = resolve_name(icls)
                if not class_name:
                    continue
                if class_name.lower() in clean_class_set:
                    user_class_name = class_mapping.get(class_name.lower(), class_name)
                    boxes.append([x1.item(), y1.item(), x2.item(), y2.item()])
                    scores.append(conf.item())
                    labels.append(user_class_name)
                    kept_idx.append(idx)
                    if kp_xy is not None and idx < len(kp_xy):
                        joints = kp_xy[idx]
                        confs = kp_conf[idx] if kp_conf is not None and idx < len(kp_conf) else None
                        rows = []
                        for joint_index, (jx, jy) in enumerate(joints):
                            score = float(confs[joint_index]) if confs is not None else 1.0
                            if score >= 0.5:
                                visibility = 2
                            elif score > 0.05:
                                visibility = 1
                            else:
                                visibility = 0
                            rows.append([float(jx), float(jy), visibility])
                        poses.append(np.array(rows, dtype=np.float32))

            masks = first.masks.data.cpu().numpy().astype(np.float32) if first.masks is not None else None
            if masks is not None:
                # Always, even when nothing was kept: an unfiltered mask stack
                # next to an empty box list paired masks with the wrong boxes.
                masks = masks[kept_idx]
        # Legacy YOLOv5 output compatibility: results.xyxy[0]
        elif hasattr(results, "xyxy"):
            names = getattr(results, "names", {})

            def resolve_name_legacy(idx):
                if isinstance(names, dict):
                    return names.get(idx)
                if isinstance(names, list) and 0 <= idx < len(names):
                    return names[idx]
                return None

            for idx, box in enumerate(results.xyxy[0]):
                x1, y1, x2, y2, conf, cls = box
                if conf < conf_threshold:
                    continue
                icls = int(cls)
                class_name = resolve_name_legacy(icls)
                if not class_name:
                    continue
                if class_name.lower() in clean_class_set:
                    user_class_name = class_mapping.get(class_name.lower(), class_name)
                    boxes.append([x1.item(), y1.item(), x2.item(), y2.item()])
                    scores.append(conf.item())
                    labels.append(user_class_name)
                    kept_idx.append(idx)
            masks = None
        else:
            raise InferenceFailed(
                "Unsupported YOLO output format returned by Ultralytics",
                model=str(self.yolo_model_path),
                returned=type(results).__name__,
            )
        result: dict = {
            "boxes": np.array(boxes, dtype=np.float32),
            "scores": np.array(scores, dtype=np.float32),
            "labels": labels,
            "masks": masks,
        }
        if poses:
            result["keypoints"] = poses
        return result

    def _run_sam2(self, image: Image.Image, boxes: np.ndarray) -> np.ndarray:
        if boxes.size == 0:
            return np.zeros((0, image.size[1], image.size[0]), dtype=np.float32)
        prompts = [
            BBox(x=float(x1), y=float(y1), width=float(x2 - x1), height=float(y2 - y1))
            for x1, y1, x2, y2 in boxes
        ]
        return self.segmenter.segment(image, prompts)

    def get_best_label(self, image, candidate_labels):
        """Pick the likeliest label for a crop. Returns ``(label, confidence)``."""
        best = self.clip.best(image, candidate_labels)
        return best.label, best.score

    def process_image(
        self,
        image: Image.Image,
        classes_str: str,
        mode: str = "BoundingBox",
        box_threshold: float = None,
        text_threshold: float = None,
    ) -> dict:
        box_threshold = box_threshold or self.box_threshold
        text_threshold = text_threshold or self.text_threshold
        prompts, clean_labels = self._parse_classes(classes_str)
        if not prompts:
            raise ValidationFailed("No valid class prompts found", classes=classes_str)
        if mode == "Classification":
            prompts, clean_labels = self._parse_classes(classes_str)
            label, score = self.get_best_label(image, clean_labels)
            return {"labels": [label], "scores": [score]}
        if self.model_type in ["grounding_dino_tiny", "grounding_dino_base"]:
            result = self._run_grounding_dino(image, clean_labels, box_threshold, text_threshold)
            masks = None
        elif self.model_type == "rtdetr":
            result = _shared_result(self.rtdetr.detect(image, clean_labels, box_threshold=box_threshold))
            masks = None
        else:
            self._prompt_open_vocabulary(clean_labels)
            result = self._run_yolo(image, prompts, box_threshold)
            masks = result.get("masks", None)
        if isinstance(result["boxes"], torch.Tensor):
            result["boxes"] = result["boxes"].cpu().numpy()
        if isinstance(result["scores"], torch.Tensor):
            result["scores"] = result["scores"].cpu().numpy()
        boxes = result["boxes"]
        scores = result["scores"]
        labels = result["labels"]
        if self.model_type == "yolo":
            is_seg_model = masks is not None
            if mode == "Segmentation":
                if not is_seg_model:
                    masks = self._run_sam2(image, boxes)
            elif mode in ["BoundingBox", "OrientedBoundingBox", "Pose"]:
                if is_seg_model:
                    valid_idx = []
                    new_boxes = []
                    for idx, mask in enumerate(masks):
                        mask_uint8 = (mask > 0).astype(np.uint8)
                        x, y, w, h = cv2.boundingRect(mask_uint8)
                        if w > 0 and h > 0:
                            valid_idx.append(idx)
                            new_boxes.append([x, y, x + w, y + h])
                    if valid_idx:
                        boxes = np.array(new_boxes, dtype=np.float32)
                        scores = scores[valid_idx]
                        labels = [labels[j] for j in valid_idx]
                masks = None
        if masks is not None:
            valid = []
            new_boxes = []
            new_masks = [] if mode == "Segmentation" else None
            for i, mask in enumerate(masks):
                mask_uint8 = (mask > 0).astype(np.uint8)
                x, y, w, h = cv2.boundingRect(mask_uint8)
                if w > 0 and h > 0:
                    valid.append(i)
                    new_boxes.append([x, y, x + w, y + h])
                    if mode == "Segmentation":
                        new_masks.append(mask)
            if valid:
                boxes = np.array(new_boxes, dtype=np.float32)
                scores = scores[valid]
                labels = [labels[i] for i in valid]
                if mode == "Segmentation":
                    masks = np.array(new_masks)
        if mode == "OrientedBoundingBox" and self.model_type == "yolo" and result.get("oriented"):
            # An oriented model in an oriented project: keep the angle.
            return {
                "boxes": np.array([box for box, _ in result["oriented"]], dtype=np.float32),
                "rotations": [angle for _, angle in result["oriented"]],
                "scores": scores,
                "labels": labels,
            }
        if mode in ["BoundingBox", "OrientedBoundingBox", "Pose"]:
            if mode == "Pose":
                return {
                    "boxes": boxes,
                    "scores": scores,
                    "labels": labels,
                    "keypoints": result.get("keypoints", []),
                }
            return {"boxes": boxes, "scores": scores, "labels": labels}
        elif mode == "Segmentation":
            if masks is None:
                masks = self._run_sam2(image, boxes)
            return {"boxes": boxes, "scores": scores, "labels": labels, "masks": masks}
        else:
            raise ValidationFailed(
                "Unsupported annotation mode",
                mode=mode,
                supported=["BoundingBox", "OrientedBoundingBox", "Segmentation", "Classification", "Pose"],
            )


# The former ``PreAnnotator`` class lived here.  It owned a sqlite connection,
# embedded the pre-1.4 table layout and duplicated the detection loop; its job
# now belongs to visiofirm.services.preannotate, which persists through
# ProjectRepository.  ImageProcessor above is the model wrapper it used.
