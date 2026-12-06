# Vietnamese Bank Job Scraper & Processing Pipeline

Two-stage, resumable scraper and NLP/cleaning pipeline for collecting Vietnamese commercial bank IT & Operations job postings (**2016–2026**) for technology vendor concentration analysis.

Collects from job boards, official bank career portals, the Wayback Machine, and **Vietnamese press/news**, extracts a **fintech keyword taxonomy** per record, and escalates past sites that block automated access.

## Folder Structure

```text
bank_job_scraper/
├── config/
│   ├── banks.yaml          # Top 18 Vietnamese commercial banks, aliases, tickers, career portals, subsidiary exclusions
│   ├── keywords.yaml       # IT/Operations role filters & 6-domain tech keyword pre-tags
│   └── fintech_keywords.yaml # 11 fintech domains + named fintech vendors (VN & global) + press gates
├── collectors/
│   ├── fetcher.py          # curl_cffi HTTP client (GET & JSON POST) + optional SeleniumBase UC browser wrapper
│   ├── wayback.py          # Wayback Machine CDX probe, discovery, and raw snapshot fetcher (with 429 circuit breaker)
│   ├── live_boards.py      # Verified live boards (ubank, vietnamworks, topcv, careerviet, itviec) + bank_portals
│   ├── press.py            # Google News RSS per bank x year (2016+) & 9 publisher RSS feeds
│   ├── parallel.py         # Host-parallel fetching: concurrent across hosts, serialized per host
│   └── resilient.py        # Anti-blocking escalation ladder (HTTP -> Wayback -> browser) + per-host pacing
├── gui/
│   ├── i18n.py             # Bilingual localization (Vietnamese default + English)
│   ├── sources_frame.py    # Language switch, Quick Guide, sources, deps/net checks
│   ├── settings_frame.py   # Adjustable pacing, stability mode, UI scale, Wayback, dedup, checkpoints & paths
│   ├── banks_frame.py      # Target bank selector (Top 15 default) & paginated cleaned dataset preview
│   ├── scrape_frame.py     # Start/Pause/Stop controls, speed/heartbeat bar & bounded activity log
│   └── app.py              # Screen-adaptive CustomTkinter window with draggable resizable sidebar
├── utils/
│   └── diagnostics.py      # Dependency checker/installer, network speed probe & friendly error translator
├── parsers/
│   ├── date_parser.py      # JSON-LD, Vietnamese date, relative date, deadline & Wayback timestamp parser
│   └── html_parser.py      # Fast-path JSON-LD + VietnamWorks API JSON + DOM fallback extractor
├── pipeline/
│   ├── normalize_bank.py   # Canonical bank resolution & third-party/subsidiary filtering
│   ├── classify_role.py    # IT/Operations vs Non-IT classification & tech keyword pre-tagging
│   ├── extract_fintech.py  # Per-record fintech domain/vendor keyword extraction
│   ├── dedup.py            # Cross-board & multi-snapshot deduplication (preserving source_count)
│   └── processor.py        # End-to-end offline processor -> CSV / Parquet / Excel (.xlsx) / coverage report
├── storage/
│   └── raw_cache.sqlite    # Created automatically on first run (resumable raw HTML/JSON, CDX & checkpoints)
├── output/                 # Cleaned datasets & coverage reports
├── tests/
│   ├── test_pipeline.py    # Offline pipeline & parser tests
│   ├── test_fintech_and_press.py # Fintech extraction, press parsing, escalation & 2016-2026 dates
│   └── test_gui_and_hooks.py # Bilingual i18n, checkpoints, diagnostics, Excel & GUI tests
├── main.py                 # Desktop GUI entry point with zero-setup dependency bootstrap
├── launch_gui.bat          # Windows double-click launcher (auto-detects Python)
├── run_scrape.py           # CLI: Probe & scrape raw HTML/JSON into raw_cache.sqlite
└── run_process.py          # CLI: Clean, normalize, classify, deduplicate offline
```

## Setup (New PC Hand-Off)

