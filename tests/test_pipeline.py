"""End to end on the synthetic scene, which has exact ground truth."""
import json
import time

import pytest

from batseye.capture.synthetic import SyntheticSource
from batseye.config import ConfigStore
from batseye.engine import ClientState, Engine
from batseye.pipeline import Pipeline


@pytest.mark.parametrize("mode", ["bm", "sgbm"])
def test_synthetic_accuracy(mode):
    store = ConfigStore(persist=False)
    store.update({"processing": {"mode": mode}, "filters": {"lr_check": True, "wls": False}})
    p = Pipeline(store)
    p.set_source(SyntheticSource(realtime=False))
    p.start()
    deadline = time.time() + 20
    while time.time() < deadline and (p.latest is None or p.latest.index < 15):
        time.sleep(0.05)
    p.stop()
    res = p.latest
    assert res is not None and res.mode == "depth", p.error
    gt = res.gt[mode]
    assert gt["median_rel_err"] < 0.02
    assert gt["valid_frac"] > 0.85


def test_engine_frame_message_and_actions():
    store = ConfigStore(persist=False)
    store.update({"processing": {"mode": "compare"}})
    e = Engine(store)
    e.start("synthetic")
    deadline = time.time() + 20
    while time.time() < deadline and (e.pipeline.latest is None or e.pipeline.latest.index < 5):
        time.sleep(0.05)
    c = ClientState()
    c.hover = (0.25, 0.5)
    c.pins = [{"id": 1, "x": 0.7, "y": 0.6}]
    msg = e.build_frame(e.pipeline.latest, c)
    hl = int.from_bytes(msg[:4], "little")
    h = json.loads(msg[4 : 4 + hl])
    assert {i["name"] for i in h["images"]} == {"stereo", "depth_bm", "depth_sgbm"}
    assert len(msg) == 4 + hl + sum(i["length"] for i in h["images"])
    assert abs(h["hover"]["sgbm"]["z"] - 1.5) < 0.05  # box A is at 1.5 m
    assert abs(h["pins"][0]["sgbm"]["z"] - 2.6) < 0.08  # box B is at 2.6 m
    replies, changed = e.handle({"type": "preset", "name": "fast"}, c)
    assert changed and e.store.cfg.processing.width == 480
    replies, _ = e.handle({"type": "nonsense"}, c)
    assert replies[0]["level"] == "warning"
    state = e.state()
    json.dumps(state)
    assert state["calibration"]["loaded"]
    e.stop()


def test_eval_capture_records_both_algorithms(tmp_path, monkeypatch):
    import batseye.experiments as ex
    monkeypatch.setattr(ex, "TRIALS_CSV", tmp_path / "trials.csv")
    monkeypatch.setattr(ex, "TRIAL_DIR", tmp_path / "trials")
    store = ConfigStore(persist=False)
    p = Pipeline(store)
    p.eval_rows = []
    p.set_source(SyntheticSource(realtime=False))
    p.start()
    deadline = time.time() + 20
    while time.time() < deadline and not p.geometry():
        time.sleep(0.05)
    # box B (2.6 m) spans roughly x 0.62-0.86, y 0.5-0.95 of the full frame
    p.start_eval(2.6, (0.66, 0.6, 0.8, 0.9), frames=10, lighting="normal", surface="textured")
    deadline = time.time() + 30
    while time.time() < deadline and p.eval_job is not None:
        time.sleep(0.05)
    p.stop()
    rows = {r["algo"]: r for r in p.eval_rows}
    assert set(rows) == {"bm", "sgbm"}
    for r in rows.values():
        assert abs(float(r["error_pct"])) < 2.0
    assert (tmp_path / "trials.csv").exists()
    trial = next((tmp_path / "trials").iterdir())
    assert {"left_roi.png", "depth_bm.png", "depth_sgbm.png", "samples.csv", "trial.json"} <= {
        f.name for f in trial.iterdir()}
