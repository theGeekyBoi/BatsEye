import io
import json
import time
import zipfile

import pytest

import batseye.experiments as ex
from batseye.capture.synthetic import SyntheticSource
from batseye.config import ConfigStore
from batseye.engine import ClientState, Engine
from batseye.pipeline import Pipeline


@pytest.fixture
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "TRIALS_CSV", tmp_path / "trials.csv")
    monkeypatch.setattr(ex, "TRIAL_DIR", tmp_path / "trials")
    monkeypatch.setattr(ex, "SPEED_CSV", tmp_path / "speed.csv")
    monkeypatch.setattr(ex, "FIG_DIR", tmp_path / "figures")
    return tmp_path


def _wait(cond, t=40):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def test_speed_test_figures_and_report_pack(data_dirs):
    p = Pipeline(ConfigStore(persist=False))
    p.eval_rows = []
    p.set_source(SyntheticSource(realtime=False))
    p.start()
    assert _wait(lambda: p.latest is not None and p.latest.algos)
    # two trials at different distances / conditions
    p.start_eval(1.5, (0.05, 0.6, 0.2, 0.9), frames=6, lighting="normal", surface="textured")
    assert _wait(lambda: p.eval_job is None)
    p.start_eval(2.6, (0.66, 0.6, 0.8, 0.9), frames=6, lighting="dim", surface="textured")
    assert _wait(lambda: p.eval_job is None)
    # speed test
    p.start_bench(frames_per=3)
    assert _wait(lambda: p.bench_job is None, 90)
    speed = ex.load_speed()
    assert len(speed) == 8 and {r["algo"] for r in speed} == {"bm", "sgbm"}
    assert all(float(r["ms_mean"]) > 0 for r in speed)
    # figures
    p.request_figures()
    assert _wait(lambda: ex.list_figures() and not p.figures_busy and not p._figure_requested)
    figs = {f.name for f in (data_dirs / "figures" / ex.list_figures()[0]).iterdir()}
    assert {"fig_depth_comparison.png", "fig_filter_stages.png", "03_rectified_pair.png"} <= figs
    p.stop()

    rows = ex.load_trials()
    assert len(ex.summarize_trials(rows)) == 2
    items = {c["id"]: c for c in ex.checklist(rows, speed, ex.list_figures(), {"loaded": True, "rms_stereo": 0.3,
                                                                                 "baseline_m": 0.1})}
    assert items["speed"]["done"] and items["figures"]["done"] and not items["accuracy"]["done"]

    data = ex.build_report_zip(p.calibration.summary(), None)
    names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert {"results.md", "data/trials.csv", "data/speed.csv", "charts/chart_accuracy.png",
            "charts/chart_speed.png", "charts/chart_reliability.png", "figures/fig_depth_comparison.png"} <= names
    md = zipfile.ZipFile(io.BytesIO(data)).read("results.md").decode()
    assert "| BM |" in md and "dim light" in md


def test_hover_reports_strip_and_estimates():
    store = ConfigStore(persist=False)
    e = Engine(store)
    e.start("synthetic")
    assert _wait(lambda: e.pipeline.latest is not None and e.pipeline.latest.algos)
    res = e.pipeline.latest
    g = res.geometry
    assert g["crop_x"] > 0
    # inside the strip only the left camera sees
    assert e.readings(res, 0.5 * g["crop_x"] / g["proc_size"][0], 0.5) == {"outside": True}
    # the textureless panel (x ~0.75, y ~0.3) still gets a depth, flagged as estimated or measured
    r = e.readings(res, 0.75, 0.32)["sgbm"]
    assert r["z"] > 0
    state = e.state()
    json.dumps(state)
    assert {"trials", "speed", "figures", "checklist", "bench"} <= set(state)
    msg = e.build_frame(res, ClientState())
    assert msg
    e.stop()