1. Install **Python 3.10+** (on Windows, make sure **"Add Python to PATH"** is checked).
2. Double-click `launch_gui.bat` (or run `python main.py`).
   - If required libraries are missing on a new machine, `main.py` automatically prompts to install `requirements.txt` for you.
   - Inside the GUI, you can also click **🔧 Kiểm tra & Cài thư viện** (*Check & Install Libraries*) and **📶 Kiểm tra kết nối mạng** (*Test Network Connection*) anytime.
   - Cache and output paths are stored portably relative to the folder (`storage/raw_cache.sqlite` and `output/`).

## Desktop GUI (Recommended)

Launch the bilingual desktop UI (defaults to **Tiếng Việt**, switchable to **English** anytime at the top left):

```bash
python main.py
```
Or double-click `launch_gui.bat` on Windows.

Key GUI features:
- **Screen-adaptive & resizable:** Automatically scales to laptop/16:10/21:9 screens, includes a `85%–125%` UI Scale toggle, and lets you drag the divider bar to resize the left sidebar.
- **Checkpoints & Safe Resume:** Every completed bank/source task and URL is saved in SQLite (`scrape_checkpoints`). If interrupted, re-running continues where it left off; use **🔄 Đặt lại điểm dừng** (*Reset Checkpoints*) or **🗑️ Xóa toàn bộ Cache** (*Clear All Cache*) to restart.
- **Stability Mode (Weak CPU / Low RAM):** Enable **Chế độ ổn định** in Settings to throttle UI polling, free memory periodically, increase request delays, and disable heavy browser mode.
- **Auto-Process & Excel Export:** Automatically generates `jobs_cleaned.csv`, `jobs_cleaned.parquet`, `jobs_cleaned.xlsx`, and `coverage_report.csv` when live scraping finishes.

## CLI Workflow

### 1. Collect Live & Recent Bank Postings (Primary Verified Sources)
Uses fast Chrome-impersonated HTTP + VietnamWorks search JSON API by default:
- `ubank` (`ub.com.vn/viec-lam`) — banking-specialized board with IT/Ops category filters and historical postings
- `vietnamworks` (`ms.vietnamworks.com` search JSON API)
- `topcv` (`topcv.vn`)
- `careerviet` (`careerviet.vn`)
- `itviec` (`itviec.com`)
- `bank_portals` (verified HTML portals: `VCB`, `TCB`, `ACB`, `STB`, `SHB`, `SSB`)

```bash
python run_scrape.py live --sources ubank,vietnamworks,topcv,careerviet,itviec,bank_portals --max-per-bank 40 --max-pages 2
```
You can also filter to specific banks:
```bash
python run_scrape.py live --sources ubank,vietnamworks,topcv,careerviet,bank_portals --banks TCB,VCB,MBB,VPB,ACB,STB --max-per-bank 10 --max-pages 1
```
If a live site blocks HTTP requests with JS/Cloudflare, add `--use-browser` (runs visible SeleniumBase Chrome with a persistent profile in `storage/chrome_profile/`):
```bash
python run_scrape.py live --sources topcv,careerviet --use-browser
```

### 1a. Speed: host-parallel fetching

Measured on 2026-12-06, before optimising, over 4 bank hosts:

```
total 6.7s  =  network 6.0s (89%)  +  our own delay 0.7s (11%)
```

So **cutting the delay is nearly pointless** — the bottleneck was waiting on one request at a time. Overlapping *distinct* hosts is the real win:

| Run | Time | Result |
|---|---|---|
| sequential, 8 hosts | 12.0s | 8/8 ok |
| 6 workers, 8 hosts | 1.1s | 8/8 ok — **11x** |
| sequential, 12 real job pages (3 hosts) | 19.0s | 12/12 ok |
| 6 workers, same 12 pages | 8.7s | 12/12 ok — **2.2x** |

The second pair shows the safety property: those 12 URLs sat on only 3 hosts, so the speedup is capped at ~3x by design. **Concurrency is across hosts; each host stays strictly serialized with its full 1–2s delay**, so any single site sees exactly the load the sequential scraper produced. Verified by test: 4 threads hitting one host never overlap (`max_concurrent == 1`).

