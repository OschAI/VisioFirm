"""Download the models the browser suites use, before several servers ask for them at once.

They go where VisioFirm looks for them: ``VISIOFIRM_CACHE_DIR/weights`` (the folder
to give the suites as ``VF_WEIGHTS``) and the Hugging Face cache. Each is loaded the
way the server loads it, so exactly the files it needs are fetched. A suite that uses
another model needs it here.
"""

from transformers import Sam2VideoModel, Sam2VideoProcessor

from visiofirm.inference import depth
from visiofirm.inference.hub import DEFAULT_SAM2, pretrained
from visiofirm.inference.moge.estimating import MoGe
from visiofirm.inference.sam2 import Sam2Segmenter
from visiofirm.inference.weights import get_or_download_model

get_or_download_model("yolo26n.pt")
MoGe(depth.DEFAULT_MODEL, device="cpu")
Sam2Segmenter(device="cpu")
pretrained(Sam2VideoProcessor, DEFAULT_SAM2)
pretrained(Sam2VideoModel, DEFAULT_SAM2)
