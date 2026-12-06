# BatsEye

**Real-time depth from two ordinary webcams.** BatsEye calibrates a pair of USB
webcams, rectifies their images, matches them with Block Matching (BM) or
Semi-Global Block Matching (SGBM), and streams a live, color-coded depth map
to a web dashboard. Hover over any point to read its distance in meters, with
an uncertainty estimate.

![BatsEye demo: hovering over the live depth map](docs/images/demo.gif)

*Aaditya Sharma and Bryce Pollak.* Python, OpenCV, FastAPI, React.

## What it does

- **Live depth dashboard.** Rectified stereo view, depth map with a meter
  scale, hover readout (depth, straight-line distance, ±1σ, valid share),
  up to 5 pinned points, and 3D distance between two points.
- **BM vs SGBM, side by side.** Compare mode runs both matchers on the same
  frames in parallel, with a shared cursor and per-stage timings.
- **Guided calibration.** A wizard with a printable ChArUco board, automatic
  capture when the board is still and in a new pose, coverage heatmaps, and
  pass/fail checks (reprojection error, row alignment after rectification,
  baseline vs a ruler).
- **Honest depth.** Surfaces too plain to match stay gray instead of being
  painted with a neighbour's depth. Readouts dim when a region is unreliable,
  and every reading shows its uncertainty, ΔZ = Z²·σd / (f·B). The left strip
  that only the left camera sees is cropped off, so the map fills its panel.
- **Robustness.** Timestamp pairing of unsynchronized webcams, left-right
  consistency check, edge-aware WLS smoothing, a temporal filter that removes
  flicker without smearing motion, a live alignment monitor that flags a
  bumped mount, and automatic detection of swapped left/right cameras.
- **Record, replay, evaluate.** Record raw stereo sessions and replay them
  through the same pipeline. Capture accuracy measurements against known
  distances from the dashboard, then generate report figures.
- **Synthetic scene with ground truth.** A rendered room with exact depth
  runs the whole app without cameras and shows live error against truth.

![Dashboard](docs/images/dashboard.png)

![Compare mode](docs/images/compare.png)

## Quick start (Windows)

1. Install **Python 3.10 or newer** from python.org (tick *Add python.exe to PATH*).
2. Double-click **`setup.bat`**. It creates `.venv` and installs the packages.
3. Double-click **`run_demo.bat`** to try the dashboard on the synthetic scene.
4. Plug in both webcams and double-click **`find_cameras.bat`**. It lists which
   indices open and saves a preview of each to `data/camera_probe/`, so you
   can tell which one is left.
5. Double-click **`run.bat`**. If a camera has no picture (laptops often have
   a built-in camera and an infrared face-login sensor), BatsEye switches to
   two cameras that work. Click **Choose cameras** to see every camera and
   pick left and right yourself, then click **Calibrate**.

The dashboard opens at <http://127.0.0.1:8765>. The prebuilt UI is in
`web/dist`, so Node.js isn't needed to run it.

Command line equivalent:

```bash
python -m batseye                        # live webcams
python -m batseye --source synthetic     # rendered scene with ground truth
python -m batseye --source replay        # newest recording (or --replay PATH)
python -m batseye --source synthetic-board   # virtual board to rehearse calibration
```

## Hardware setup

- Mount both webcams on **one rigid bar**, lenses parallel and level. Any
  movement after calibration means calibrating again; the dashboard's
  alignment chip turns red if rows drift apart.
- **Spacing (baseline) sets the working range.** About 10 cm suits 0.5–4 m.
  Wider spacing cuts error at distance but raises the nearest distance you can
  measure: at 640 px wide, 10 cm sees from about 0.35 m, 22 cm only from about
  0.7 m. BatsEye caps the search at a quarter of the image width to keep the
  frame rate up; the Geometry card shows the resulting nearest distance.
- Plug the cameras into **different USB ports**, ideally on different
  controllers. BatsEye requests MJPG to stay within USB 2.0 bandwidth.
- **Turn off autofocus and lock exposure** (*Settings → Cameras → Lock
  exposure*), so focus and brightness can't drift between the two cameras.

