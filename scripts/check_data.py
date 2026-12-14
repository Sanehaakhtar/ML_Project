"""Warn about local science data that git does not carry, so solving does not fail by surprise.

Exit 1 when a candidate list (policies.jsonl) is missing. Missing crop simulations only warn: the
other seasons still work.
"""

from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


def first_outcome_hash(policies: Path) -> str | None:
    with policies.open(encoding="utf-8") as fh:
        for line in fh:
            for outcome in json.loads(line).get("outcomes", []):
                if outcome.get("crop_outcome_hash"):
                    return outcome["crop_outcome_hash"]
    return None


def main() -> int:
    no_list, no_sims = [], []
    for latest in sorted((DATA / "libraries").glob("*/*/latest.json")):
        name = latest.parent.relative_to(DATA / "libraries").as_posix()
        library = json.loads(latest.read_text())["candidate_library_hash"]
        policies = latest.parent / library / "policies.jsonl"
        if not policies.exists():
            no_list.append(name)
            continue
        outcome = first_outcome_hash(policies)
        if outcome and not (DATA / "experiments" / outcome / "outcome.json").exists():
            no_sims.append(name)
    for label, names in (("candidate libraries", no_list), ("crop simulations", no_sims)):
        if names:
            print(f"[WARNING] Missing {label}; plans cannot be solved for: {', '.join(names)}")
    if no_list or no_sims:
        print("          Build them with scripts/science_build_libraries.py <pilot> <season>.")
    return 1 if no_list else 0


if __name__ == "__main__":
    raise SystemExit(main())
