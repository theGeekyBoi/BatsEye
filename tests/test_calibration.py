"""Calibration must recover a known virtual stereo rig (with lens distortion)."""
import numpy as np
import pytest

from batseye.calib.model import StereoCalibration
from batseye.calib.session import CalibrationSession, Capture
from batseye.capture.synthetic_board import SyntheticBoardSource, random_poses


@pytest.fixture(scope="module")
def solved():
    s = SyntheticBoardSource(realtime=False)
    sess = CalibrationSession(s.board, s.rig.size)
    bw = s.board.cfg.squares_x * s.board.square_m
    bh = s.board.cfg.squares_y * s.board.square_m
    for R, t in random_poses(24, bw, bh, seed=21):
        L = s.rig.render(s.img, s.m_per_px, R, t, 0)
        Rr = s.rig.render(s.img, s.m_per_px, R, t, 1)
        dl, dr = s.board.detect(L), s.board.detect(Rr)
        if dl is not None and dr is not None and len(np.intersect1d(dl.ids, dr.ids)) >= 12:
            sess.captures.append(Capture(dl, dr))
    return s, sess.solve(ruler_baseline_mm=float(np.linalg.norm(s.rig.T) * 1000))


def test_recovers_baseline_and_passes_checks(solved):
    src, res = solved
    assert res.error == ""
    assert res.used_views >= 15
    true_b = float(np.linalg.norm(src.rig.T))
    assert abs(res.calibration.baseline_m - true_b) < 0.001  # within 1 mm
    assert abs(res.calibration.K1[0, 0] - src.rig.K1[0, 0]) / src.rig.K1[0, 0] < 0.01
    assert res.passed, res.checks


def test_rectification_aligns_rows(solved):
    _, res = solved
    row = next(c for c in res.checks if c["name"].startswith("Row"))
    assert row["value"] < 0.5


def test_save_load_roundtrip(solved, tmp_path):
    _, res = solved
    p = res.calibration.save(tmp_path / "c.yaml")
    c2 = StereoCalibration.load(p)
    assert c2.image_size == res.calibration.image_size
    assert np.allclose(c2.T, res.calibration.T)
    assert np.allclose(c2.K2, res.calibration.K2)
    assert c2.checks == res.calibration.checks
    r = c2.rectifier(640)
    assert r.size == (640, 360)
    assert abs(r.baseline - res.calibration.baseline_m) < 0.002


def test_too_few_views_is_reported():
    s = SyntheticBoardSource(realtime=False)
    sess = CalibrationSession(s.board, s.rig.size)
    res = sess.solve()
    assert res.calibration is None and "at least 8" in res.error


# ------------------------------------------------------------------ guided
def _guided_captures(seed=1, noisy=()):
    from batseye.calib.board import Detection
    from batseye.calib.guide import POSES
    from batseye.capture.synthetic_board import guided_pose
    s = SyntheticBoardSource(realtime=False)
    rng = np.random.default_rng(seed)
    caps = []
    for k, p in enumerate(POSES * 2):
        R, t = guided_pose(p, s.rig, s.board, rng)
        dl = s.board.detect(s.rig.render(s.img, s.m_per_px, R, t, 0))
        dr = s.board.detect(s.rig.render(s.img, s.m_per_px, R, t, 1))
        if k in noisy:  # a smeared capture: corners off by a few pixels
            dl = Detection(dl.corners + rng.normal(0, 4.0, dl.corners.shape).astype(np.float32), dl.ids)
        caps.append(Capture(dl, dr, p.key))
    return s, caps


def test_every_guided_pose_is_recognised():
    from batseye.calib.guide import POSES, board_view, match
    from batseye.capture.synthetic_board import guided_pose
    s = SyntheticBoardSource(realtime=False)
    rng = np.random.default_rng(4)
    for p in POSES:
        R, t = guided_pose(p, s.rig, s.board, rng)
        det = s.board.detect(s.rig.render(s.img, s.m_per_px, R, t, 0))
        ok, hint = match(p, board_view(det, s.board, s.rig.size))
        assert ok, (p.key, hint)
    # a flat centred board must NOT satisfy a tilt target, and the hint says what to do
    R, t = guided_pose(POSES[0], s.rig, s.board, rng)
    det = s.board.detect(s.rig.render(s.img, s.m_per_px, R, t, 0))
    ok, hint = match(next(p for p in POSES if p.key == "tilt_left"), board_view(det, s.board, s.rig.size))
    assert not ok and "left edge" in hint


