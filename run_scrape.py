from __future__ import annotations

import argparse
import json
from pathlib import Path

from rich.console import Console
from rich.table import Table

from collectors import (
    discover_wayback_cdx,
    fetch_pending_wayback,
    probe_wayback_coverage,
    scrape_live_sources,
    scrape_press_sources,
)
from storage import RawCache

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "storage" / "raw_cache.sqlite"
DEFAULT_BANKS = ROOT / "config" / "banks.yaml"
DEFAULT_OUT = ROOT / "output"

console = Console()


def cmd_probe(args: argparse.Namespace) -> None:
    out_csv = DEFAULT_OUT / "wayback_probe.csv"
    console.print(f"[bold cyan]Probing Wayback CDX coverage ({args.from_year}-{args.to_year})...[/]")
    rows = probe_wayback_coverage(
        banks_config=DEFAULT_BANKS,
        output_csv=out_csv,
        from_year=args.from_year,
        to_year=args.to_year,
        limit_per_query=args.limit,
    )

    years = [str(y) for y in range(args.from_year, args.to_year + 1)]
    table = Table(title="Wayback Machine CDX Coverage Probe")
    table.add_column("Group", style="dim")
    table.add_column("Target", style="bold")
    table.add_column("Sample", justify="right")
    for y in years:
        table.add_column(y, justify="right")

    for r in rows:
        table.add_row(
            str(r["group"]),
            str(r["target"]),
            f"{r['sample_total']}{'+' if r['hit_limit'] else ''}",
            *(str(r[y]) for y in years),
        )
    console.print(table)
    console.print(f"[green]Saved probe report to:[/] {out_csv}")


def cmd_wayback(args: argparse.Namespace) -> None:
    if not args.fetch_only:
        console.print(
            f"[bold cyan]Discovering Wayback CDX URLs ({args.from_year}-{args.to_year})...[/]"
        )
        disc = discover_wayback_cdx(
            db_path=DEFAULT_DB,
            banks_config=DEFAULT_BANKS,
            from_year=args.from_year,
            to_year=args.to_year,
            limit_per_domain=args.cdx_limit,
            include_boards=not args.portals_only,
            include_bank_portals=not args.boards_only,
        )
        console.print(f"CDX discovery: {json.dumps(disc)}")

    if not args.discover_only:
        console.print(f"[bold cyan]Fetching up to {args.max_pages} pending Wayback snapshots...[/]")
        res = fetch_pending_wayback(
            db_path=DEFAULT_DB,
            max_pages=args.max_pages,
            domain=args.domain,
            job_paths_only=args.job_paths_only,
            distinct_urls=args.job_paths_only,
        )
        console.print(f"[green]Wayback fetch result:[/] {json.dumps(res)}")


def cmd_live(args: argparse.Namespace) -> None:
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    bank_ids = [b.strip().upper() for b in args.banks.split(",") if b.strip()] if args.banks else None
    console.print(
        f"[bold cyan]Scraping live sources {sources} (use_browser={args.use_browser})...[/]"
    )
    res = scrape_live_sources(
        db_path=DEFAULT_DB,
        banks_config=DEFAULT_BANKS,
        sources=sources,
        bank_ids=bank_ids,
        use_browser=args.use_browser,
        headless=args.headless,
        profile_dir=ROOT / "storage" / "chrome_profile",
        max_jobs_per_bank_per_source=args.max_per_bank,
        max_pages=args.max_pages,
        escalate_blocked=not args.no_escalate,
        parallel_workers=args.workers,
        allow_wayback_fallback=not args.no_wayback_fallback,
        allow_browser_fallback=args.browser_fallback,
        from_year=args.from_year,
        to_year=args.to_year,
    )
    console.print(f"[green]Live scrape result:[/] {json.dumps(res)}")


def cmd_press(args: argparse.Namespace) -> None:
    bank_ids = [b.strip().upper() for b in args.banks.split(",") if b.strip()] if args.banks else None
    console.print(
        f"[bold cyan]Collecting press/news signals {args.from_year}-{args.to_year}"
        f" (gnews={not args.no_google_news}, feeds={not args.no_feeds})...[/]"
    )
    res = scrape_press_sources(
        db_path=DEFAULT_DB,
        banks_config=DEFAULT_BANKS,
        bank_ids=bank_ids,
        from_year=args.from_year,
        to_year=args.to_year,
        use_google_news=not args.no_google_news,
        use_publisher_feeds=not args.no_feeds,
        max_templates=args.max_templates,
    )
    console.print(f"[green]Press scrape result:[/] {json.dumps(res)}")