## Calibration

Calibration is guided and takes about two minutes:

1. Print `data/charuco_board.pdf` and glue it to something flat and rigid.
   In the wizard, type what the printed 100 mm scale bar measures; BatsEye
   works out the real square size (printers often shrink pages).
2. Click **Calibrate** and follow the 10 on-screen targets: centre near and
   far, the four corners, and four tilts. Line the board up with the dashed
   box and pause; it captures by itself and moves to the next target.
3. The result is graded **Excellent / Good / Usable / Poor**. Weak views are
   dropped automatically if that improves the grade. Save it, and it is
   loaded automatically from `data/calibrations/stereo_<width>x<height>.yaml`.

The solver calibrates each camera, rejects outlier views, then jointly refines
both cameras and their relative pose. On a virtual rig with known lens
distortion, the 10 guided poses alone recover a 100 mm baseline to within
0.2 mm (see `tests/test_calibration.py`).

## Using the dashboard

| Key | Action |
| --- | --- |
| `1` `2` `3` | BM, SGBM, Compare |
| `C` | Toggle Compare |
| `O` | Overlay depth on the left image |
| `G` | Rectification guide lines |
| `Space` | Pause / resume |
| `R` | Record raw stereo frames |
| `S` | Snapshot (images plus 16-bit depth in mm) |
| `E` | Experiments tab |
| `K` | Calibration wizard |
| Hover | Distance at any point of the live feed or a depth map |
| Click / Shift-click | Pin a point / measure between two points |

## Evaluation (Experiments tab)

Everything the report needs is collected from the dashboard's **Experiments**
tab and exported with **Download report pack**:

1. **Accuracy and reliability trials.** Put a target at a tape-measured
   distance, drag a box around it on the live feed, pick the lighting
   (bright / normal / dim) and surface (textured / plain / glossy), and
   capture. BM and SGBM are measured on the same frames: mean, error,
   frame-to-frame standard deviation, share of frames within 5%, and share of
   the target that was actually matched. Each trial also saves its images.
2. **Speed test.** Times both algorithms with each filter added in turn
   (raw, + left-right check, + WLS, + temporal) on the live frames.
3. **Figure set.** Raw and rectified pair, both depth maps, every filtering
   stage, and ready-made comparison figures.

A checklist at the top of the tab shows what is still missing. The report pack
holds the charts (300 dpi, IEEE column width), `results.md` with every table,
the CSVs, trial images, figures and the calibration summary.

For algorithm quality on ground truth, `python tools/eval_dataset.py <folder>`
scores Middlebury 2014 scenes (bad-2.0, average error, density).

## How it works

```mermaid
flowchart LR
  subgraph Sources
    L[Live webcams<br/>2 capture threads]
    P[Replay]
    S[Synthetic scene]
  end
  L & P & S --> Pair[Pair frames<br/>by timestamp]
  Pair --> Rect[Rectify<br/>one remap per image]
  Rect --> Match[Match<br/>BM or SGBM]
  Match --> Filt[Clean up<br/>LR check · texture mask<br/>bounded WLS · temporal]
  Filt --> Depth[Depth<br/>Z = f·B / d]
  Depth --> Slot[Latest result]
  Slot --> Srv[FastAPI<br/>WebSocket]
  Srv <--> UI[React dashboard]
  Slot --> Tools[Benchmark and<br/>evaluation tools]
```

- **One processing thread, newest frame only.** Stages hand off only the
  latest frame, so a slow frame is dropped rather than delaying the ones after
  it. In Compare mode BM and SGBM run in parallel; OpenCV releases the GIL.
- **Rectification** uses fixed-point maps built for the processing width, so
  one `remap` per image undistorts, rectifies and resizes.
- **Disparity range** comes from the nearest distance you care about:
  d_max = f·B / Z_min, rounded up to a multiple of 16 and capped at a quarter
  of the width. The left d_max columns can't be matched (the right camera
  doesn't see them), so they are cropped from the depth map.
- **Colors** use a fixed, log-spaced depth range, so a color always means the
  same distance.
