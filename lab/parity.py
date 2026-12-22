"""Audit the recorded TeddyCloud inventories without querying production."""

import argparse
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = {"UI routes": 49, "Options": 137, "Admin paths": 52, "Device paths": 14}


STATES = {
    "UI routes": {"Local", "Partial", "Different", "Open"},
    "Options": {"ui", "operator", "fixed", "open", "partial", "excluded"},
    "Admin paths": {"Local", "Partial", "Later", "Open"},
    "Device paths": {"Device", "Partial", "Later", "Open"},
}


def inventory(docs: Path) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {key: {} for key in BASELINE}

    def add(group: str, key: str, status: str) -> None:
        if key in result[group] or status not in STATES[group] or not key:
            raise ValueError(f"Unknown or duplicate entry in {group}: {key}")
        result[group][key] = status

    web = (docs / "ui-crosswalk.md").read_text(encoding="utf-8")
    routes, options = web.split("## Reference option index")
    for section, group, column in [(routes, "UI routes", 2), (options, "Options", 1)]:
        for line in section.splitlines():
            if line.startswith("| `"):
                parts = line[2:].split(" | ")
                add(group, parts[0].strip("`"), parts[column])
    for line in (docs / "parity.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| `/"):
            prefix, suffixes, state, _ = line[2:].split(" | ", 3)
            group = "Admin paths" if prefix.startswith("`/api/") else "Device paths"
            for name in re.findall(r"`([^`]+)`", suffixes):
                add(group, prefix.strip("`") + name, state)
    for group, expected in BASELINE.items():
        if len(result[group]) != expected:
            raise ValueError(f"Review the {group} baseline: expected {expected} unique items")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gaps",
        action="store_true",
        help="Print incomplete items and unconfirmed differences by name",
    )
    args = parser.parse_args()
    for group, items in inventory(ROOT / "docs").items():
        totals = Counter(items.values())
        print(f"{group} ({len(items)})", ", ".join(f"{k}={v}" for k, v in sorted(totals.items())))
        if args.gaps:
            for name, state in sorted(items.items()):
                if state.casefold() in {"open", "later", "partial", "different"}:
                    print(f"  {state:<10} {name}")
    print("Inventory coverage only. Review docs/acceptance.md for outstanding work.")


if __name__ == "__main__":
    main()
