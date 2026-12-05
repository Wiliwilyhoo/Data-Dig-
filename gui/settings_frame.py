from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

import customtkinter as ctk

from gui.i18n import I18n
from gui.tooltip import HoverTooltip, attach_tooltip

PRESET_KEYS = ("fast", "normal", "conservative")
UI_SCALES = ("85%", "100%", "115%", "125%")

PACING_PRESETS: dict[str, dict[str, float | int]] = {
    "fast": {"min_delay": 0.5, "max_delay": 1.2, "timeout": 20, "max_retries": 2},
    "normal": {"min_delay": 1.0, "max_delay": 2.0, "timeout": 25, "max_retries": 3},
    "conservative": {"min_delay": 2.5, "max_delay": 5.0, "timeout": 40, "max_retries": 4},
}


class SettingsFrame(ctk.CTkFrame):
    """
    Left-sidebar bottom panel exposing all scraping, Wayback, offline processing,
    stability/low-resource mode, UI scaling, portable paths, and checkpoint controls.
    """

    def __init__(
        self,
        master,
        i18n: I18n,
        root_dir: Path,
        default_db_rel: str = "storage/raw_cache.sqlite",
        default_output_rel: str = "output",
        on_low_resource_change: Optional[Callable[[bool], None]] = None,
        on_scale_change: Optional[Callable[[float], None]] = None,
        on_reset_checkpoint: Optional[Callable[[], None]] = None,
        on_clear_cache: Optional[Callable[[], None]] = None,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.i18n = i18n
        self.root_dir = Path(root_dir)
        self.default_db_rel = default_db_rel
        self.default_output_rel = default_output_rel
        self.on_low_resource_change = on_low_resource_change
        self.on_scale_change = on_scale_change
        self.on_reset_checkpoint = on_reset_checkpoint
        self.on_clear_cache = on_clear_cache

        self._preset_key = "normal"
        self._scale_str = "100%"
        self._last_cache_stats: Optional[dict] = None
        self._last_cleaned_count: int = 0
        self._last_ckpt_stats: Optional[dict] = None
        self._tooltips: list[HoverTooltip] = []

        self._build_ui()
        self._attach_tooltips()
        self._sync_browser_controls()
        self.apply_language(self.i18n)

    def _build_ui(self) -> None:
        # ── Title ────────────────────────────────────────────────────────────
        self.title_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=18, weight="bold"), anchor="w"
        )
        self.title_label.pack(fill="x", padx=15, pady=(12, 4))

        ctk.CTkFrame(self, height=2, fg_color=("gray70", "gray30")).pack(
            fill="x", padx=15, pady=(0, 8)
        )

        # ── Stability / Low-Resource Mode + UI Scale ─────────────────────────
        self.low_resource_var = ctk.BooleanVar(value=False)
        self.low_resource_switch = ctk.CTkSwitch(
            self,
            text="",
            variable=self.low_resource_var,
            command=self._handle_low_resource_toggle,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.low_resource_switch.pack(anchor="w", padx=15, pady=(2, 2))

        self.low_resource_hint_lbl = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=10),
            text_color=("gray50", "gray60"),
            anchor="w",
            justify="left",
            wraplength=275,
        )
        self.low_resource_hint_lbl.pack(fill="x", padx=15, pady=(0, 8))

        self.ui_scale_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=12), anchor="w"
        )
        self.ui_scale_label.pack(fill="x", padx=15, pady=(0, 2))

        self.scale_var = ctk.StringVar(value=self._scale_str)
        self.scale_menu = ctk.CTkSegmentedButton(
            self,
            values=list(UI_SCALES),
            variable=self.scale_var,
            command=self._handle_scale_selected,
            font=ctk.CTkFont(size=11),
        )
        self.scale_menu.pack(fill="x", padx=15, pady=(0, 8))

        # ── Pacing Preset ────────────────────────────────────────────────────
        self.preset_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.preset_label.pack(fill="x", padx=15, pady=(2, 2))

        self.preset_var = ctk.StringVar(value=self.i18n.t("preset_normal"))
        self.preset_menu = ctk.CTkSegmentedButton(
            self,
            values=[self.i18n.t(f"preset_{k}") for k in PRESET_KEYS],
            variable=self.preset_var,
            command=self._on_preset_changed,
            font=ctk.CTkFont(size=11),
        )
        self.preset_menu.pack(fill="x", padx=15, pady=(0, 8))

        # ── Delay Sliders ────────────────────────────────────────────────────
        self.delay_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.delay_label.pack(fill="x", padx=15, pady=(2, 2))

        min_frame = ctk.CTkFrame(self, fg_color="transparent")
        min_frame.pack(fill="x", padx=15)
        self.min_delay_title = ctk.CTkLabel(
            min_frame, text="", font=ctk.CTkFont(size=11), width=60, anchor="w"
        )
        self.min_delay_title.pack(side="left")
        self.min_delay_var = ctk.DoubleVar(value=1.0)
        self.min_delay_slider = ctk.CTkSlider(
            min_frame,
            from_=0.5,
            to=15.0,
            number_of_steps=29,
            variable=self.min_delay_var,
            command=self._on_delay_slider_changed,
        )
        self.min_delay_slider.pack(side="left", expand=True, fill="x", padx=4)
        self.min_delay_val_label = ctk.CTkLabel(
            min_frame, text="1.0s", font=ctk.CTkFont(size=11), width=36
        )
        self.min_delay_val_label.pack(side="left")

        max_frame = ctk.CTkFrame(self, fg_color="transparent")
        max_frame.pack(fill="x", padx=15)
        self.max_delay_title = ctk.CTkLabel(
            max_frame, text="", font=ctk.CTkFont(size=11), width=60, anchor="w"
        )
        self.max_delay_title.pack(side="left")
        self.max_delay_var = ctk.DoubleVar(value=2.0)
        self.max_delay_slider = ctk.CTkSlider(
            max_frame,
            from_=0.5,
            to=30.0,
            number_of_steps=59,
            variable=self.max_delay_var,
            command=self._on_delay_slider_changed,
        )
        self.max_delay_slider.pack(side="left", expand=True, fill="x", padx=4)
        self.max_delay_val_label = ctk.CTkLabel(
            max_frame, text="2.0s", font=ctk.CTkFont(size=11), width=36
        )
        self.max_delay_val_label.pack(side="left")

        # ── Network & Retries ────────────────────────────────────────────────
        self.network_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.network_label.pack(fill="x", padx=15, pady=(8, 2))

        net_row = ctk.CTkFrame(self, fg_color="transparent")
        net_row.pack(fill="x", padx=15)
        self.timeout_title = ctk.CTkLabel(
            net_row, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.timeout_title.pack(side="left")
        self.timeout_var = ctk.StringVar(value="25")
        ctk.CTkEntry(
            net_row, textvariable=self.timeout_var, width=48, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=(4, 10))

        self.retries_title = ctk.CTkLabel(
            net_row, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.retries_title.pack(side="left")
        self.retries_var = ctk.StringVar(value="3")
        ctk.CTkEntry(
            net_row, textvariable=self.retries_var, width=42, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=4)

        # ── Live Scrape Limits & Browser ─────────────────────────────────────
        self._add_sep()
        self.live_limits_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.live_limits_label.pack(fill="x", padx=15, pady=(0, 3))

        self.max_per_bank_var = ctk.StringVar(value="40")
        self.max_per_bank_lbl = self._add_labeled_entry(self.max_per_bank_var)

        self.max_pages_var = ctk.StringVar(value="2")
        self.max_pages_lbl = self._add_labeled_entry(self.max_pages_var)

        self.use_browser_var = ctk.BooleanVar(value=False)
        self.use_browser_cb = ctk.CTkCheckBox(
            self,
            text="",
            variable=self.use_browser_var,
            command=self._sync_browser_controls,
            font=ctk.CTkFont(size=11),
            checkbox_width=18,
            checkbox_height=18,
        )
        self.use_browser_cb.pack(anchor="w", padx=15, pady=(4, 2))

        self.headless_var = ctk.BooleanVar(value=False)
        self.headless_cb = ctk.CTkCheckBox(
            self, text="", variable=self.headless_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.headless_cb.pack(anchor="w", padx=15, pady=2)

        # ── Wayback Machine Settings ─────────────────────────────────────────
        self._add_sep()
        self.wb_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.wb_label.pack(fill="x", padx=15, pady=(0, 3))

        wb_yr_row = ctk.CTkFrame(self, fg_color="transparent")
        wb_yr_row.pack(fill="x", padx=15, pady=2)
        self.wb_year_lbl = ctk.CTkLabel(
            wb_yr_row, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.wb_year_lbl.pack(side="left")
        self.wb_from_var = ctk.StringVar(value="2019")
        ctk.CTkEntry(
            wb_yr_row, textvariable=self.wb_from_var, width=52, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=4)
        ctk.CTkLabel(wb_yr_row, text="–", font=ctk.CTkFont(size=11)).pack(side="left")
        self.wb_to_var = ctk.StringVar(value="2026")
        ctk.CTkEntry(
            wb_yr_row, textvariable=self.wb_to_var, width=52, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=4)

        self.wb_cdx_limit_var = ctk.StringVar(value="2000")
        self.wb_cdx_limit_lbl = self._add_labeled_entry(self.wb_cdx_limit_var)

        self.wb_max_pages_var = ctk.StringVar(value="300")
        self.wb_max_pages_lbl = self._add_labeled_entry(self.wb_max_pages_var)

        self.wb_probe_limit_var = ctk.StringVar(value="500")
        self.wb_probe_limit_lbl = self._add_labeled_entry(self.wb_probe_limit_var)

        self.wb_max_429_var = ctk.StringVar(value="3")
        self.wb_max_429_lbl = self._add_labeled_entry(self.wb_max_429_var)

        self.wb_include_boards_var = ctk.BooleanVar(value=True)
        self.wb_boards_cb = ctk.CTkCheckBox(
            self, text="", variable=self.wb_include_boards_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.wb_boards_cb.pack(anchor="w", padx=15, pady=(3, 1))

        self.wb_include_portals_var = ctk.BooleanVar(value=True)
        self.wb_portals_cb = ctk.CTkCheckBox(
            self, text="", variable=self.wb_include_portals_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.wb_portals_cb.pack(anchor="w", padx=15, pady=1)

        self.wb_fetch_only_var = ctk.BooleanVar(value=False)
        self.wb_fetch_only_cb = ctk.CTkCheckBox(
            self, text="", variable=self.wb_fetch_only_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.wb_fetch_only_cb.pack(anchor="w", padx=15, pady=1)

        # ── Processing & Deduplication Settings ──────────────────────────────
        self._add_sep()
        self.proc_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.proc_label.pack(fill="x", padx=15, pady=(0, 3))

        proc_yr_row = ctk.CTkFrame(self, fg_color="transparent")
        proc_yr_row.pack(fill="x", padx=15, pady=2)
        self.proc_year_lbl = ctk.CTkLabel(
            proc_yr_row, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.proc_year_lbl.pack(side="left")
        self.proc_min_year_var = ctk.StringVar(value="2019")
        ctk.CTkEntry(
            proc_yr_row, textvariable=self.proc_min_year_var, width=52, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=4)
        ctk.CTkLabel(proc_yr_row, text="–", font=ctk.CTkFont(size=11)).pack(side="left")
        self.proc_max_year_var = ctk.StringVar(value="2026")
        ctk.CTkEntry(
            proc_yr_row, textvariable=self.proc_max_year_var, width=52, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="left", padx=4)

        self.keep_non_it_var = ctk.BooleanVar(value=False)
        self.keep_non_it_cb = ctk.CTkCheckBox(
            self, text="", variable=self.keep_non_it_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.keep_non_it_cb.pack(anchor="w", padx=15, pady=(3, 1))

        self.export_excel_var = ctk.BooleanVar(value=True)
        self.export_excel_cb = ctk.CTkCheckBox(
            self, text="", variable=self.export_excel_var, font=ctk.CTkFont(size=11),
            checkbox_width=18, checkbox_height=18,
        )
        self.export_excel_cb.pack(anchor="w", padx=15, pady=(1, 4))

        self.jaccard_title_lbl = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.jaccard_title_lbl.pack(fill="x", padx=15)
        jac_row = ctk.CTkFrame(self, fg_color="transparent")
        jac_row.pack(fill="x", padx=15)
        self.jaccard_var = ctk.DoubleVar(value=0.80)
        ctk.CTkSlider(
            jac_row,
            from_=0.50,
            to=0.95,
            number_of_steps=45,
            variable=self.jaccard_var,
            command=self._on_dedup_slider_changed,
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))
        self.jaccard_val_lbl = ctk.CTkLabel(
            jac_row, text="0.80", font=ctk.CTkFont(size=11), width=34
        )
        self.jaccard_val_lbl.pack(side="left")

        self.title_body_lbl = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.title_body_lbl.pack(fill="x", padx=15, pady=(4, 0))
        tb_row = ctk.CTkFrame(self, fg_color="transparent")
        tb_row.pack(fill="x", padx=15)
        self.title_body_var = ctk.DoubleVar(value=0.65)
        ctk.CTkSlider(
            tb_row,
            from_=0.40,
            to=0.90,
            number_of_steps=50,
            variable=self.title_body_var,
            command=self._on_dedup_slider_changed,
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))
        self.title_body_val_lbl = ctk.CTkLabel(
            tb_row, text="0.65", font=ctk.CTkFont(size=11), width=34
        )
        self.title_body_val_lbl.pack(side="left")

        # ── Portable Paths & Checkpoints ─────────────────────────────────────
        self._add_sep()
        self.paths_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.paths_label.pack(fill="x", padx=15, pady=(0, 3))

        self.db_path_lbl = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.db_path_lbl.pack(fill="x", padx=15)
        db_row = ctk.CTkFrame(self, fg_color="transparent")
        db_row.pack(fill="x", padx=15, pady=(1, 4))
        self.db_path_var = ctk.StringVar(value=self.default_db_rel)
        ctk.CTkEntry(
            db_row, textvariable=self.db_path_var, font=ctk.CTkFont(size=10), height=26
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(
            db_row,
            text="📁",
            command=self._browse_db,
            width=32,
            height=26,
            font=ctk.CTkFont(size=13),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        ).pack(side="left")

        self.output_dir_lbl = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), anchor="w"
        )
        self.output_dir_lbl.pack(fill="x", padx=15)
        out_row = ctk.CTkFrame(self, fg_color="transparent")
        out_row.pack(fill="x", padx=15, pady=(1, 4))
        self.output_dir_var = ctk.StringVar(value=self.default_output_rel)
        ctk.CTkEntry(
            out_row, textvariable=self.output_dir_var, font=ctk.CTkFont(size=10), height=26
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(
            out_row,
            text="📁",
            command=self._browse_output,
            width=32,
            height=26,
            font=ctk.CTkFont(size=13),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        ).pack(side="left", padx=(0, 3))
        ctk.CTkButton(
            out_row,
            text="↗",
            command=self._open_output_folder,
            width=30,
            height=26,
            font=ctk.CTkFont(size=13),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        ).pack(side="left")

        self.reset_paths_btn = ctk.CTkButton(
            self,
            text="",
            command=self._reset_default_paths,
            font=ctk.CTkFont(size=10),
            height=24,
            fg_color=("gray55", "gray26"),
            hover_color=("gray45", "gray36"),
        )
        self.reset_paths_btn.pack(fill="x", padx=15, pady=(0, 6))

        # ── Checkpoint & Cache Reset ─────────────────────────────────────────
        self._add_sep()
        self.ckpt_section_lbl = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.ckpt_section_lbl.pack(fill="x", padx=15, pady=(0, 4))

        self.reset_ckpt_btn = ctk.CTkButton(
            self,
            text="",
            command=self._trigger_reset_checkpoint,
            font=ctk.CTkFont(size=11),
            height=28,
            fg_color=("#d68910", "#b9770e"),
            hover_color=("#b7950b", "#9a630a"),
        )
        self.reset_ckpt_btn.pack(fill="x", padx=15, pady=(0, 4))

        self.clear_cache_btn = ctk.CTkButton(
            self,
            text="",
            command=self._trigger_clear_cache,
            font=ctk.CTkFont(size=11),
            height=28,
            fg_color=("#e74c3c", "#a93226"),
            hover_color=("#cb4335", "#922b21"),
        )
        self.clear_cache_btn.pack(fill="x", padx=15, pady=(0, 6))

        self.summary_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=10),
            text_color=("gray50", "gray60"),
            anchor="w",
            justify="left",
            wraplength=275,
        )
        self.summary_label.pack(fill="x", padx=15, pady=(4, 15))

    def _add_sep(self) -> None:
        ctk.CTkFrame(self, height=1, fg_color=("gray80", "gray25")).pack(
            fill="x", padx=15, pady=8
        )

    def _add_labeled_entry(self, var: ctk.StringVar, width: int = 62) -> ctk.CTkLabel:
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=15, pady=2)
        lbl = ctk.CTkLabel(row, text="", font=ctk.CTkFont(size=11), anchor="w")
        lbl.pack(side="left", expand=True, fill="x")
        ctk.CTkEntry(
            row, textvariable=var, width=width, height=26, font=ctk.CTkFont(size=11)
        ).pack(side="right")
        return lbl

    def _attach_tooltips(self) -> None:
        bindings: list[tuple[object, str]] = [
            (self.low_resource_switch, "tip_low_resource"),
            (self.preset_label, "tip_delay"),
            (self.delay_label, "tip_delay"),
            (self.network_label, "tip_network"),
            (self.timeout_title, "tip_network"),
            (self.retries_title, "tip_network"),
            (self.live_limits_label, "tip_live_limits"),
            (self.max_per_bank_lbl, "tip_live_limits"),
            (self.max_pages_lbl, "tip_live_limits"),
            (self.use_browser_cb, "tip_use_browser"),
            (self.headless_cb, "tip_headless"),
            (self.wb_label, "tip_wayback_cdx"),
            (self.wb_cdx_limit_lbl, "tip_wayback_cdx"),
            (self.wb_probe_limit_lbl, "tip_wayback_cdx"),
            (self.wb_max_429_lbl, "tip_wb_429"),
            (self.wb_fetch_only_cb, "tip_wb_fetch_only"),
            (self.keep_non_it_cb, "tip_keep_non_it"),
            (self.export_excel_cb, "tip_export_excel"),
            (self.jaccard_title_lbl, "tip_jaccard"),
            (self.title_body_lbl, "tip_title_body"),
            (self.reset_ckpt_btn, "tip_reset_ckpt"),
            (self.clear_cache_btn, "tip_clear_cache"),
        ]
        for widget, key in bindings:
            self._tooltips.append(
                attach_tooltip(widget, lambda k=key: self.i18n.t(k))
            )

    def _sync_browser_controls(self) -> None:
        if self.use_browser_var.get():
            self.headless_cb.configure(state="normal")
        else:
            self.headless_var.set(False)
            self.headless_cb.configure(state="disabled")

    def _handle_low_resource_toggle(self) -> None:
        enabled = bool(self.low_resource_var.get())
        if enabled:
            self._on_preset_changed(self.i18n.t("preset_conservative"))
            self.preset_menu.set(self.i18n.t("preset_conservative"))
            self.use_browser_var.set(False)
        self._sync_browser_controls()
        if self.on_low_resource_change:
            self.on_low_resource_change(enabled)

    def _handle_scale_selected(self, val: str) -> None:
        self._scale_str = val
        if self.on_scale_change:
            try:
                self.on_scale_change(float(val.rstrip("%")) / 100.0)
            except ValueError:
                pass

    def _on_preset_changed(self, display_name: str) -> None:
        matched_key = "normal"
        for k in PRESET_KEYS:
            if display_name == self.i18n.t(f"preset_{k}"):
                matched_key = k
                break
        self._preset_key = matched_key
        preset = PACING_PRESETS[matched_key]
        self.min_delay_var.set(float(preset["min_delay"]))
        self.max_delay_var.set(float(preset["max_delay"]))
        self.timeout_var.set(str(preset["timeout"]))
        self.retries_var.set(str(preset["max_retries"]))
        self._on_delay_slider_changed()

    def _on_delay_slider_changed(self, _value=None) -> None:
        min_val = round(self.min_delay_var.get() * 2) / 2
        max_val = round(self.max_delay_var.get() * 2) / 2
        self.min_delay_var.set(min_val)
        if min_val > max_val:
            max_val = min_val
        self.max_delay_var.set(max_val)
        self.min_delay_val_label.configure(text=f"{min_val:.1f}s")
        self.max_delay_val_label.configure(text=f"{max_val:.1f}s")

    def _on_dedup_slider_changed(self, _value=None) -> None:
        jac = round(self.jaccard_var.get(), 2)
        tb = round(self.title_body_var.get(), 2)
        self.jaccard_var.set(jac)
        self.title_body_var.set(tb)
        self.jaccard_val_lbl.configure(text=f"{jac:.2f}")
        self.title_body_val_lbl.configure(text=f"{tb:.2f}")

    def _to_portable_path(self, chosen: str) -> str:
        p = Path(chosen).resolve()
        try:
            return str(p.relative_to(self.root_dir.resolve())).replace("\\", "/")
        except ValueError:
            return str(p)

    def resolve_path(self, raw_path: str) -> Path:
        p = Path(raw_path.strip())
        if p.is_absolute():
            return p
        return (self.root_dir / p).resolve()

    def _reset_default_paths(self) -> None:
        self.db_path_var.set(self.default_db_rel)
        self.output_dir_var.set(self.default_output_rel)

    def _browse_db(self) -> None:
        from tkinter import filedialog

        current = self.resolve_path(self.db_path_var.get() or self.default_db_rel)
        chosen = filedialog.asksaveasfilename(
            title=self.i18n.t("dialog_select_db"),
            initialdir=str(current.parent),
            initialfile=current.name,
            defaultextension=".sqlite",
            filetypes=[("SQLite DB", "*.sqlite *.db"), ("All Files", "*.*")],
        )
        if chosen:
            self.db_path_var.set(self._to_portable_path(chosen))

    def _browse_output(self) -> None:
        from tkinter import filedialog

        current = self.resolve_path(self.output_dir_var.get() or self.default_output_rel)
        folder = filedialog.askdirectory(
            title=self.i18n.t("dialog_select_out"),
            initialdir=str(current),
        )
        if folder:
            self.output_dir_var.set(self._to_portable_path(folder))

    def _open_output_folder(self) -> None:
        out_dir = Path(self.get_output_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(out_dir))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(out_dir)])
            else:
                subprocess.Popen(["xdg-open", str(out_dir)])
        except Exception:
            pass

    def _trigger_reset_checkpoint(self) -> None:
        if self.on_reset_checkpoint:
            self.on_reset_checkpoint()

    def _trigger_clear_cache(self) -> None:
        if self.on_clear_cache:
            self.on_clear_cache()

    @staticmethod
    def _safe_int(val: str, default: int, minimum: int = 0) -> int:
        try:
            return max(minimum, int(val))
        except (ValueError, TypeError):
            return default

    def update_wraplength(self, sidebar_width: int) -> None:
        wl = max(190, sidebar_width - 55)
        self.low_resource_hint_lbl.configure(wraplength=wl)
        self.summary_label.configure(wraplength=wl)

    def set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.reset_ckpt_btn.configure(state=state)
        self.clear_cache_btn.configure(state=state)

    def apply_language(self, i18n: I18n) -> None:
        self.i18n = i18n
        self.title_label.configure(text=i18n.t("settings_title"))
        self.low_resource_switch.configure(text=f"{i18n.t('cb_low_resource')} ⓘ")
        self.low_resource_hint_lbl.configure(text=i18n.t("low_resource_hint"))
        self.ui_scale_label.configure(text=i18n.t("ui_scale_label"))

        self.preset_label.configure(text=i18n.t("preset_label"))
        preset_labels = [i18n.t(f"preset_{k}") for k in PRESET_KEYS]
        self.preset_menu.configure(values=preset_labels)
        self.preset_menu.set(i18n.t(f"preset_{self._preset_key}"))

        self.delay_label.configure(text=f"{i18n.t('delay_label')} ⓘ")
        self.min_delay_title.configure(text=i18n.t("min_label"))
        self.max_delay_title.configure(text=i18n.t("max_label"))
        self.network_label.configure(text=f"{i18n.t('network_label')} ⓘ")
        self.timeout_title.configure(text=i18n.t("timeout_label"))
        self.retries_title.configure(text=i18n.t("retries_label"))

        self.live_limits_label.configure(text=i18n.t("live_limits_label"))
        self.max_per_bank_lbl.configure(text=i18n.t("max_per_bank_label"))
        self.max_pages_lbl.configure(text=i18n.t("max_pages_label"))
        self.use_browser_cb.configure(text=f"{i18n.t('cb_use_browser')} ⓘ")
        self.headless_cb.configure(text=f"{i18n.t('cb_headless')} ⓘ")

        self.wb_label.configure(text=f"{i18n.t('wb_section_label')} ⓘ")
        self.wb_year_lbl.configure(text=i18n.t("wb_year_range_label"))
        self.wb_cdx_limit_lbl.configure(text=i18n.t("wb_cdx_limit_label"))
        self.wb_max_pages_lbl.configure(text=i18n.t("wb_max_pages_label"))
        self.wb_probe_limit_lbl.configure(text=i18n.t("wb_probe_limit_label"))
        self.wb_max_429_lbl.configure(text=f"{i18n.t('wb_max_429_label')} ⓘ")
        self.wb_boards_cb.configure(text=i18n.t("cb_wb_boards"))
        self.wb_portals_cb.configure(text=i18n.t("cb_wb_portals"))
        self.wb_fetch_only_cb.configure(text=f"{i18n.t('cb_wb_fetch_only')} ⓘ")

        self.proc_label.configure(text=i18n.t("proc_section_label"))
        self.proc_year_lbl.configure(text=i18n.t("proc_year_range_label"))
        self.keep_non_it_cb.configure(text=f"{i18n.t('cb_keep_non_it')} ⓘ")
        self.export_excel_cb.configure(text=f"{i18n.t('cb_export_excel')} ⓘ")
        self.jaccard_title_lbl.configure(text=f"{i18n.t('jaccard_label')} ⓘ")
        self.title_body_lbl.configure(text=f"{i18n.t('title_body_label')} ⓘ")

        self.paths_label.configure(text=i18n.t("paths_section_label"))
        self.db_path_lbl.configure(text=i18n.t("db_path_label"))
        self.output_dir_lbl.configure(text=i18n.t("output_dir_label"))
        self.reset_paths_btn.configure(text=i18n.t("btn_reset_paths"))

        self.ckpt_section_lbl.configure(text=i18n.t("checkpoint_section_label"))
        self.reset_ckpt_btn.configure(text=i18n.t("btn_reset_checkpoint"))
        self.clear_cache_btn.configure(text=i18n.t("btn_clear_cache"))

        self.update_summary(
            self._last_cache_stats, self._last_cleaned_count, self._last_ckpt_stats
        )

    def validate_inputs(self, i18n: I18n) -> list[str]:
        errors: list[str] = []
        int_checks = [
            (self.timeout_var.get(), i18n.t("timeout_label"), 1),
            (self.retries_var.get(), i18n.t("retries_label"), 1),
            (self.max_per_bank_var.get(), i18n.t("max_per_bank_label"), 1),
            (self.max_pages_var.get(), i18n.t("max_pages_label"), 1),
            (self.wb_from_var.get(), "Wayback From", 2000),
            (self.wb_to_var.get(), "Wayback To", 2000),
            (self.wb_cdx_limit_var.get(), i18n.t("wb_cdx_limit_label"), 1),
            (self.wb_max_pages_var.get(), i18n.t("wb_max_pages_label"), 1),
            (self.wb_probe_limit_var.get(), i18n.t("wb_probe_limit_label"), 1),
            (self.wb_max_429_var.get(), i18n.t("wb_max_429_label"), 0),
            (self.proc_min_year_var.get(), "Process From", 2000),
            (self.proc_max_year_var.get(), "Process To", 2000),
        ]
        for raw, label, minimum in int_checks:
            try:
                val = int(raw.strip())
                if val < minimum:
                    errors.append(i18n.t("val_invalid_number", field=label))
            except (ValueError, TypeError):
                errors.append(i18n.t("val_invalid_number", field=label))

        if not errors:
            wb_from, wb_to = int(self.wb_from_var.get()), int(self.wb_to_var.get())
            if wb_from > wb_to:
                errors.append(i18n.t("val_year_order", from_y=wb_from, to_y=wb_to))
            p_from, p_to = int(self.proc_min_year_var.get()), int(self.proc_max_year_var.get())
            if p_from > p_to:
                errors.append(i18n.t("val_year_order", from_y=p_from, to_y=p_to))

        if not self.db_path_var.get().strip() or not self.output_dir_var.get().strip():
            errors.append(i18n.t("val_empty_path"))

        return errors

    def get_db_path(self) -> str:
        raw = self.db_path_var.get().strip() or self.default_db_rel
        return str(self.resolve_path(raw))

    def get_output_dir(self) -> str:
        raw = self.output_dir_var.get().strip() or self.default_output_rel
        return str(self.resolve_path(raw))

    def get_config(self) -> dict[str, object]:
        min_delay = max(0.1, round(float(self.min_delay_var.get()), 2))
        max_delay = max(min_delay, round(float(self.max_delay_var.get()), 2))
        wb_from = self._safe_int(self.wb_from_var.get(), 2019, 2000)
        wb_to = max(wb_from, self._safe_int(self.wb_to_var.get(), 2026, 2000))
        proc_min = self._safe_int(self.proc_min_year_var.get(), 2019, 2000)
        proc_max = max(proc_min, self._safe_int(self.proc_max_year_var.get(), 2026, 2000))

        return {
            "preset": self._preset_key,
            "low_resource_mode": bool(self.low_resource_var.get()),
            "ui_scale": self._scale_str,
            "min_delay": min_delay,
            "max_delay": max_delay,
            "timeout": float(self._safe_int(self.timeout_var.get(), 25, 5)),
            "max_retries": self._safe_int(self.retries_var.get(), 3, 1),
            "max_per_bank": self._safe_int(self.max_per_bank_var.get(), 40, 1),
            "max_pages": self._safe_int(self.max_pages_var.get(), 2, 1),
            "use_browser": bool(self.use_browser_var.get()),
            "headless": bool(self.headless_var.get()),
            "wb_from_year": wb_from,
            "wb_to_year": wb_to,
            "wb_cdx_limit": self._safe_int(self.wb_cdx_limit_var.get(), 2000, 10),
            "wb_max_pages": self._safe_int(self.wb_max_pages_var.get(), 300, 1),
            "wb_probe_limit": self._safe_int(self.wb_probe_limit_var.get(), 500, 10),
            "wb_max_429": self._safe_int(self.wb_max_429_var.get(), 3, 0),
            "wb_include_boards": bool(self.wb_include_boards_var.get()),
            "wb_include_portals": bool(self.wb_include_portals_var.get()),
            "wb_fetch_only": bool(self.wb_fetch_only_var.get()),
            "proc_min_year": proc_min,
            "proc_max_year": proc_max,
            "keep_non_it": bool(self.keep_non_it_var.get()),
            "export_excel": bool(self.export_excel_var.get()),
            "body_jaccard_threshold": round(float(self.jaccard_var.get()), 2),
            "title_plus_body_threshold": round(float(self.title_body_var.get()), 2),
            "db_path": self.get_db_path(),
            "output_dir": self.get_output_dir(),
        }

    def export_preferences(self) -> dict[str, object]:
        return {
            "preset": self._preset_key,
            "low_resource_mode": bool(self.low_resource_var.get()),
            "ui_scale": self._scale_str,
            "min_delay": round(float(self.min_delay_var.get()), 2),
            "max_delay": round(float(self.max_delay_var.get()), 2),
            "timeout": self.timeout_var.get(),
            "max_retries": self.retries_var.get(),
            "max_per_bank": self.max_per_bank_var.get(),
            "max_pages": self.max_pages_var.get(),
            "use_browser": bool(self.use_browser_var.get()),
            "headless": bool(self.headless_var.get()),
            "wb_from_year": self.wb_from_var.get(),
            "wb_to_year": self.wb_to_var.get(),
            "wb_cdx_limit": self.wb_cdx_limit_var.get(),
            "wb_max_pages": self.wb_max_pages_var.get(),
            "wb_probe_limit": self.wb_probe_limit_var.get(),
            "wb_max_429": self.wb_max_429_var.get(),
            "wb_include_boards": bool(self.wb_include_boards_var.get()),
            "wb_include_portals": bool(self.wb_include_portals_var.get()),
            "wb_fetch_only": bool(self.wb_fetch_only_var.get()),
            "proc_min_year": self.proc_min_year_var.get(),
            "proc_max_year": self.proc_max_year_var.get(),
            "keep_non_it": bool(self.keep_non_it_var.get()),
            "export_excel": bool(self.export_excel_var.get()),
            "body_jaccard_threshold": round(float(self.jaccard_var.get()), 2),
            "title_plus_body_threshold": round(float(self.title_body_var.get()), 2),
            "db_path_raw": self.db_path_var.get(),
            "output_dir_raw": self.output_dir_var.get(),
        }

    def import_preferences(self, data: dict[str, object]) -> None:
        if not isinstance(data, dict):
            return
        if "preset" in data and data["preset"] in PRESET_KEYS:
            self._preset_key = str(data["preset"])
        if "low_resource_mode" in data:
            self.low_resource_var.set(bool(data["low_resource_mode"]))
        if "ui_scale" in data and data["ui_scale"] in UI_SCALES:
            self._scale_str = str(data["ui_scale"])
            self.scale_var.set(self._scale_str)
            self.scale_menu.set(self._scale_str)
        if "min_delay" in data:
            self.min_delay_var.set(float(data["min_delay"]))
        if "max_delay" in data:
            self.max_delay_var.set(float(data["max_delay"]))
        self._on_delay_slider_changed()

        str_map = [
            ("timeout", self.timeout_var),
            ("max_retries", self.retries_var),
            ("max_per_bank", self.max_per_bank_var),
            ("max_pages", self.max_pages_var),
            ("wb_from_year", self.wb_from_var),
            ("wb_to_year", self.wb_to_var),
            ("wb_cdx_limit", self.wb_cdx_limit_var),
            ("wb_max_pages", self.wb_max_pages_var),
            ("wb_probe_limit", self.wb_probe_limit_var),
            ("wb_max_429", self.wb_max_429_var),
            ("proc_min_year", self.proc_min_year_var),
            ("proc_max_year", self.proc_max_year_var),
            ("db_path_raw", self.db_path_var),
            ("output_dir_raw", self.output_dir_var),
        ]
        for k, var in str_map:
            if k in data and data[k] is not None:
                var.set(str(data[k]))

        bool_map = [
            ("use_browser", self.use_browser_var),
            ("headless", self.headless_var),
            ("wb_include_boards", self.wb_include_boards_var),
            ("wb_include_portals", self.wb_include_portals_var),
            ("wb_fetch_only", self.wb_fetch_only_var),
            ("keep_non_it", self.keep_non_it_var),
            ("export_excel", self.export_excel_var),
        ]
        for k, var in bool_map:
            if k in data:
                var.set(bool(data[k]))

        if "body_jaccard_threshold" in data:
            self.jaccard_var.set(float(data["body_jaccard_threshold"]))
        if "title_plus_body_threshold" in data:
            self.title_body_var.set(float(data["title_plus_body_threshold"]))
        self._on_dedup_slider_changed()
        self._sync_browser_controls()
        self.apply_language(self.i18n)

    def update_summary(
        self,
        cache_stats: Optional[dict],
        cleaned_count: int = 0,
        checkpoint_stats: Optional[dict] = None,
    ) -> None:
        self._last_cache_stats = cache_stats
        self._last_cleaned_count = cleaned_count
        self._last_ckpt_stats = checkpoint_stats
        if not cache_stats:
            self.summary_label.configure(text=self.i18n.t("summary_empty"))
            return
        self.summary_label.configure(
            text=self.i18n.t(
                "summary_text",
                ok=int(cache_stats.get("ok_pages", 0)),
                err=int(cache_stats.get("error_pages", 0)),
                ckpt_done=int((checkpoint_stats or {}).get("done_tasks", 0)),
                cdx_pending=int(cache_stats.get("cdx_pending", 0)),
                cdx_total=int(cache_stats.get("cdx_total", 0)),
                cleaned=cleaned_count,
            )
        )
