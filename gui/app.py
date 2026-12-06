from __future__ import annotations

import json
import logging
import queue
import threading
import time
from pathlib import Path
from tkinter import messagebox
from typing import Optional

import customtkinter as ctk
import pandas as pd

from collectors.live_boards import scrape_live_sources
from collectors.wayback import (
    discover_wayback_cdx,
    fetch_pending_wayback,
    probe_wayback_coverage,
)
from gui.banks_frame import BanksFrame
from gui.i18n import DEFAULT_LANG, I18n
from gui.scrape_frame import ScrapeFrame
from gui.settings_frame import SettingsFrame
from gui.sources_frame import SourcesFrame
from pipeline.processor import run_processing_pipeline
from storage.cache import RawCache
from utils.diagnostics import (
    check_requirements,
    format_friendly_error,
    install_requirements,
    test_network_connection,
)

logger = logging.getLogger("bank_job_scraper")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_BANKS_CFG = ROOT_DIR / "config" / "banks.yaml"
DEFAULT_KEYWORDS_CFG = ROOT_DIR / "config" / "keywords.yaml"
DEFAULT_FINTECH_CFG = ROOT_DIR / "config" / "fintech_keywords.yaml"
DEFAULT_REQS_PATH = ROOT_DIR / "requirements.txt"
DEFAULT_SETTINGS_PATH = ROOT_DIR / "storage" / "ui_settings.json"


