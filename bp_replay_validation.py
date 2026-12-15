"""比较规则配置与结构化 BP 记录，不修改原始数据。"""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "outputs" / "kpl-bp-system" / "data" / "normalized_fixed16_rebuilt"
CONFIG = ROOT / "outputs" / "kpl-bp-system" / "config" / "kpl_2026_rules_from_user.json"
OUT = ROOT / "outputs" / "kpl-bp-system" / "data" / "derived_fixed16_current" / "bp_replay_validation.json"


def read_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    action_data = config["action_sequence"]
    process_steps = action_data.get("process_steps", [])
    expected = [
        action
        for process_step in process_steps
        for action in process_step.get("actions", [])
        if action.get("action") in {"ban", "pick"}
    ]
    expected_pattern = [(x["action"], "blue" if x["team"] == "blue" else "red") for x in expected]
    games = defaultdict(list)
    for path in DATA.glob("official_*_bp.csv"):
        for row in read_csv(path):
            games[row["battle_id"]].append(row)

    reports = []
    for battle_id, rows in games.items():
        rows.sort(key=lambda r: (int(r.get("position", 0) or 0), int(r.get("camp", 0) or 0)))
        actual = [(r["action_type"], "blue" if r["camp"] == "1" else "red") for r in rows]
        mismatch_at = next((i for i, (a, e) in enumerate(zip(actual, expected_pattern)) if a != e), None)
        reports.append({
            "battle_id": battle_id,
            "actual_steps": len(actual),
            "expected_steps": len(expected_pattern),
            "actual_bans": sum(a == "ban" for a, _ in actual),
            "actual_picks": sum(a == "pick" for a, _ in actual),
            "actual_pattern": actual,
            "matches_config_length": len(actual) == len(expected_pattern),
            "first_mismatch_index": mismatch_at,
        })

    pattern_counts = Counter((x["actual_steps"], x["actual_bans"], x["actual_picks"]) for x in reports)
    payload = {
        "config": str(CONFIG),
        "expected_process_steps": len(process_steps),
        "expected_atomic_steps": len(expected_pattern),
        "expected_steps": len(expected_pattern),
        "expected_bans": sum(a == "ban" for a, _ in expected_pattern),
        "expected_picks": sum(a == "pick" for a, _ in expected_pattern),
        "battle_count": len(reports),
        "pattern_counts": [
            {"steps": k[0], "bans": k[1], "picks": k[2], "count": v}
            for k, v in sorted(pattern_counts.items())
        ],
        "matching_length_count": sum(x["matches_config_length"] for x in reports),
        "reports": reports,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(OUT), "battle_count": len(reports), "pattern_counts": payload["pattern_counts"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
