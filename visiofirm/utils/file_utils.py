import json
import logging

import yaml
from PIL import Image
from rapidfuzz.distance import Levenshtein

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def is_valid_image(file_path):
    """Verify if the file is a valid image."""
    try:
        with Image.open(file_path) as img:
            img.verify()  # Verify image integrity
        return True
    except Exception as e:
        logger.error(f"Invalid image detected: {file_path}, error: {e}")
        return False


class CocoAnnotationParser:
    def __init__(self, coco_json_path):
        with open(coco_json_path) as f:
            self.coco_data = json.load(f)
        self.categories = {cat["id"]: cat["name"] for cat in self.coco_data.get("categories", [])}
        self.images_dict = {img["id"]: img["file_name"] for img in self.coco_data.get("images", [])}
        self.annotations_by_image = {}
        for anno in self.coco_data.get("annotations", []):
            image_id = anno["image_id"]
            if image_id not in self.annotations_by_image:
                self.annotations_by_image[image_id] = []
            self.annotations_by_image[image_id].append(anno)
        logger.info(f"Initialized COCO parser for {coco_json_path}")

    def get_annotations_for_image(self, image_file_name):
        for img_id, file_name in self.images_dict.items():
            if file_name == image_file_name:
                if img_id in self.annotations_by_image:
                    annotations = [
                        {
                            "category_name": self.categories.get(anno["category_id"], "unknown"),
                            "bbox": anno.get("bbox"),
                            "segmentation": anno.get("segmentation"),
                        }
                        for anno in self.annotations_by_image[img_id]
                    ]
                    # logger.info(f"Retrieved {len(annotations)} COCO annotations for {image_file_name}")
                    return annotations
                else:
                    logger.info(f"No COCO annotations found for {image_file_name}")
                    return []
        logger.info(f"Image {image_file_name} not found in COCO annotations")
        return []


class YoloAnnotationParser:
    """The class names in a YOLO ``data.yaml``, by the id the label files use."""

    def __init__(self, yaml_path):
        with open(yaml_path, encoding="utf-8") as f:
            self.yaml_data = yaml.safe_load(f)
        names = self.yaml_data.get("names") or []
        # Both forms are in use: a list, and an ``{id: name}`` mapping.
        pairs = names.items() if isinstance(names, dict) else enumerate(names)
        self.classes = {int(index): str(name) for index, name in pairs}
        logger.info(f"Initialized YOLO parser for {yaml_path}")


class NameMatcher:
    def __init__(self, project_classes, similarity_threshold=0.85):
        self.project_classes = [cls.strip() for cls in project_classes if cls.strip()]
        self.similarity_threshold = similarity_threshold
        logger.info(f"Initialized NameMatcher with {len(self.project_classes)} project classes")

    def match(self, annotation_class):
        if not annotation_class or not self.project_classes:
            logger.warning("No annotation class or project classes provided for matching")
            return None

        annotation_class = annotation_class.strip()
        best_match = None
        best_similarity = 0.0

        for project_class in self.project_classes:
            distance = Levenshtein.distance(annotation_class.lower(), project_class.lower())
            max_len = max(len(annotation_class), len(project_class))
            if max_len == 0:
                continue
            similarity = 1.0 - (distance / max_len)

            if similarity > best_similarity and similarity >= self.similarity_threshold:
                best_similarity = similarity
                best_match = project_class

        # logger.info(f"Matched '{annotation_class}' to '{best_match}' with similarity {best_similarity}")
        return best_match
