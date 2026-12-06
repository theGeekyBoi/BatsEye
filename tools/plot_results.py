"""Write the report charts and tables from the data collected in the dashboard.

    python tools/plot_results.py            # -> docs/results/

Same output as the dashboard's "Download report pack" (charts + results.md),
written to a folder instead of a zip.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye import experiments as ex  # noqa: E402


def main() -> int:
    out = ROOT / "docs" / "results"
    out.mkdir(parents=True, exist_ok=True)
    rows, speed = ex.load_trials(), ex.load_speed()
    if not rows and not speed:
        print("No trials or speed results yet: collect them in the dashboard's Experiments tab.")
        return 1
    charts = ex.make_charts(rows, speed, out)
    (out / "results.md").write_text(ex.results_markdown(rows, speed, {"loaded": False}), encoding="utf-8")
    print(f"Wrote {len(charts)} charts and results.md to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
