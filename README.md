# Vietnamese Bank Job Scraper & Processing Pipeline

Two-stage, resumable scraper and NLP/cleaning pipeline for collecting Vietnamese commercial bank IT & Operations job postings (**2019–2026**) for technology vendor concentration analysis.

## Folder Structure

```text
bank_job_scraper/
├── config/
│   ├── banks.yaml          # Top 18 Vietnamese commercial banks, aliases, tickers, career portals, subsidiary exclusions
│   └── keywords.yaml       # IT/Operations role filters & 6-domain tech keyword pre-tags
├── collectors/
│   ├── fetcher.py          # curl_cffi HTTP client (GET & JSON POST) + optional SeleniumBase UC browser wrapper
│   ├── wayback.py          # Wayback Machine CDX probe, discovery, and raw snapshot fetcher (with 429 circuit breaker)
│   └── live_boards.py      # Verified live boards (ubank, vietnamworks, topcv, careerviet, itviec) + bank_portals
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
│   ├── dedup.py            # Cross-board & multi-snapshot deduplication (preserving source_count)
│   └── processor.py        # End-to-end offline processor -> CSV / Parquet / Excel (.xlsx) / coverage report
├── storage/
│   └── raw_cache.sqlite    # Created automatically on first run (resumable raw HTML/JSON, CDX & checkpoints)
├── output/                 # Cleaned datasets & coverage reports
├── tests/
│   ├── test_pipeline.py    # Offline pipeline & parser tests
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

### 2. Historical Snapshots via Wayback Machine (2019–2026)
Checks how many archived snapshots exist per job board (`careerviet.vn`, `topcv.vn`, `ub.com.vn`, `vietjobs.vn`, `vietnamworks.com`, `itviec.com`) and bank career domain before downloading HTML:

```bash
python run_scrape.py probe --from-year 2019 --to-year 2026
```
> **Note on Wayback `HTTP 429`:** `web.archive.org` enforces aggressive IP-level rate limits. Both `probe` and `wayback` stop automatically after 3 consecutive `HTTP 429` responses so the script fails fast rather than hanging. If your IP is rate-limited by `web.archive.org`, wait before retrying or run `probe`/`wayback` from another network.

When Wayback is available, discover CDX URLs and download raw HTML (safe to stop and resume anytime):
```bash
python run_scrape.py wayback --from-year 2019 --to-year 2026 --max-pages 300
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
- `processing_summary.json`

### 4. Run Tests
```bash
python -m pytest -v
```
