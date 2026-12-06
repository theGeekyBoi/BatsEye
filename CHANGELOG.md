# Changelog

## 1.4.0
- Recordings keep real frame timestamps, so replays run at the
  speed things happened.

## 1.3.1
- Fixed: a calibration made with the left/right streams swapped (camera
  spacing T_x > 0) produced negative depth and a solid red map. Such a
  calibration is now corrected automatically on save and on load, and the
  live streams are swapped to match.
- Trial ids no longer collide when two trials finish in the same second.

## 1.3.0
- New layout: live feed beside the depth map(s), both camera feeds below, and
  a sidebar with Measure, Experiments and Settings tabs.
- Hover the live feed (or any depth map) for the distance of that point; one
  crosshair follows the cursor across all views.
- Depth picture is dense again (WLS-filled) and temporally smoothed; readouts
  say when a value is an estimate on a surface too plain to match.
- Experiments tab: trials with lighting and surface conditions, a speed test,
  figure capture, a progress checklist and a one-click report pack (charts,
  tables, CSVs, figures).
- Smoother: the alignment check runs off the processing thread; the startup
  camera self-test is now optional (--self-test).
- run.bat closes any BatsEye still running, and a newer version replaces an
  older one automatically.

## 1.2.0
- Depth map fills its panel: the left strip only one camera sees is cropped.
- Cleaner, steadier depth: texture mask, hole filling limited to near real
  matches, and the temporal filter now applied to the displayed map. Plain
  walls are no longer painted with a neighbour's depth (10.1% → 2.4% wrong
  on the synthetic blank-wall test).
- Disparity search capped at a quarter of the width (faster, smaller strip).
- One copy at a time: a second launch opens the running dashboard.
- Calibration records the board square size; correcting it later rescales
  the saved calibration. Implausible camera spacing is graded Poor.

## 1.1.x
- Guided 10-pose calibration with graded results and automatic pruning.
- Fixed the dashboard going black when hovering the depth map.
- Windows camera handling: Media Foundation fallback, cameras found by name.

## 1.0.0
- First release: live BM/SGBM depth, compare mode, calibration wizard,
  record/replay, evaluation tools, synthetic scene with ground truth.
