"""Objects followed by SAM 2.1's video model, through ``transformers``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

import cv2
import numpy as np
import torch
from transformers import Sam2VideoModel, Sam2VideoProcessor
from transformers.models.sam2_video.modeling_sam2_video import (
    Sam2VideoInferenceSession,
    Sam2VideoPositionEmbeddingSine,
)

from visiofirm.core.arrays import Bytes
from visiofirm.domain import Annotation, AnnotationKind, Polygon
from visiofirm.inference.boxes import in_frame
from visiofirm.inference.device import DevicePolicy
from visiofirm.inference.failures import running
from visiofirm.inference.hub import pretrained, sam2_checkpoint
from visiofirm.inference.sam2 import Upscales, drop_grid
from visiofirm.inference.tracking.kinds import Frames, Keyframes, Tracks, boxed
from visiofirm.inference.tracking.pairing import match

OutputType = Literal["bbox", "mask"]


class Sam2Video:
    """The loaded model. What it remembers of a video is in the session, so that runs can share it."""

    def __init__(self, weights: str, *, device: str = "auto") -> None:
        self.policy = DevicePolicy.resolve(device)
        checkpoint = sam2_checkpoint(weights)
        self._processor = pretrained(Sam2VideoProcessor, checkpoint)
        self._model = pretrained(Sam2VideoModel, checkpoint)
        self._model.to(self.policy.torch_device).eval()

    def session(self) -> Sam2VideoInferenceSession:
        made: Sam2VideoInferenceSession = self._processor.init_video_session(
            inference_device=self.policy.torch_device, video_storage_device="cpu", dtype=torch.float32
        )
        return made

    def masks(
        self,
        session: Sam2VideoInferenceSession,
        image: Bytes,
        number: int,
        prompts: Sequence[Annotation],
        objects: Sequence[int],
    ) -> list[Bytes]:
        """Each object's mask on the session's next frame, by number; ``prompts`` are boxes of ``objects``."""
        with running("SAM 2.1"), torch.no_grad():
            # Resized on the CPU whatever the model runs on: Metal rounds a seventh of the values
            # otherwise, and what is followed parts from the CPU's by whole pixels.
            inputs = self._processor(images=cv2.cvtColor(image, cv2.COLOR_BGR2RGB), return_tensors="pt")
            if prompts:
                # All of a frame's boxes in one call: the processor replaces the set of
                # newly prompted objects rather than adding to it, so with one call per
                # box every object but the last lost its prompt and SAM failed.
                self._processor.add_inputs_to_inference_session(
                    inference_session=session,
                    frame_idx=number,
                    obj_ids=[at + 1 for at in objects],
                    input_boxes=[[list(p.box.xyxy) for p in prompts if p.box is not None]],
                    original_size=inputs["original_sizes"][0],
                )
            output = self._model(
                inference_session=session, frame=inputs["pixel_values"][0].to(self.policy.torch_device)
            )
            if prompts:  # the person's boxes are what is on this frame
                return []
            processor: Upscales = self._processor
            [masks] = processor.post_process_masks(
                [output.pred_masks], original_sizes=inputs["original_sizes"]
            )
            return [mask[0].cpu().numpy().astype(np.uint8) for mask in masks]

    def close(self) -> None:
        del self._model, self._processor
        # The model that looks at the frames is the one of pictures: both keep a grid.
        drop_grid()
        Sam2VideoPositionEmbeddingSine.build_sine_position_embedding(
            torch.Size([1, 1, 1, 1]), "cpu", torch.float32, 2
        )


class Sam2Tracker:
    """Every keyframe's objects, one frame at a time.

    The session is fresh per run and starts on the earliest keyframe. Every
    keyframe's boxes are prompts on their frame: a box on an object already
    followed corrects it there, any other box starts a new object.
    """

    def __init__(self, model: Sam2Video, output_type: OutputType) -> None:
        self._model = model
        self._output_type = output_type

    def follow(self, frames: Frames, keyframes: Keyframes, size: tuple[int, int]) -> Tracks:
        session = self._model.session()
        # Each object where it was last seen; its SAM object id is its index + 1.
        followed: list[Annotation] = []
        out: Tracks = {}
        for number, (n, image) in enumerate(frames):
            prompts = [one for one in keyframes.get(n, ()) if one.box is not None]
            objects = _prompted(followed, prompts)
            for at, mask in enumerate(self._model.masks(session, image, number, prompts, objects)):
                if (found := self._from_mask(mask, followed[at], size)) is not None:
                    out.setdefault(n, []).append(found)
                    if (bounds := found.bounds) is not None:
                        followed[at] = boxed(followed[at], bounds)
        return out

    def _from_mask(self, mask: Bytes, one: Annotation, size: tuple[int, int]) -> Annotation | None:
        """The largest region of one propagated mask, as a box or a polygon."""
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        contour = max(contours, key=cv2.contourArea)
        if self._output_type == "bbox":
            box = in_frame(cv2.boundingRect(contour), size)
            return None if box is None else boxed(one, box)
        flat = cv2.approxPolyDP(contour, 0.001 * cv2.arcLength(contour, True), True).flatten().tolist()
        if len(flat) < 6 or (polygon := Polygon.from_flat(flat)).is_flat:
            return None
        shaped = Annotation(one.label, AnnotationKind.POLYGON, polygon=polygon, confidence=1.0)
        return replace(shaped, track_id=one.track_id, attributes=one.attributes)


def _prompted(followed: list[Annotation], prompts: Sequence[Annotation]) -> list[int]:
    """The object each keyframe box prompts, by index into ``followed``.

    A box goes to the object it matches (same label, nearest centre); any
    other box starts a new object.  ``followed`` is updated in place.
    """
    paired = {j: i for i, j in match(followed, prompts)}
    indices = []
    for j, prompt in enumerate(prompts):
        i = paired.get(j)
        if i is None:
            i = len(followed)
            followed.append(prompt)
        else:
            followed[i] = prompt
        indices.append(i)
    return indices
