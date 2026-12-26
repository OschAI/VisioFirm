"""Model execution.

Nothing here imports torch before a model is loaded: the platform process lists
and describes the models without ever running one.
"""

import os

# What Metal has no code for runs on the CPU, with torch's own warning, where it would
# fail the model. Torch reads this as it is imported.
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
