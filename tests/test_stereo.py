"""Matchers, filters and depth math on controlled inputs."""
import cv2
import numpy as np
import pytest

from batseye.config import AppConfig, num_disparities_for
from batseye.stereo.depth import ColorMapper, depth_to_t, disparity_to_depth, read_point
from batseye.stereo.filters import TemporalFilter, lr_consistency, raw_to_float
from batseye.stereo.matchers import build_matcher


def textured(h=240, w=400, seed=0):
    rng = np.random.default_rng(seed)
    n = rng.standard_normal((h, w + 64)).astype(np.float32)
    n = cv2.GaussianBlur(n, (5, 5), 1.2)
    return np.clip(128 + 45 * n / n.std(), 0, 255).astype(np.uint8)


@pytest.mark.parametrize("algo", ["bm", "sgbm"])
@pytest.mark.parametrize("shift", [8, 23, 41])
def test_matcher_recovers_known_shift(algo, shift):
    """A pure horizontal shift is a fronto-parallel plane: disparity == shift."""
    base = textured()
    w = 400
    left = base[:, :w].copy()
    right = base[:, shift : shift + w].copy()  # a point at left x sits at x - shift on the right
    m = build_matcher(algo, AppConfig(), 64)
    raw, _ = m.compute(left, right)
    d = raw_to_float(raw)[:, 80:-20]
    valid = ~np.isnan(d)
    assert valid.mean() > 0.8
    assert abs(np.median(d[valid]) - shift) < 0.25


def test_depth_formula_and_readout():
    f, B = 500.0, 0.1
    d = np.full((50, 60), 25.0, np.float32)  # f*B/d = 2 m
    z = disparity_to_depth(d, f, B)
    assert np.allclose(z, 2.0)
    r = read_point(z, 30, 25, 9, f, B, 30, 25, 0.25)
    assert r.z == pytest.approx(2.0)
    assert r.sigma == pytest.approx(2.0 ** 2 * 0.25 / (f * B))
    assert r.valid_frac == 1.0
    z[20:30, 25:35] = np.nan
    r = read_point(z, 30, 25, 9, f, B, 30, 25, 0.25)
    assert r.valid_frac == 0.0 and np.isnan(r.z)


def test_colormap_is_fixed_and_monotonic():
    f, B = 457.0, 0.1
    cm = ColorMapper()
    zs = np.array([0.3, 0.5, 1.0, 2.0, 5.0])
    d = (f * B / zs).astype(np.float32).reshape(1, -1)
    out = cm(d, f, B, 0.3, 5.0, "turbo")
    assert out.shape == (1, 5, 3)
    t = depth_to_t(zs, 0.3, 5.0)
    assert np.all(np.diff(t) < 0) and t[0] == pytest.approx(1) and t[-1] == pytest.approx(0)
    nan = cm(np.full((2, 2), np.nan, np.float32), f, B, 0.3, 5.0)
    assert (nan == nan[0, 0]).all()


def test_lr_check_rejects_inconsistent_and_keeps_unverifiable():
    h, w, nd = 10, 100, 32
    dl = np.full((h, w), 10.0, np.float32)
    raw_r = np.full((h, w), -10 * 16, np.int16)  # consistent everywhere
    raw_r[:, 30:40] = -3 * 16  # disagrees
    raw_r[:, w - nd:] = -nd * 16  # right matcher's empty band
    out = lr_consistency(dl, raw_r, 1.0, nd)
    assert not np.isnan(out[:, 25]).any()  # maps to column 15: consistent
    assert np.isnan(out[:, 40:50]).all()  # x - 10 lands in the disagreeing columns
    assert not np.isnan(out[:, w - 5]).any()  # maps into the unverifiable band: kept


def test_temporal_filter_smooths_and_resets():
    tf = TemporalFilter()
    a = np.full((4, 4), 20.0, np.float32)
    tf(a, 0.5, 1.0, 3)
    out = tf(a + 0.4, 0.5, 1.0, 3)
    assert np.allclose(out, 20.2)  # blended
    out = tf(a + 5, 0.5, 1.0, 3)
    assert np.allclose(out, 25.0)  # jumped: reset, no smear
    gone = np.full((4, 4), np.nan, np.float32)
    for _ in range(3):
        out = tf(gone, 0.5, 1.0, 3)
    assert np.allclose(out, 25.0)  # held
    out = tf(gone, 0.5, 1.0, 3)
    assert np.isnan(out).all()  # expired


def test_num_disparities():
    assert num_disparities_for(457, 0.1, 0.4, 640, 15) == 128
    assert num_disparities_for(457, 0.1, 1.0, 640, 15) == 48
    assert num_disparities_for(457, 0.1, 0.05, 640, 15) == 320


def test_blank_wall_is_not_painted_with_neighbouring_depth():
    """WLS used to flood textureless walls with a neighbour's depth."""
    import cv2
    from batseye.capture.synthetic import SyntheticSource
    from batseye.config import AppConfig
    from batseye.stereo.filters import WLS, refine
    from batseye.stereo.matchers import build_matcher
    src = SyntheticSource(realtime=False)
    pair = src.read(5.0)
    L = cv2.resize(cv2.cvtColor(pair.left, cv2.COLOR_BGR2GRAY), (640, 360))
    R = cv2.resize(cv2.cvtColor(pair.right, cv2.COLOR_BGR2GRAY), (640, 360))
    gt = cv2.resize(pair.gt_depth, (640, 360), interpolation=cv2.INTER_NEAREST)
    far = gt > 4.5
    rng = np.random.default_rng(0)
    for im in (L, R):
        im[far] = np.clip(128 + rng.normal(0, 1.5, far.sum()), 0, 255).astype(np.uint8)
    cfg, nd = AppConfig(), 128
    m = build_matcher("sgbm", cfg, nd)
    rl, rr = m.compute(L, R, True)

    def wrong_on_wall(fc):
        d, measured = refine(rl, rr, L, fc, nd, WLS(m.left, fc.wls_lambda, fc.wls_sigma))
        d = np.where(measured, d, np.nan)
        z = (457.0 * 0.1 / d)[:, nd:]
        g, f = gt[:, nd:], far[:, nd:]
        return ((~np.isnan(z)) & (np.abs(z - g) / g > 0.10))[f].mean()

    old = wrong_on_wall(cfg.filters.model_copy(update={"fill_radius_frac": 0.1, "texture_min": 0}))
    new = wrong_on_wall(cfg.filters)
    assert new < 0.05 and new < old / 2