class App(ctk.CTk):
    """
    Main application window repurposed from bank_reviews_scraper.
    Features screen-adaptive sizing, draggable resizable left sidebar,
    bilingual UI (Vietnamese default), low-resource mode, checkpoints, and diagnostics.
    """

    def __init__(
        self,
        start_hidden: bool = False,
        settings_path: Optional[Path | str] = None,
    ):
        super().__init__()
        if start_hidden:
            self.withdraw()

        self.settings_path = Path(settings_path) if settings_path else DEFAULT_SETTINGS_PATH
        self.i18n = I18n(DEFAULT_LANG)
        self.title(self.i18n.t("app_title"))

        # Screen-adaptive sizing across laptops, 16:10, and 21:9 ultrawides
        sw = max(800, self.winfo_screenwidth())
        sh = max(600, self.winfo_screenheight())
        win_w = min(1360, max(860, int(sw * 0.85)))
        win_h = min(880, max(600, int(sh * 0.85)))
        pos_x = max(0, (sw - win_w) // 2)
        pos_y = max(0, (sh - win_h) // 2)
        self.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.minsize(820, 560)

        self._sidebar_width = 330
        self._drag_start_x = 0
        self._drag_start_w = 330
        self._low_resource_mode = False

        self.event_queue: queue.Queue = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._running_mode: Optional[str] = None
        self._run_start_ts: float = 0.0
        self._last_progress_ts: float = 0.0
        self._last_heartbeat_sec: int = 0
        self._poll_after_id: Optional[str] = None
        self._closed = False
        self._help_window: Optional[ctk.CTkToplevel] = None

        self._build_layout()
        self._load_preferences()
        self._refresh_summaries()
        self._poll_events()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=0, minsize=self._sidebar_width)
        self.grid_columnconfigure(1, weight=0, minsize=6)
        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Left Resizable Sidebar ───────────────────────────────────────────
        self.sidebar = ctk.CTkFrame(self, width=self._sidebar_width, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(0, weight=1)
        self.sidebar.grid_columnconfigure(0, weight=1)

        self.sidebar_scroll = ctk.CTkScrollableFrame(
            self.sidebar, width=self._sidebar_width - 24, corner_radius=0, fg_color="transparent"
        )
        self.sidebar_scroll.grid(row=0, column=0, sticky="nsew")

        self.sources_frame = SourcesFrame(
            self.sidebar_scroll,
            i18n=self.i18n,
            on_language_change=self._on_language_change,
            on_process=self._handle_process,
            on_wayback_probe=self._handle_wayback_probe,
            on_wayback_scrape=self._handle_wayback_scrape,
            on_check_deps=self._handle_check_deps,
            on_net_test=self._handle_net_test,
            on_help=self._show_help_dialog,
            fg_color="transparent",
        )
        self.sources_frame.pack(fill="x", padx=0, pady=0)

        self.settings_frame = SettingsFrame(
            self.sidebar_scroll,
            i18n=self.i18n,
            root_dir=ROOT_DIR,
            on_low_resource_change=self._on_low_resource_change,
            on_scale_change=self._on_scale_change,
            on_reset_checkpoint=self._handle_reset_checkpoint,
            on_clear_cache=self._handle_clear_cache,
            fg_color="transparent",
        )
        self.settings_frame.pack(fill="x", padx=0, pady=0)

        # ── Draggable Resizer Sash ───────────────────────────────────────────
        self.sash = ctk.CTkFrame(
            self,
            width=6,
            corner_radius=0,
            fg_color=("gray80", "gray22"),
            cursor="sb_h_double_arrow",
        )
        self.sash.grid(row=0, column=1, sticky="ns")
        self.sash.bind("<ButtonPress-1>", self._on_sash_press)
        self.sash.bind("<B1-Motion>", self._on_sash_drag)

        # ── Right Main Panel ─────────────────────────────────────────────────
        main_panel = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        main_panel.grid(row=0, column=2, sticky="nsew", padx=5, pady=5)
        main_panel.grid_rowconfigure(0, weight=3)
        main_panel.grid_rowconfigure(1, weight=2)
        main_panel.grid_columnconfigure(0, weight=1)

        self.banks_frame = BanksFrame(
            main_panel,
            banks_config=DEFAULT_BANKS_CFG,
            i18n=self.i18n,
            fg_color=("gray96", "gray13"),
            corner_radius=10,
        )
        self.banks_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=(5, 3))

        self.scrape_frame = ScrapeFrame(
            main_panel,
            i18n=self.i18n,
            on_start=self._handle_start_live,
            on_pause=self._handle_pause,
            on_stop=self._handle_stop,
            fg_color=("gray96", "gray13"),
            corner_radius=10,
        )
        self.scrape_frame.grid(row=1, column=0, sticky="nsew", padx=5, pady=(3, 5))

    # ── Sidebar Resize & Scaling ─────────────────────────────────────────────

    def _on_sash_press(self, event) -> None:
        self._drag_start_x = event.x_root
        self._drag_start_w = self._sidebar_width

    def _on_sash_drag(self, event) -> None:
        delta = event.x_root - self._drag_start_x
        self._set_sidebar_width(self._drag_start_w + delta)

    def _set_sidebar_width(self, width: int) -> None:
        clamped = max(260, min(580, int(width)))
        self._sidebar_width = clamped
        self.grid_columnconfigure(0, minsize=clamped)
        self.sidebar.configure(width=clamped)
        self.sidebar_scroll.configure(width=max(220, clamped - 24))
        self.settings_frame.update_wraplength(clamped)

    def _on_low_resource_change(self, enabled: bool) -> None:
        self._low_resource_mode = enabled
        self.banks_frame.set_low_resource_mode(enabled)
        self._save_preferences()

    def _on_scale_change(self, scale: float) -> None:
        try:
            ctk.set_widget_scaling(scale)
        except Exception:
            pass
        self._save_preferences()

    def _on_language_change(self, lang: str) -> None:
        self.i18n.set_lang(lang)
        self.title(self.i18n.t("app_title"))
        self.sources_frame.apply_language(self.i18n)
        self.settings_frame.apply_language(self.i18n)
        self.banks_frame.apply_language(self.i18n)
        self.scrape_frame.apply_language(self.i18n)
        self._save_preferences()

    # ── Preferences Persistence ──────────────────────────────────────────────

    def _save_preferences(self) -> None:
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "lang": self.i18n.lang,
                "sidebar_width": self._sidebar_width,
                "selected_banks": self.banks_frame.get_selected_bank_ids(),
                "selected_sources": self.sources_frame.get_selected_sources(),
                "selected_ubank_groups": self.sources_frame.get_selected_ubank_groups(),
                "auto_process": self.sources_frame.get_auto_process(),
                "resume_checkpoint": self.sources_frame.get_resume_checkpoint(),
                "settings": self.settings_frame.export_preferences(),
            }
            self.settings_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def _load_preferences(self) -> None:
        if not self.settings_path.exists():
            return
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(data, dict):
            return

        if "sidebar_width" in data:
            self._set_sidebar_width(int(data["sidebar_width"]))
        if "settings" in data and isinstance(data["settings"], dict):
            self.settings_frame.import_preferences(data["settings"])
            self._low_resource_mode = bool(data["settings"].get("low_resource_mode", False))
            self.banks_frame.set_low_resource_mode(self._low_resource_mode)
        if "selected_banks" in data and isinstance(data["selected_banks"], list):
            self.banks_frame.set_selected_bank_ids(data["selected_banks"])
        if "selected_sources" in data and isinstance(data["selected_sources"], list):
            wanted_src = set(data["selected_sources"])
            for k, var in self.sources_frame.source_vars.items():
                var.set(k in wanted_src)
        if "selected_ubank_groups" in data and isinstance(data["selected_ubank_groups"], list):
            wanted_grp = set(data["selected_ubank_groups"])
            for k, var in self.sources_frame.group_vars.items():
                var.set(k in wanted_grp)
        if "auto_process" in data:
            self.sources_frame.auto_process_var.set(bool(data["auto_process"]))
        if "resume_checkpoint" in data:
            self.sources_frame.resume_checkpoint_var.set(bool(data["resume_checkpoint"]))
        if "lang" in data and data["lang"] in ("vi", "en"):
            self._on_language_change(str(data["lang"]))

    # ── Worker Management ────────────────────────────────────────────────────

    def _is_busy(self) -> bool:
        return self._worker_thread is not None and self._worker_thread.is_alive()

    def _validate_before_run(self, check_live_selections: bool = False) -> bool:
        errs = self.settings_frame.validate_inputs(self.i18n)
        if check_live_selections:
            sources = self.sources_frame.get_selected_sources()
            if not sources:
                errs.append(self.i18n.t("warn_no_sources"))
            elif "ubank" in sources and not self.sources_frame.get_selected_ubank_groups():
                errs.append(self.i18n.t("val_no_ubank_groups"))
            if not self.banks_frame.get_selected_bank_ids():
                errs.append(self.i18n.t("warn_no_banks"))
        if errs:
            msg = "\n".join(f"• {e}" for e in errs)
            self.scrape_frame.log(msg, "warning")
            messagebox.showwarning(self.i18n.t("val_title"), msg)
            return False
        return True

    def _launch_worker(self, mode: str, mode_label: str, target, args: tuple) -> bool:
        if self._is_busy():
            self.scrape_frame.log(self.i18n.t("warn_busy"), "warning")
            return False

        self._stop_event.clear()
        self._pause_event.set()
        self._running_mode = mode
        self._run_start_ts = time.monotonic()
        self._last_progress_ts = self._run_start_ts
        self._last_heartbeat_sec = 0

        self.sources_frame.set_busy(True)
        self.settings_frame.set_busy(True)
        self.scrape_frame.set_running_state(True, mode_label=mode_label)
        self.scrape_frame.update_progress(0, 0, 0, 0, 0, 0.0)
        self.scrape_frame.update_speed(0.0, 0.0, mode_label)

        self._worker_thread = threading.Thread(target=target, args=args, daemon=True)
        self._worker_thread.start()
        return True

    # ── Action Handlers ──────────────────────────────────────────────────────

    def _handle_start_live(self) -> None:
        if not self._validate_before_run(check_live_selections=True):
            return
        sources = self.sources_frame.get_selected_sources()
        bank_ids = self.banks_frame.get_selected_bank_ids()
        ubank_groups = self.sources_frame.get_selected_ubank_groups()
        auto_proc = self.sources_frame.get_auto_process()
        resume_ckpt = self.sources_frame.get_resume_checkpoint()
        cfg = self.settings_frame.get_config()
        self._save_preferences()

        self.scrape_frame.log(
            self.i18n.t(
                "log_start_live",
                sources=", ".join(sources),
                n_banks=len(bank_ids),
                max_per_bank=cfg["max_per_bank"],
                max_pages=cfg["max_pages"],
                resume=resume_ckpt,
            ),
            "info",
        )
        self._launch_worker(
            "live",
            "Live",
            self._live_worker,
            (sources, bank_ids, ubank_groups, resume_ckpt, auto_proc, cfg),
        )

    def _handle_wayback_probe(self) -> None:
        if not self._validate_before_run(check_live_selections=False):
            return
        cfg = self.settings_frame.get_config()
        self._save_preferences()
        self.scrape_frame.log(
            self.i18n.t(
                "log_start_probe",
                from_year=cfg["wb_from_year"],
                to_year=cfg["wb_to_year"],
                limit=cfg["wb_probe_limit"],
            ),
            "info",
        )
        self._launch_worker("probe", "Wayback Probe", self._probe_worker, (cfg,))

    def _handle_wayback_scrape(self) -> None:
        if not self._validate_before_run(check_live_selections=False):
            return
        cfg = self.settings_frame.get_config()
        self._save_preferences()
        self.scrape_frame.log(
            self.i18n.t(
                "log_start_wayback",
                from_year=cfg["wb_from_year"],
                to_year=cfg["wb_to_year"],
                max_pages=cfg["wb_max_pages"],
                fetch_only=cfg["wb_fetch_only"],
            ),
            "info",
        )
        self._launch_worker("wayback", "Wayback", self._wayback_worker, (cfg,))

    def _handle_process(self) -> None:
        if not self._validate_before_run(check_live_selections=False):
            return
        cfg = self.settings_frame.get_config()
        self._save_preferences()
        self.scrape_frame.log(self.i18n.t("log_start_process"), "info")
        self._launch_worker("process", "Process", self._process_worker, (cfg,))

    def _handle_check_deps(self) -> None:
        if self._is_busy():
            self.scrape_frame.log(self.i18n.t("warn_busy"), "warning")
            return
        self.scrape_frame.log(self.i18n.t("deps_checking"), "info")
        installed, missing = check_requirements(DEFAULT_REQS_PATH)
        if not missing:
            msg = self.i18n.t("deps_all_ok", count=len(installed))
            self.scrape_frame.log(msg, "success")
            messagebox.showinfo(self.i18n.t("btn_check_deps"), msg)
            return

        prompt = self.i18n.t(
            "deps_missing_prompt", count=len(missing), pkgs=", ".join(missing)
        )
        if messagebox.askyesno(self.i18n.t("btn_check_deps"), prompt):
            self.scrape_frame.log(self.i18n.t("deps_installing"), "info")
            self._launch_worker("deps", "pip install", self._deps_worker, ())

    def _handle_net_test(self) -> None:
        if self._is_busy():
            self.scrape_frame.log(self.i18n.t("warn_busy"), "warning")
            return
        cfg = self.settings_frame.get_config()
        self.scrape_frame.log(self.i18n.t("net_testing"), "info")
        self._launch_worker("net_test", "Network Test", self._net_test_worker, (cfg,))

    def _handle_reset_checkpoint(self) -> None:
        if self._is_busy():
            self.scrape_frame.log(self.i18n.t("warn_busy"), "warning")
            return
        if not messagebox.askyesno(
            self.i18n.t("confirm_reset_title"), self.i18n.t("confirm_reset_body")
        ):
            return
        db_path = Path(self.settings_frame.get_db_path())
        count = 0
        if db_path.exists():
            with RawCache(db_path) as cache:
                count = cache.reset_checkpoints(run_scope=None, reset_cdx_pending=True)
        self.scrape_frame.log(self.i18n.t("log_checkpoint_reset", count=count), "success")
        self._refresh_summaries()

    def _handle_clear_cache(self) -> None:
        if self._is_busy():
            self.scrape_frame.log(self.i18n.t("warn_busy"), "warning")
            return
        if not messagebox.askyesno(
            self.i18n.t("confirm_clear_title"), self.i18n.t("confirm_clear_body")
        ):
            return
        db_path = Path(self.settings_frame.get_db_path())
        if db_path.exists():
            with RawCache(db_path) as cache:
                cache.clear_all_data()
        self.scrape_frame.log(self.i18n.t("log_cache_cleared"), "warning")
        self._refresh_summaries()

    def _show_help_dialog(self) -> None:
        if self._help_window is not None and self._help_window.winfo_exists():
            self._help_window.focus()
            return
        win = ctk.CTkToplevel(self)
        win.title(self.i18n.t("help_title"))
        win.geometry("580x400")
        win.transient(self)
        txt = ctk.CTkTextbox(win, font=ctk.CTkFont(size=12), wrap="word")
        txt.pack(fill="both", expand=True, padx=14, pady=14)
        txt.insert("1.0", self.i18n.t("help_body"))
        txt.configure(state="disabled")
        self._help_window = win

    def _handle_pause(self) -> None:
        if self._pause_event.is_set():
            self._pause_event.clear()
            self.scrape_frame.set_paused(True)
            self.scrape_frame.log(self.i18n.t("log_paused"), "warning")
        else:
            self._pause_event.set()
            self.scrape_frame.set_paused(False)
            self._last_progress_ts = time.monotonic()
            self.scrape_frame.log(self.i18n.t("log_resumed"), "info")

    def _handle_stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()
        self.scrape_frame.set_status("stopped", self.i18n.t("status_stopping"))
        self.scrape_frame.log(self.i18n.t("log_stopped"), "warning")

    # ── Worker Threads ───────────────────────────────────────────────────────

    def _live_worker(
        self,
        sources: list[str],
        bank_ids: list[str],
        ubank_groups: list[str],
        resume_ckpt: bool,
        auto_proc: bool,
        cfg: dict[str, object],
    ) -> None:
        try:
            all_selected = None if len(bank_ids) == len(self.banks_frame.banks_data) else bank_ids
            res = scrape_live_sources(
                db_path=str(cfg["db_path"]),
                banks_config=DEFAULT_BANKS_CFG,
                sources=sources,
                bank_ids=all_selected,
                use_browser=bool(cfg["use_browser"]),
                headless=bool(cfg["headless"]),
                profile_dir=ROOT_DIR / "storage" / "chrome_profile",
                max_jobs_per_bank_per_source=int(cfg["max_per_bank"]),
                max_pages=int(cfg["max_pages"]),
                min_delay=float(cfg["min_delay"]),
                max_delay=float(cfg["max_delay"]),
                timeout=float(cfg["timeout"]),
                max_retries=int(cfg["max_retries"]),
                ubank_groups=ubank_groups or None,
                resume_from_checkpoint=resume_ckpt,
                low_resource_mode=bool(cfg["low_resource_mode"]),
                on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                on_progress=lambda st: self.event_queue.put(("progress", st)),
                stop_check=self._stop_event.is_set,
                pause_check=self._pause_event.wait,
            )
            self.event_queue.put(("live_done", res))

            if auto_proc and not self._stop_event.is_set():
                self.event_queue.put(("log", (self.i18n.t("log_auto_process_start"), "info")))
                summary = run_processing_pipeline(
                    db_path=str(cfg["db_path"]),
                    banks_config=DEFAULT_BANKS_CFG,
                    keywords_config=DEFAULT_KEYWORDS_CFG,
                    fintech_config=DEFAULT_FINTECH_CFG,
                    output_dir=str(cfg["output_dir"]),
                    min_year=int(cfg["proc_min_year"]),
                    max_year=int(cfg["proc_max_year"]),
                    keep_non_it=bool(cfg["keep_non_it"]),
                    body_jaccard_threshold=float(cfg["body_jaccard_threshold"]),
                    title_plus_body_threshold=float(cfg["title_plus_body_threshold"]),
                    on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                    on_progress=lambda st: self.event_queue.put(("progress", st)),
                    low_resource_mode=bool(cfg["low_resource_mode"]),
                    export_excel=bool(cfg["export_excel"]),
                )
                self.event_queue.put(("process_done", summary))
        except Exception as exc:
            logger.error("Live scrape error: %s", exc, exc_info=True)
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    def _probe_worker(self, cfg: dict[str, object]) -> None:
        try:
            out_csv = Path(str(cfg["output_dir"])) / "wayback_probe.csv"
            rows = probe_wayback_coverage(
                banks_config=DEFAULT_BANKS_CFG,
                output_csv=out_csv,
                from_year=int(cfg["wb_from_year"]),
                to_year=int(cfg["wb_to_year"]),
                limit_per_query=int(cfg["wb_probe_limit"]),
                min_delay=float(cfg["min_delay"]),
                max_delay=float(cfg["max_delay"]),
                timeout=float(cfg["timeout"]),
                max_retries=int(cfg["max_retries"]),
                max_consecutive_429=int(cfg["wb_max_429"]),
                low_resource_mode=bool(cfg["low_resource_mode"]),
                on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                on_progress=lambda st: self.event_queue.put(("progress", st)),
                stop_check=self._stop_event.is_set,
                pause_check=self._pause_event.wait,
            )
            self.event_queue.put(("probe_done", (len(rows), str(out_csv))))
        except Exception as exc:
            logger.error("Wayback probe error: %s", exc, exc_info=True)
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    def _wayback_worker(self, cfg: dict[str, object]) -> None:
        try:
            cdx_res = {"discovered": 0, "inserted_new": 0}
            if not bool(cfg["wb_fetch_only"]):
                cdx_res = discover_wayback_cdx(
                    db_path=str(cfg["db_path"]),
                    banks_config=DEFAULT_BANKS_CFG,
                    from_year=int(cfg["wb_from_year"]),
                    to_year=int(cfg["wb_to_year"]),
                    limit_per_domain=int(cfg["wb_cdx_limit"]),
                    include_boards=bool(cfg["wb_include_boards"]),
                    include_bank_portals=bool(cfg["wb_include_portals"]),
                    min_delay=float(cfg["min_delay"]),
                    max_delay=float(cfg["max_delay"]),
                    timeout=float(cfg["timeout"]),
                    max_retries=int(cfg["max_retries"]),
                    max_consecutive_429=int(cfg["wb_max_429"]),
                    low_resource_mode=bool(cfg["low_resource_mode"]),
                    on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                    on_progress=lambda st: self.event_queue.put(("progress", st)),
                    stop_check=self._stop_event.is_set,
                    pause_check=self._pause_event.wait,
                )

            fetch_res = {"fetched_ok": 0, "skipped_dup_digest": 0, "failed": 0}
            if not self._stop_event.is_set():
                fetch_res = fetch_pending_wayback(
                    db_path=str(cfg["db_path"]),
                    max_pages=int(cfg["wb_max_pages"]),
                    min_delay=float(cfg["min_delay"]),
                    max_delay=float(cfg["max_delay"]),
                    timeout=float(cfg["timeout"]),
                    max_retries=int(cfg["max_retries"]),
                    max_consecutive_429=int(cfg["wb_max_429"]),
                    low_resource_mode=bool(cfg["low_resource_mode"]),
                    on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                    on_progress=lambda st: self.event_queue.put(("progress", st)),
                    stop_check=self._stop_event.is_set,
                    pause_check=self._pause_event.wait,
                )
            self.event_queue.put(("wayback_done", (cdx_res, fetch_res)))
        except Exception as exc:
            logger.error("Wayback scrape error: %s", exc, exc_info=True)
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    def _process_worker(self, cfg: dict[str, object]) -> None:
        try:
            summary = run_processing_pipeline(
                db_path=str(cfg["db_path"]),
                banks_config=DEFAULT_BANKS_CFG,
                keywords_config=DEFAULT_KEYWORDS_CFG,
                fintech_config=DEFAULT_FINTECH_CFG,
                output_dir=str(cfg["output_dir"]),
                min_year=int(cfg["proc_min_year"]),
                max_year=int(cfg["proc_max_year"]),
                keep_non_it=bool(cfg["keep_non_it"]),
                body_jaccard_threshold=float(cfg["body_jaccard_threshold"]),
                title_plus_body_threshold=float(cfg["title_plus_body_threshold"]),
                on_log=lambda msg, lvl: self.event_queue.put(("log", (msg, lvl))),
                on_progress=lambda st: self.event_queue.put(("progress", st)),
                low_resource_mode=bool(cfg["low_resource_mode"]),
                export_excel=bool(cfg["export_excel"]),
            )
            self.event_queue.put(("process_done", summary))
        except Exception as exc:
            logger.error("Process worker error: %s", exc, exc_info=True)
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    def _deps_worker(self) -> None:
        try:
            ok, summary = install_requirements(
                DEFAULT_REQS_PATH,
                on_line=lambda line: self.event_queue.put(("log", (line, "info"))),
            )
            self.event_queue.put(("deps_done", (ok, summary)))
        except Exception as exc:
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    def _net_test_worker(self, cfg: dict[str, object]) -> None:
        try:
            timeout = min(10.0, float(cfg.get("timeout", 8.0)))
            res = test_network_connection(
                timeout=timeout,
                on_result=lambda item: self.event_queue.put(("net_test_item", item)),
                on_progress=lambda payload: self.event_queue.put(("progress", payload)),
                stop_check=self._stop_event.is_set,
            )
            self.event_queue.put(("net_test_done", res))
        except Exception as exc:
            self.event_queue.put(("worker_error", str(exc)))
        finally:
            self.event_queue.put(("worker_finished", None))

    # ── Event Queue Loop ─────────────────────────────────────────────────────

    def _poll_events(self) -> None:
        if self._closed:
            return
        drained = 0
        try:
            while drained < 30:
                ev_type, payload = self.event_queue.get_nowait()
                self._handle_event(ev_type, payload)
                drained += 1
        except queue.Empty:
            pass

        if self._is_busy() and self._pause_event.is_set():
            idle_sec = int(time.monotonic() - self._last_progress_ts)
            if idle_sec >= 20 and idle_sec != self._last_heartbeat_sec:
                self._last_heartbeat_sec = idle_sec
                self.scrape_frame.update_heartbeat(idle_sec)

        if not self._closed:
            interval = 220 if self._low_resource_mode else 100
            self._poll_after_id = self.after(interval, self._poll_events)

    def _handle_event(self, ev_type: str, payload) -> None:
        if ev_type == "log":
            msg, lvl = payload
            self.scrape_frame.log(msg, lvl)

        elif ev_type == "progress":
            self._last_progress_ts = time.monotonic()
            self._last_heartbeat_sec = 0
            completed = int(payload.get("completed_tasks", 0))
            total = int(payload.get("total_tasks", 0))
            fetched = int(payload.get("fetched_ok", 0))
            cached = int(payload.get("skipped_cached", 0))
            errors = int(payload.get("failed", 0))
            eta = 0.0
            if completed > 0 and total > completed:
                elapsed = max(0.1, time.monotonic() - self._run_start_ts)
                eta = (elapsed / completed) * (total - completed)
            self.scrape_frame.update_progress(completed, total, fetched, cached, errors, eta)
            self.scrape_frame.update_speed(
                net_kbps=float(payload.get("net_kbps", 0.0)),
                pages_per_min=float(payload.get("pages_per_min", 0.0)),
                current_action=str(payload.get("current_action", "")),
            )
            last_err = str(payload.get("last_error") or "").strip()
            if last_err:
                self.scrape_frame.log(format_friendly_error(last_err, self.i18n), "warning")

        elif ev_type == "live_done":
            self.scrape_frame.log(
                self.i18n.t(
                    "log_live_done",
                    discovered_links=payload.get("discovered_links", 0),
                    fetched_ok=payload.get("fetched_ok", 0),
                    skipped_cached=payload.get("skipped_cached", 0),
                    failed=payload.get("failed", 0),
                ),
                "success",
            )

        elif ev_type == "probe_done":
            row_cnt, out_path = payload
            self.scrape_frame.log(
                self.i18n.t("log_probe_done", rows=row_cnt, path=out_path), "success"
            )

        elif ev_type == "wayback_done":
            cdx_res, fetch_res = payload
            self.scrape_frame.log(
                self.i18n.t(
                    "log_wayback_done",
                    cdx=cdx_res.get("inserted_new", 0),
                    fetched_ok=fetch_res.get("fetched_ok", 0),
                    skipped_dup_digest=fetch_res.get("skipped_dup_digest", 0),
                    failed=fetch_res.get("failed", 0),
                ),
                "success",
            )

        elif ev_type == "process_done":
            stats = payload.get("stats", {})
            dups = max(
                0,
                int(stats.get("pre_dedup_kept", 0)) - int(stats.get("post_dedup_kept", 0)),
            )
            self.scrape_frame.update_progress(
                1, 1, int(stats.get("post_dedup_kept", 0)), 0, 0, 0.0
            )
            self.scrape_frame.log(
                self.i18n.t(
                    "log_process_done",
                    raw_pages_read=stats.get("raw_pages_read", 0),
                    post_dedup_kept=stats.get("post_dedup_kept", 0),
                    dups=dups,
                ),
                "success",
            )

        elif ev_type == "deps_done":
            ok, summary = payload
            if ok:
                self.scrape_frame.log(self.i18n.t("deps_install_ok"), "success")
            else:
                self.scrape_frame.log(
                    self.i18n.t("deps_install_fail", err=summary), "error"
                )

        elif ev_type == "net_test_item":
            label = str(payload.get("label", payload.get("source", "")))
            if payload.get("ok"):
                self.scrape_frame.update_speed(
                    net_kbps=float(payload.get("kbps", 0.0)),
                    pages_per_min=0.0,
                    current_action=f"{label}: HTTP {payload.get('status_code') or 'OK'}",
                )
                self.scrape_frame.log(
                    self.i18n.t(
                        "net_item_ok",
                        label=label,
                        status=payload.get("status_code") or "?",
                        ms=payload.get("latency_ms", 0),
                        kbps=float(payload.get("kbps", 0.0)),
                    ),
                    "success",
                )
            else:
                friendly = format_friendly_error(str(payload.get("error", "")), self.i18n)
                self.scrape_frame.log(
                    self.i18n.t("net_item_fail", label=label, err=friendly),
                    "warning",
                )
        elif ev_type == "net_test_done":
            ok_count = int(payload.get("ok_count", 1 if payload.get("ok") else 0))
            total_count = int(payload.get("total_count", 1))
            avg_kbps = float(payload.get("avg_kbps", payload.get("kbps", 0.0)))
            avg_ms = int(payload.get("avg_latency_ms", payload.get("latency_ms", 0)))
            if ok_count > 0:
                self.scrape_frame.update_speed(
                    net_kbps=avg_kbps,
                    pages_per_min=0.0,
                    current_action=f"{ok_count}/{total_count}",
                )
                self.scrape_frame.log(
                    self.i18n.t(
                        "net_summary_ok",
                        ok_count=ok_count,
                        total_count=total_count,
                        ms=avg_ms,
                        kbps=avg_kbps,
                    ),
                    "success",
                )
            else:
                self.scrape_frame.log(
                    self.i18n.t("net_summary_fail", total_count=total_count),
                    "error",
                )
                self.scrape_frame.set_status("error", self.i18n.t("status_error"))

        elif ev_type == "worker_error":
            friendly = format_friendly_error(str(payload), self.i18n)
            self.scrape_frame.log(friendly, "error")
            self.scrape_frame.set_status("error", self.i18n.t("status_error"))

        elif ev_type == "worker_finished":
            self.sources_frame.set_busy(False)
            self.settings_frame.set_busy(False)
            self.scrape_frame.set_running_state(False)
            if self._stop_event.is_set():
                self.scrape_frame.set_status("stopped", self.i18n.t("status_stopped"))
            elif self.scrape_frame._status_state != "error":
                self.scrape_frame.set_status("complete", self.i18n.t("status_complete"))
            self._running_mode = None
            self._refresh_summaries()

    def _refresh_summaries(self) -> None:
        db_path = Path(self.settings_frame.get_db_path())
        out_dir = Path(self.settings_frame.get_output_dir())

        cache_stats = None
        ckpt_stats = None
        raw_counts: dict[str, int] = {}
        if db_path.exists():
            try:
                with RawCache(db_path) as cache:
                    cache_stats = cache.get_stats()
                    ckpt_stats = cache.get_checkpoint_summary("live")
                    raw_counts = cache.get_counts_by_bank_hint()
            except Exception:
                cache_stats = None

        clean_counts: dict[str, int] = {}
        cleaned_total = self.banks_frame.refresh_preview(out_dir)
        parquet_path = out_dir / "jobs_cleaned.parquet"
        if parquet_path.exists():
            try:
                df = pd.read_parquet(parquet_path, columns=["bank_id"])
                clean_counts = {str(k): int(v) for k, v in df["bank_id"].value_counts().items()}
                cleaned_total = len(df)
            except Exception:
                pass

        self.banks_frame.update_bank_counts(raw_counts, clean_counts)
        self.settings_frame.update_summary(cache_stats, cleaned_total, ckpt_stats)

    def _on_close(self) -> None:
        self._closed = True
        self._stop_event.set()
        self._pause_event.set()
        self._save_preferences()
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        self.destroy()

    def destroy(self) -> None:
        self._closed = True
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        super().destroy()