- **Protocol:** binary WebSocket messages carry a JSON header (timings,
  readouts, health) plus JPEG views. Hover queries are answered on the server
  from full-resolution depth.

### Cleaning up the disparity

Raw SGBM output is speckled, and the usual fix, a WLS filter, fills every hole
by spreading nearby depth into it. On a plain wall that paints the wall with
whatever object is next to it. BatsEye's clean-up (`stereo/filters.py:refine`):

1. **Left-right check.** Keep a match only if matching right-to-left agrees
   within 1 px.
2. **Texture mask.** Drop pixels whose 5×5 neighbourhood is too flat to match
   (standard deviation under 3 grey levels).
3. **Bounded WLS.** Smooth edge-aware, but fill holes only within about 10 px
   of a real match, and keep the raw value where WLS bled across an edge.
4. **Temporal filter.** A per-pixel moving average that resets on real
   change, applied to the map you see, so static scenes stop flickering
   without smearing motion.

The same map drives the picture and the readouts. On a synthetic scene with
its back wall replaced by flat grey plus sensor noise (`tests/test_stereo.py`),
the share of the wall painted with a wrong depth drops from **10.1% to 2.4%**
for SGBM (1.9% to 0.6% for BM), with no loss of coverage elsewhere.

### Results on the synthetic scene

The synthetic room has exact ground truth (planes at 1.5, 2.6 and 5 m, a box
moving between 0.8 and 2 m, and a deliberately textureless panel). Balanced
preset, 640×360:

| | Median depth error | Valid pixels | Note |
| --- | --- | --- | --- |
| BM | 0.3% | 86% | 1.7% of shown pixels off by more than 5% |
| SGBM | 0.9% | 94% | 1.0% off by more than 5%; ~0.1–0.2 px sub-pixel bias on flat surfaces |

Valid pixels exclude the textureless panel, which both algorithms now leave
unmeasured rather than guess.

Speed depends on the machine: run `tools/benchmark.py` on yours.

## Project structure

```text
batseye/           Python engine
  capture/         camera threads, pairing, replay, recorder, synthetic sources
  calib/           ChArUco board, calibration session and checks, rectification
  stereo/          BM/SGBM matchers, filters, depth and colormaps
  pipeline.py      the processing loop, profiling, evaluation captures
  engine.py        sources, actions, frame messages
  server/          FastAPI app and WebSocket protocol
web/               React + TypeScript + Tailwind dashboard (built into web/dist)
tools/             list_cameras, make_board, benchmark, eval_dataset, plot_results
tests/             pytest suite (stereo math, calibration, pipeline, server)
configs/           user.yaml (created on first settings change)
data/              calibrations, recordings, snapshots, eval results
```

## Development

```bash
pip install -r requirements-dev.txt
pytest                         # 36 tests, about 20 s
cd web && npm install && npm run dev   # UI dev server on :5173, proxies the engine on :8765
npm run build                  # rebuild web/dist
```

## Limitations

- **Passive stereo needs texture.** Plain walls and glossy or repeating
  surfaces leave holes or wrong matches in both algorithms. BatsEye shows them
  as invalid instead of guessing.
- **Webcams aren't hardware-synchronized.** Pairing keeps the gap under about
  16 ms, but fast motion can still mismatch. Use static scenes for accuracy
  tests.
- **Close range needs close cameras.** Objects nearer than f·B / d_max
  aren't measured; mount the cameras closer together for desk-range work.
- **Error grows with the square of distance.** At 4 m with a 10 cm baseline,
  expect a few percent.

## References

1. Gonzalez, R. C., and Woods, R. E. *Digital Image Processing*. 4th ed., Pearson, 2018.
2. Scharstein, D., and Szeliski, R. "A Taxonomy and Evaluation of Dense Two-Frame Stereo Correspondence Algorithms." *IJCV* 47, 2002.
3. Hirschmüller, H. "Stereo Processing by Semiglobal Matching and Mutual Information." *IEEE TPAMI* 30(2), 2008.
4. OpenCV documentation: Camera Calibration and 3D Reconstruction; ximgproc disparity filtering.

## License

MIT
