"""Camera negotiation logic, with simulated cameras (no hardware needed)."""
import threading
import time

from batseye.capture.camera import is_virtual, size_ladder
from batseye.capture.sources import LiveStereoSource


class FakeCam:
    def __init__(self, index, size=None, fail=0):
        self.index, self.size, self.fail_count = index, size, fail
        self.target = (1280, 720)
        self.requested = None

    def request_size(self, s):
        self.requested = s
        self.target = s


def run_supervisor(src, seconds=1.3):
    src._running = True
    t = threading.Thread(target=src._supervise, daemon=True)
    t.start()
    time.sleep(seconds)
    src._running = False


def make(left, right):
    src = LiveStereoSource.__new__(LiveStereoSource)
    src.left, src.right = left, right
    src.ladder = size_ladder(1280, 720)
    src.note = ""
    return src


def test_ladder():
    assert size_ladder(1280, 720) == [(1280, 720), (960, 540), (640, 480), (640, 360)]
    assert size_ladder(640, 480) == [(640, 480), (640, 360)]


def test_steps_down_when_second_camera_cannot_start():
    L = FakeCam(1, size=(1280, 720))
    R = FakeCam(2, size=None, fail=2)
    src = make(L, R)
    run_supervisor(src)
    assert L.requested == (960, 540) and R.target == (960, 540)
    assert "USB" in src.note


def test_matches_sizes():
    L = FakeCam(1, size=(1280, 720))
    R = FakeCam(2, size=(640, 480))
    run_supervisor(make(L, R))
    assert L.requested == (640, 480) and R.requested is None


def test_virtual_names():
    assert is_virtual("NVIDIA Broadcast")
    assert is_virtual("OBS Virtual Camera")
    assert not is_virtual("USB2.0 HD UVC WebCam")


# The device list from the user's laptop (DirectShow order, 2026-11-13).
LAPTOP = ["EMEET SmartCam C60E 4K", "USB2.0 FHD UVC WebCam", "EMEET SmartCam C60E 4K",
          "Camera (NVIDIA Broadcast)", "OBS Virtual Camera"]


def test_identical_pair_is_the_stereo_rig():
    from batseye.capture.camera import identical_pair
    assert identical_pair(LAPTOP) == (0, 2)


def test_resolve_finds_cameras_by_name_after_renumbering():
    from batseye.capture.camera import occurrence, resolve_pair
    from batseye.config import CameraConfig
    # stale indices from yesterday, no names stored yet -> the identical pair
    cfg = CameraConfig(left_index=2, right_index=1)
    assert resolve_pair(cfg, LAPTOP)[:2] == (0, 2)
    # names stored (right = second EMEET); then a new device appears in front
    cfg = CameraConfig(left_name=LAPTOP[2], left_occurrence=occurrence(LAPTOP, 2),
                       right_name=LAPTOP[0], right_occurrence=occurrence(LAPTOP, 0))
    assert resolve_pair(cfg, LAPTOP)[:2] == (2, 0)
    moved = ["OBS Virtual Camera"] + LAPTOP[:4]
    assert resolve_pair(cfg, moved)[:2] == (3, 1)
    # no names available (non-Windows): fall back to indices
    assert resolve_pair(CameraConfig(left_index=4, right_index=5), [])[:2] == (4, 5)
