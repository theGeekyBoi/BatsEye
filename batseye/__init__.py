"""BatsEye: real-time stereo depth estimation."""
import os as _os

# Must be set before cv2 is imported anywhere.
_os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
_os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

__version__ = "1.4.0"