def cmd_status(_args: argparse.Namespace) -> None:
    with RawCache(DEFAULT_DB) as cache:
        stats = cache.get_stats()
    console.print_json(data=stats)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Vietnamese Bank Job Scraper CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Check Wayback Machine coverage (2019-2026) per site")
    p_probe.add_argument("--from-year", type=int, default=2016)
    p_probe.add_argument("--to-year", type=int, default=2026)
    p_probe.add_argument("--limit", type=int, default=500)
    p_probe.set_defaults(func=cmd_probe)

    p_wb = sub.add_parser("wayback", help="Discover and fetch historical job snapshots from Wayback")
    p_wb.add_argument("--from-year", type=int, default=2016)
    p_wb.add_argument("--to-year", type=int, default=2026)
    p_wb.add_argument("--cdx-limit", type=int, default=2000)
    p_wb.add_argument("--max-pages", type=int, default=300)
    p_wb.add_argument("--domain", type=str, default=None)
    p_wb.add_argument("--discover-only", action="store_true")
    p_wb.add_argument("--fetch-only", action="store_true")
    p_wb.add_argument(
        "--job-paths-only",
        action="store_true",
        help="Fetch only job-detail URLs, one capture each (skips career homepages "
        "archived hundreds of times and static assets)",
    )
    p_wb.add_argument("--portals-only", action="store_true")
    p_wb.add_argument("--boards-only", action="store_true")
    p_wb.set_defaults(func=cmd_wayback)

    p_live = sub.add_parser("live", help="Scrape current job boards & official bank career portals")
    p_live.add_argument(
        "--sources",
        type=str,
        default="ubank,vietnamworks,topcv,careerviet,itviec,bank_portals",
        help="Comma-separated sources",
    )
    p_live.add_argument("--banks", type=str, default=None, help="Optional comma-separated bank IDs (e.g. VCB,TCB)")
    p_live.add_argument("--max-per-bank", type=int, default=40)
    p_live.add_argument("--max-pages", type=int, default=2)
    p_live.add_argument("--use-browser", action="store_true", help="Use SeleniumBase UC browser")
    p_live.add_argument("--headless", action="store_true", help="Run browser headless (not recommended for Cloudflare)")
    p_live.add_argument(
        "--workers",
        type=int,
        default=6,
        help="Parallel workers across DIFFERENT hosts (default 6; 1 = sequential). "
             "Per-host delay is always preserved, so no single site sees more load.",
    )
    p_live.add_argument("--from-year", type=int, default=2016, help="Earliest year for archive fallback")
    p_live.add_argument("--to-year", type=int, default=2026)
    p_live.add_argument(
        "--no-escalate",
        action="store_true",
        help="Disable the anti-blocking escalation ladder (direct HTTP only)",
    )
    p_live.add_argument(
        "--no-wayback-fallback",
        action="store_true",
        help="Do not read blocked pages via the Wayback archive",
    )
    p_live.add_argument(
        "--browser-fallback",
        action="store_true",
        help="Open a visible browser when a site requires a human challenge",
    )
    p_live.set_defaults(func=cmd_live)

    p_press = sub.add_parser(
        "press", help="Collect press/news recruitment & fintech signals (2016-2026)"
    )
    p_press.add_argument("--from-year", type=int, default=2016)
    p_press.add_argument("--to-year", type=int, default=2026)
    p_press.add_argument("--banks", type=str, default=None, help="Comma-separated bank IDs")
    p_press.add_argument("--max-templates", type=int, default=4, help="Query templates per bank-year")
    p_press.add_argument("--no-google-news", action="store_true")
    p_press.add_argument("--no-feeds", action="store_true", help="Skip publisher RSS feeds")
    p_press.set_defaults(func=cmd_press)

    p_status = sub.add_parser("status", help="Show raw_cache.sqlite statistics")
    p_status.set_defaults(func=cmd_status)

    return parser


if __name__ == "__main__":
    args = build_parser().parse_args()
    args.func(args)
