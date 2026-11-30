"""run_m0_m8_milestone_suite.py -- Execute unified sealed M0-M8 Milestone Test Suite and write M0_M8_MASTER_REPORT_CARD.json."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from helm_ui.milestone_runner import run_all_milestones


def main() -> int:
    report = run_all_milestones()
    out_dir = ROOT / "docs" / "working" / "milestones_20261130"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "M0_M8_MASTER_REPORT_CARD.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"[M0-M8 SUITE] passed={report['passed_milestones']}/{report['total_milestones']} elapsed_ms={report['elapsed_ms']} sha={report['bundle_sha256'][:12]}")
    for mid, rec in report["results"].items():
        print(f"  {mid}: {rec['color']} {rec['claim_status']} | passed={rec['passed']} | {rec['claim_ceiling']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