```bash
python run_scrape.py live --sources ubank,careerviet,bank_portals            # 6 workers (default)
python run_scrape.py live --sources bank_portals --workers 12                # faster, more 429 risk
python run_scrape.py live --sources bank_portals --workers 1                 # fully sequential
```

`web.archive.org`, `news.google.com` and `topcv.vn` are **never** parallelised (`SERIAL_ONLY_HOSTS`) — the archive rate-limits by IP hard enough to kill a whole run. Worker count is also clamped to the number of distinct hosts, since extra workers cannot help but can pile onto one site.

**The fastest practical setup**, given the probe data below, is to run the official bank portals with parallelism — they have the densest 2016 coverage (CTG 235, BID 134, AGR 131 snapshots) and none of them block.

### 1b. Press / News Signals (2016–2026) — fills the pre-2019 gap

Wayback coverage of Vietnamese job boards before 2019 is thin to absent (measured 2026-12-05 for 2016–2018: `careerviet.vn` **0** snapshots, `ub.com.vn` **0**, `topcv.vn` 196, `itviec.com` 300). Press archives reach back reliably, and Google News RSS honours `after:`/`before:`, so the sweep is one query per *(bank, year)*:

```bash
python run_scrape.py press --from-year 2016 --to-year 2026
python run_scrape.py press --from-year 2016 --to-year 2018 --banks VCB,TCB,BID --max-templates 2
```

Press records are **kept separate from job postings** — a news article is evidence *about* hiring, not a job posting, and must never inflate posting counts:

| Output | Contains |
|---|---|
| `jobs_cleaned.*` | `record_type = job_posting` only |
| `press_signals.*` | `recruitment_notice` (article mentions hiring) and `press_mention` (fintech-relevant only) |

### 1c. Sites that block automated access

Measured live on 2026-12-05:

| Source | Observed | Handling |
|---|---|---|
| `topcv.vn` | HTTP 403 + Cloudflare challenge | escalate to Wayback; `--browser-fallback` for a human challenge |
| `itviec.com` | TLS error — server certificate expired | escalate to Wayback (verification is **never** disabled) |
| `tuyendung.bidv.com.vn` | HTTP 200 with captcha markers | escalate |
| `careers.mbbank.com.vn` | HTTP 404 | fixed in `banks.yaml` → `tuyendung.mbbank.com.vn` |
| ubank, careerviet, vietnamworks, VCB/TCB/ACB/SHB/SSB/VPB | HTTP 200 | direct, no escalation |

The ladder tries the cheapest rung that works: **HTTP + Chrome TLS impersonation → Wayback snapshot → visible browser**. It is on by default:

```bash
python run_scrape.py live --sources topcv,itviec,bank_portals          # escalation on
python run_scrape.py live --sources topcv --browser-fallback           # allow human challenge
python run_scrape.py live --sources ubank --no-escalate                # direct HTTP only
```

It deliberately does **not** disable TLS verification, solve CAPTCHAs, rotate IPs, or route your URLs through third-party proxies — those either expose you to man-in-the-middle traffic interception or leak your research topic. When a site genuinely insists on a human, a human is asked once and the browser profile persists.

### 2. Historical Snapshots via Wayback Machine (2016–2026)
Checks how many archived snapshots exist per job board (`careerviet.vn`, `topcv.vn`, `ub.com.vn`, `vietjobs.vn`, `vietnamworks.com`, `itviec.com`) and bank career domain before downloading HTML:

```bash
python run_scrape.py probe --from-year 2016 --to-year 2026
```
> **Note on Wayback `HTTP 429`:** `web.archive.org` enforces aggressive IP-level rate limits. Both `probe` and `wayback` stop automatically after 3 consecutive `HTTP 429` responses so the script fails fast rather than hanging. If your IP is rate-limited by `web.archive.org`, wait before retrying or run `probe`/`wayback` from another network.

