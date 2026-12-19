"""Embed reports/setup_review.json into the Setup Review page.

    python scripts/build_review_page.py
Writes reports/setup_review.html. Open it in a browser; choices are kept in
that browser. The same page is also hosted online so choices come back to
the project.
"""
from __future__ import annotations

import argparse
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "smcbot" / "review" / "template.html"


def build(data_json: str) -> str:
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data_json.replace("<", "\\u003c"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("reports/setup_review.json"))
    ap.add_argument("--out", type=Path, default=Path("reports/setup_review.html"))
    args = ap.parse_args()
    args.out.write_text(build(args.data.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
