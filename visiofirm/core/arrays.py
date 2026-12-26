"""The kinds of numpy array the models, the trackers and the 3D code hand one another."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

Doubles = NDArray[np.float64]
Floats = NDArray[np.float32] | NDArray[np.float64]
Bytes = NDArray[np.uint8]
Truths = NDArray[np.bool_]
Integers = NDArray[np.int32] | NDArray[np.int64]
# Whatever type a file holds its colours, intensities and triangles in.
Numbers = Floats | Bytes | Integers | NDArray[np.uint16] | NDArray[np.uint32]