When Wayback is available, discover CDX URLs and download raw HTML (safe to stop and resume anytime):
```bash
python run_scrape.py wayback --from-year 2016 --to-year 2026 --max-pages 300
python run_scrape.py wayback --fetch-only --max-pages 500
```

Check cache progress anytime:
```bash
python run_scrape.py status
```

### 3. Clean, Normalize, Classify & Deduplicate (Offline)
Runs in seconds from `storage/raw_cache.sqlite` without hitting the network:

```bash
python run_process.py
```

Outputs in `output/`:
- `jobs_cleaned.xlsx` (`Cleaned_Jobs` & `Coverage_Report` sheets)
- `jobs_cleaned.parquet` & `jobs_cleaned.csv` (UTF-8 BOM for Excel)
- `coverage_report.csv` (Bank × Year posting counts for reporting coverage)
- `fintech_keyword_report.csv` (keyword × bank × year mention counts — the vendor-concentration input)
- `press_signals.csv` / `press_signals.xlsx` (news-derived recruitment & fintech signals)
- `processing_summary.json`

#### Fintech columns on every record

| Column | Meaning |
|---|---|
| `fintech_domains` | matched domains, e.g. `digital_lending;ekyc_identity;payments_wallets` |
| `fintech_keywords` | flat keyword list, e.g. `digital lending;ekyc;credit scoring;vnpay` |
| `fintech_vendors` | **named** fintech companies only, e.g. `vnpay;momo;temenos` |
| `fintech_keywords_json` / `fintech_vendors_json` | same, grouped by domain for programmatic use |
| `is_fintech_related`, `fintech_score` | boolean flag and weighted count (vendors count double) |
| `record_type` | `job_posting` / `recruitment_notice` / `press_mention` |

11 domains: `payments_wallets`, `open_banking_api`, `digital_lending`, `ekyc_identity`, `blockchain_dlt`, `regtech_compliance`, `fraud_risk_ai`, `digital_channels`, `wealth_insurtech`, `data_platform`, `automation_ops`.

Matching is word-boundary and diacritic-aware, so `sap` never matches inside `sapphire`. Names that collide with ordinary Vietnamese words (`cake`, `momo`, `tima`, `fiin`) only count when a finance/tech context word appears in the same record — "thợ làm bánh cake" is not a neobank. `napas` is treated as shared national infrastructure (a payments keyword), not a vendor choice, since every bank connects to it.

Tune the taxonomy by editing `config/fintech_keywords.yaml` — no code change needed.

### 4. Run Tests
```bash
python -m pytest -v
```

Each new module also carries a dependency-free self-check:
```bash
python -m pipeline.extract_fintech   # fintech taxonomy, boundaries, context gate
python -m collectors.resilient       # block classification & host pacing
python -m collectors.press           # RSS parsing & year-window queries
python -m collectors.parallel        # host concurrency vs per-host serialization
```

### Recommended full run for the 2016–2026 dataset

```bash
# 1. Live boards + official portals (6 workers, escalates past blocked sites automatically)
python run_scrape.py live --sources ubank,vietnamworks,topcv,careerviet,itviec,bank_portals     --max-per-bank 40 --max-pages 3 --workers 6

# 2. Press/news — the only dense source for 2016-2018
python run_scrape.py press --from-year 2016 --to-year 2026

# 3. Historical job-board snapshots
python run_scrape.py probe --from-year 2016 --to-year 2026      # check feasibility first
python run_scrape.py wayback --from-year 2016 --to-year 2026 --max-pages 500

# 4. Clean, classify, extract fintech keywords, export
python run_process.py --min-year 2016 --max-year 2026
```

Every stage is resumable: re-running skips completed bank/source/year tasks and already-cached URLs. `python run_scrape.py status` shows cache progress.

**On coverage honesty:** `date_source` records how each date was derived (`rss_pubdate`, `jsonld`, `text_posted`, `relative_text`, `deadline_minus_30d`, `wayback_capture`, `scrape_time`). Treat `wayback_capture` and `scrape_time` as approximations rather than true posting dates, and check `coverage_report.csv` before drawing year-over-year conclusions — 2016–2018 will be press-weighted, not board-weighted.
