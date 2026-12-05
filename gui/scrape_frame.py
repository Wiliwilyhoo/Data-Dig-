from __future__ import annotations

from datetime import datetime
from typing import Callable

import customtkinter as ctk

from gui.i18n import I18n

MAX_LOG_LINES = 800


class ScrapeFrame(ctk.CTkFrame):
    """
    Right-bottom panel: Start/Pause/Stop buttons, progress bar, 5-column stats row,
    live network/scraping speed + heartbeat bar, status dot, and bounded Consolas log.
    """

    def __init__(
        self,
        master,
        i18n: I18n,
        on_start: Callable[[], None],
        on_pause: Callable[[], None],
        on_stop: Callable[[], None],
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.i18n = i18n
        self.on_start = on_start
        self.on_pause = on_pause
        self.on_stop = on_stop

        self._is_running = False
        self._is_paused = False
        self._running_mode_label = ""
        self._status_state = "idle"
        self._stat_title_labels: dict[str, ctk.CTkLabel] = {}
        self._stat_value_labels: dict[str, ctk.CTkLabel] = {}
        self._last_kbps: float = 0.0
        self._last_ppm: float = 0.0
        self._last_action: str = ""

        self._build_ui()
        self.apply_language(self.i18n)

    def _build_ui(self) -> None:
        self.title_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=18, weight="bold"),
            anchor="w",
        )
        self.title_label.pack(fill="x", padx=15, pady=(10, 5))

        ctk.CTkFrame(self, height=2, fg_color=("gray70", "gray30")).pack(
            fill="x", padx=15, pady=(0, 8)
        )

        # ── Control Buttons ──────────────────────────────────────────────────
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=15, pady=(0, 8))

        self.start_btn = ctk.CTkButton(
            btn_frame,
            text="",
            command=self._handle_start,
            font=ctk.CTkFont(size=14, weight="bold"),
            height=40,
            fg_color=("#27ae60", "#1e8449"),
            hover_color=("#219a52", "#196f3d"),
        )
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))

        self.pause_btn = ctk.CTkButton(
            btn_frame,
            text="",
            command=self._handle_pause,
            font=ctk.CTkFont(size=13),
            height=40,
            fg_color=("#f39c12", "#d68910"),
            hover_color=("#d4ac0d", "#b7950b"),
            state="disabled",
        )
        self.pause_btn.pack(side="left", expand=True, fill="x", padx=(4, 4))

        self.stop_btn = ctk.CTkButton(
            btn_frame,
            text="",
            command=self._handle_stop,
            font=ctk.CTkFont(size=13),
            height=40,
            fg_color=("#e74c3c", "#c0392b"),
            hover_color=("#cb4335", "#a93226"),
            state="disabled",
        )
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(4, 0))

        # ── Progress Bar ─────────────────────────────────────────────────────
        progress_frame = ctk.CTkFrame(self, fg_color="transparent")
        progress_frame.pack(fill="x", padx=15, pady=(0, 4))

        self.progress_bar = ctk.CTkProgressBar(
            progress_frame,
            height=16,
            corner_radius=8,
            progress_color=("#1f6aa5", "#1f6aa5"),
        )
        self.progress_bar.pack(fill="x", pady=(0, 2))
        self.progress_bar.set(0)

        self.progress_label = ctk.CTkLabel(
            progress_frame,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.progress_label.pack(fill="x")

        # ── Stats Row ────────────────────────────────────────────────────────
        stats_frame = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        stats_frame.pack(fill="x", padx=15, pady=(4, 4))
        stats_frame.grid_columnconfigure((0, 1, 2, 3, 4), weight=1)

        self._create_stat(stats_frame, "tasks", "0 / 0", 0)
        self._create_stat(stats_frame, "fetched", "0", 1)
        self._create_stat(stats_frame, "cached", "0", 2)
        self._create_stat(stats_frame, "errors", "0", 3)
        self._create_stat(stats_frame, "eta", "--:--", 4)

        # ── Live Speed & Heartbeat Bar ───────────────────────────────────────
        speed_frame = ctk.CTkFrame(self, fg_color=("gray92", "gray15"), corner_radius=6)
        speed_frame.pack(fill="x", padx=15, pady=(0, 5))

        self.speed_net_lbl = ctk.CTkLabel(
            speed_frame,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray35", "gray70"),
        )
        self.speed_net_lbl.pack(side="left", padx=(10, 14), pady=4)

        self.speed_rate_lbl = ctk.CTkLabel(
            speed_frame,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray35", "gray70"),
        )
        self.speed_rate_lbl.pack(side="left", padx=(0, 14), pady=4)

        self.speed_action_lbl = ctk.CTkLabel(
            speed_frame,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray45", "gray60"),
            anchor="e",
        )
        self.speed_action_lbl.pack(side="right", fill="x", expand=True, padx=(0, 10), pady=4)

        # ── Status Indicator ─────────────────────────────────────────────────
        self.status_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.status_frame.pack(fill="x", padx=15, pady=(0, 4))

        self.status_dot = ctk.CTkLabel(
            self.status_frame, text="⚪", font=ctk.CTkFont(size=14), width=20
        )
        self.status_dot.pack(side="left")

        self.status_text = ctk.CTkLabel(
            self.status_frame,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=("gray50", "gray60"),
            anchor="w",
        )
        self.status_text.pack(side="left", padx=(4, 0), fill="x", expand=True)

        # ── Log Area ─────────────────────────────────────────────────────────
        log_header = ctk.CTkFrame(self, fg_color="transparent")
        log_header.pack(fill="x", padx=15, pady=(4, 2))

        self.log_label = ctk.CTkLabel(
            log_header, text="", font=ctk.CTkFont(size=14, weight="bold"), anchor="w"
        )
        self.log_label.pack(side="left")

        self.clear_log_btn = ctk.CTkButton(
            log_header,
            text="",
            command=self.clear_log,
            width=90,
            height=24,
            font=ctk.CTkFont(size=11),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        )
        self.clear_log_btn.pack(side="right")

        self.log_box = ctk.CTkTextbox(
            self,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=("gray95", "gray10"),
            text_color=("gray20", "gray80"),
            corner_radius=8,
            wrap="word",
            state="disabled",
        )
        self.log_box.pack(fill="both", expand=True, padx=15, pady=(0, 10))

    def _create_stat(self, parent, key: str, value: str, col: int) -> None:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=0, column=col, padx=6, pady=6, sticky="nsew")

        title_lbl = ctk.CTkLabel(
            frame, text="", font=ctk.CTkFont(size=10), text_color=("gray50", "gray55")
        )
        title_lbl.pack()
        val_lbl = ctk.CTkLabel(frame, text=value, font=ctk.CTkFont(size=15, weight="bold"))
        val_lbl.pack()

        self._stat_title_labels[key] = title_lbl
        self._stat_value_labels[key] = val_lbl

    def _handle_start(self) -> None:
        if self.on_start:
            self.on_start()

    def _handle_pause(self) -> None:
        if self.on_pause:
            self.on_pause()

    def _handle_stop(self) -> None:
        if self.on_stop:
            self.on_stop()

    def apply_language(self, i18n: I18n) -> None:
        self.i18n = i18n
        self.title_label.configure(text=i18n.t("scrape_title"))
        self.log_label.configure(text=i18n.t("log_title"))
        self.clear_log_btn.configure(text=i18n.t("btn_clear_log"))
        self.stop_btn.configure(text=i18n.t("btn_stop"))

        for key, lbl in self._stat_title_labels.items():
            lbl.configure(text=i18n.t(f"stat_{key}"))

        if self._is_running:
            self.start_btn.configure(text=i18n.t("btn_running"))
            self.pause_btn.configure(
                text=i18n.t("btn_resume") if self._is_paused else i18n.t("btn_pause")
            )
        else:
            self.start_btn.configure(text=i18n.t("btn_start"))
            self.pause_btn.configure(text=i18n.t("btn_pause"))

        if self._status_state == "idle":
            self.progress_label.configure(text=i18n.t("ready_label"))
            self.status_text.configure(text=i18n.t("status_idle"))

        self.update_speed(self._last_kbps, self._last_ppm, self._last_action)

    def set_running_state(self, running: bool, mode_label: str = "") -> None:
        self._is_running = running
        self._is_paused = False
        self._running_mode_label = mode_label

        if running:
            self.start_btn.configure(state="disabled", text=self.i18n.t("btn_running"))
            self.pause_btn.configure(state="normal", text=self.i18n.t("btn_pause"))
            self.stop_btn.configure(state="normal")
            self.set_status("active", self.i18n.t("status_running", mode=mode_label))
        else:
            self.start_btn.configure(state="normal", text=self.i18n.t("btn_start"))
            self.pause_btn.configure(state="disabled", text=self.i18n.t("btn_pause"))
            self.stop_btn.configure(state="disabled")

    def set_paused(self, paused: bool) -> None:
        self._is_paused = paused
        if paused:
            self.pause_btn.configure(text=self.i18n.t("btn_resume"))
            self.set_status("paused", self.i18n.t("status_paused"))
        else:
            self.pause_btn.configure(text=self.i18n.t("btn_pause"))
            self.set_status("active", self.i18n.t("status_resumed"))

    def set_status(self, state: str, text: str) -> None:
        self._status_state = state
        dots = {
            "active": "🟢",
            "paused": "🟡",
            "stopped": "🔴",
            "idle": "⚪",
            "complete": "✅",
            "error": "🔴",
        }
        self.status_dot.configure(text=dots.get(state, "⚪"))
        self.status_text.configure(text=text)

    def update_speed(
        self, net_kbps: float = 0.0, pages_per_min: float = 0.0, current_action: str = ""
    ) -> None:
        self._last_kbps = net_kbps
        self._last_ppm = pages_per_min
        self._last_action = current_action
        self.speed_net_lbl.configure(text=self.i18n.t("speed_net", kbps=net_kbps))
        self.speed_rate_lbl.configure(text=self.i18n.t("speed_rate", ppm=pages_per_min))
        act_text = current_action if current_action else self.i18n.t("speed_action_idle")
        if len(act_text) > 42:
            act_text = act_text[:39] + "..."
        self.speed_action_lbl.configure(text=act_text)

    def update_heartbeat(self, idle_seconds: float) -> None:
        self.speed_action_lbl.configure(
            text=self.i18n.t("heartbeat_waiting", sec=int(idle_seconds))
        )

    def update_progress(
        self,
        completed: int,
        total: int,
        fetched: int,
        cached: int,
        errors: int,
        eta_seconds: float = 0.0,
    ) -> None:
        if total > 0:
            self.progress_bar.set(min(1.0, completed / total))
            pct = min(100.0, completed / total * 100.0)
            self.progress_label.configure(
                text=self.i18n.t("progress_label", done=completed, total=total, pct=pct)
            )
        else:
            self.progress_bar.set(0)
            self.progress_label.configure(text=self.i18n.t("ready_label"))

        self._stat_value_labels["tasks"].configure(text=f"{completed} / {total}")
        self._stat_value_labels["fetched"].configure(text=f"{fetched:,}")
        self._stat_value_labels["cached"].configure(text=f"{cached:,}")
        self._stat_value_labels["errors"].configure(text=f"{errors:,}")

        if eta_seconds > 0:
            mins = int(eta_seconds // 60)
            secs = int(eta_seconds % 60)
            self._stat_value_labels["eta"].configure(
                text=f"{mins}m {secs:02d}s" if mins > 0 else f"{secs}s"
            )
        else:
            self._stat_value_labels["eta"].configure(text="--:--")

    def log(self, message: str, level: str = "info") -> None:
        self.log_box.configure(state="normal")
        timestamp = datetime.now().strftime("%H:%M:%S")
        prefix_map = {
            "info": "ℹ",
            "success": "✅",
            "warning": "⚠",
            "error": "❌",
        }
        prefix = prefix_map.get(level, "ℹ")
        self.log_box.insert("end", f"[{timestamp}] {prefix} {message}\n")

        # Keep memory bounded on weak machines
        try:
            line_count = int(self.log_box.index("end-1c").split(".")[0])
            if line_count > MAX_LOG_LINES:
                drop_to = line_count - MAX_LOG_LINES + 1
                self.log_box.delete("1.0", f"{drop_to}.0")
        except Exception:
            pass

        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