def test_ten_guided_poses_give_an_excellent_calibration():
    from batseye.calib.session import solve_best
    s, caps = _guided_captures(seed=2)
    r = solve_best(s.board, caps[:10], s.rig.size)
    assert r.grade == "Excellent"
    assert abs(r.calibration.baseline_m - np.linalg.norm(s.rig.T)) < 0.001


def test_bad_views_are_pruned():
    from batseye.calib.session import solve_best, solve_stereo
    s, caps = _guided_captures(seed=3, noisy=(3, 12))
    raw = solve_stereo(s.board, caps, s.rig.size)
    best = solve_best(s.board, caps, s.rig.size)
    assert best.rank >= raw.rank and best.score <= raw.score + 1e-6  # solves differ by rounding when threaded
    assert not {3, 12} & set(best.kept)  # the smeared captures are not used


def test_square_size_scales_spacing_and_is_sanity_checked(tmp_path):
    from batseye.calib.session import solve_stereo
    from batseye.calib.model import StereoCalibration
    s, caps = _guided_captures(seed=2)
    r = solve_stereo(s.board, caps[:10], s.rig.size)
    assert r.calibration.square_mm == s.board.cfg.square_mm
    # wrong square size (e.g. 96 typed instead of 26.9): spacing becomes implausible and the grade Poor
    big = r.calibration.rescaled(r.calibration.square_mm * 3.5)
    assert abs(big.baseline_m / r.calibration.baseline_m - 3.5) < 1e-9
    # correcting the square size later rescales the saved calibration, no recapture
    p = big.save(tmp_path / "c.yaml")
    back = StereoCalibration.load(p).rescaled(s.board.cfg.square_mm)
    assert abs(back.baseline_m - r.calibration.baseline_m) < 1e-9


def test_implausible_spacing_grades_poor():
    from batseye.calib.board import Board
    from batseye.calib.session import solve_stereo
    from batseye.config import CalibrationBoardConfig
    s, caps = _guided_captures(seed=2)
    wrong = Board(CalibrationBoardConfig(square_mm=s.board.cfg.square_mm * 9))
    r = solve_stereo(wrong, caps[:10], s.rig.size)
    assert r.grade == "Poor" and any("looks wrong" in c["name"] for c in r.checks)


def test_calibration_made_with_swapped_streams_is_corrected(tmp_path):
    """Calibrating with L/R swapped gives T_x > 0: negative depth, solid red map."""
    import cv2
    import numpy as np
    from batseye.calib.model import Rectifier, StereoCalibration
    from batseye.config import ConfigStore
    from batseye.pipeline import Pipeline

    good = StereoCalibration.ideal((1280, 720), 900.0, 0.1)
    R = cv2.Rodrigues(np.array([0.01, -0.02, 0.005]))[0]
    good.R, good.T, good.source = R, np.array([[-0.1], [0.002], [0.001]]), "charuco"
    bad = good.flipped()
    assert bad.swapped and not good.swapped
    assert Rectifier(bad, 640).baseline < 0  # what produced "sees from -3.44 m"
    back = bad.flipped()
    assert np.allclose(back.R, good.R) and np.allclose(back.T, good.T)

    class FakeLive:
        kind, swap = "live", True

    p = Pipeline(ConfigStore(persist=False))
    p.source = FakeLive()
    path = tmp_path / "stereo_1280x720.yaml"
    bad.save(path)
    p.set_calibration(StereoCalibration.load(path), str(path))
    assert not p.calibration.swapped and p.source.swap is False
    assert Rectifier(p.calibration, 640).baseline > 0
    assert not StereoCalibration.load(path).swapped  # re-saved corrected
