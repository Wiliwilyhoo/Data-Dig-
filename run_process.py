from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console

from pipeline import run_processing_pipeline

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "storage" / "raw_cache.sqlite"
DEFAULT_BANKS = ROOT / "config" / "banks.yaml"
DEFAULT_KEYWORDS = ROOT / "config" / "keywords.yaml"
DEFAULT_FINTECH = ROOT / "config" / "fintech_keywords.yaml"
DEFAULT_OUT = ROOT / "output"

console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline cleaning, bank normalization, role classification, and deduplication."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-year", type=int, default=2016)
    parser.add_argument("--max-year", type=int, default=2026)
    parser.add_argument(
        "--keep-non-it",
        action="store_true",
        help="Include non-IT bank postings in output (marked with is_it_ops=False)",
    )
    args = parser.parse_args()

    summary = run_processing_pipeline(
        db_path=args.db,
        banks_config=DEFAULT_BANKS,
        keywords_config=DEFAULT_KEYWORDS,
        fintech_config=DEFAULT_FINTECH,
        output_dir=args.out,
        min_year=args.min_year,
        max_year=args.max_year,
        keep_non_it=args.keep_non_it,
    )
    console.print("[bold green]Processing completed![/]")
    console.print_json(data=summary)


if __name__ == "__main__":
    main()
