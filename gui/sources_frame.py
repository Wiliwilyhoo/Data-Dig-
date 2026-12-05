from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from collectors.live_boards import UBANK_IT_OPS_GROUPS
from gui.i18n import DISPLAY_TO_LANG, LANG_TO_DISPLAY, I18n
from gui.tooltip import HoverTooltip, attach_tooltip

LIVE_SOURCE_KEYS: list[tuple[str, str]] = [
    ("ubank", "src_ubank"),
    ("vietnamworks", "src_vietnamworks"),
    ("topcv", "src_topcv"),
    ("careerviet", "src_careerviet"),
    ("itviec", "src_itviec"),
    ("bank_portals", "src_bank_portals"),
]

UBANK_GROUP_KEYS: list[tuple[str, str]] = [
    ("cntt-it", "grp_cntt_it"),
    ("data-ai", "grp_data_ai"),
    ("devops-ha-tang", "grp_devops_ha_tang"),
    ("an-ninh-thong-tin", "grp_an_ninh_thong_tin"),
    ("the-digital-banking", "grp_the_digital_banking"),
    ("van-hanh-operations", "grp_van_hanh_operations"),
    ("thanh-toan-quoc-te", "grp_thanh_toan_quoc_te"),
]


class SourcesFrame(ctk.CTkFrame):
    """
    Left-sidebar top panel: Language switch + Quick Guide, live sources,
    U&Bank IT/Ops category filters, checkpoint/auto-process toggles, and utility actions.
    """

    def __init__(
        self,
        master,
        i18n: I18n,
        on_language_change: Callable[[str], None],
        on_process: Callable[[], None],
        on_wayback_probe: Callable[[], None],
        on_wayback_scrape: Callable[[], None],
        on_check_deps: Callable[[], None],
        on_net_test: Callable[[], None],
        on_help: Callable[[], None],
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.i18n = i18n
        self.on_language_change = on_language_change
        self.on_process = on_process
        self.on_wayback_probe = on_wayback_probe
        self.on_wayback_scrape = on_wayback_scrape
        self.on_check_deps = on_check_deps
        self.on_net_test = on_net_test
        self.on_help = on_help

        self.source_vars: dict[str, ctk.BooleanVar] = {}
        self.source_cbs: dict[str, ctk.CTkCheckBox] = {}
        self.group_vars: dict[str, ctk.BooleanVar] = {}
        self.group_cbs: dict[str, ctk.CTkCheckBox] = {}
        self._tooltips: list[HoverTooltip] = []

        self._build_ui()
        self._attach_tooltips()
        self.apply_language(self.i18n)

    def _build_ui(self) -> None:
        # ── Language Selector + Guide Button ─────────────────────────────────
        lang_top = ctk.CTkFrame(self, fg_color="transparent")
        lang_top.pack(fill="x", padx=15, pady=(12, 3))

        self.lang_label = ctk.CTkLabel(
            lang_top,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        )
        self.lang_label.pack(side="left", fill="x", expand=True)

        self.help_btn = ctk.CTkButton(
            lang_top,
            text="",
            command=self.on_help,
            width=82,
            height=24,
            font=ctk.CTkFont(size=11),
            fg_color=("gray55", "gray32"),
            hover_color=("gray45", "gray42"),
        )
        self.help_btn.pack(side="right")

        self.lang_var = ctk.StringVar(value=LANG_TO_DISPLAY[self.i18n.lang])
        self.lang_menu = ctk.CTkSegmentedButton(
            self,
            values=[LANG_TO_DISPLAY["vi"], LANG_TO_DISPLAY["en"]],
            variable=self.lang_var,
            command=self._handle_lang_change,
            font=ctk.CTkFont(size=12),
        )
        self.lang_menu.pack(fill="x", padx=15, pady=(0, 8))

        # ── Title ────────────────────────────────────────────────────────────
        self.title_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=18, weight="bold"),
            anchor="w",
        )
        self.title_label.pack(fill="x", padx=15, pady=(6, 4))

        ctk.CTkFrame(self, height=2, fg_color=("gray70", "gray30")).pack(
            fill="x", padx=15, pady=(0, 8)
        )

        # ── Live Sources Checkboxes ──────────────────────────────────────────
        self.sources_sub_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.sources_sub_label.pack(fill="x", padx=15, pady=(2, 4))

        for src_key, _tkey in LIVE_SOURCE_KEYS:
            var = ctk.BooleanVar(value=True)
            cb = ctk.CTkCheckBox(
                self,
                text=src_key,
                variable=var,
                font=ctk.CTkFont(size=12),
            )
            cb.pack(anchor="w", padx=22, pady=2)
            self.source_vars[src_key] = var
            self.source_cbs[src_key] = cb

        # ── U&Bank IT/Ops Groups ─────────────────────────────────────────────
        self.groups_sub_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.groups_sub_label.pack(fill="x", padx=15, pady=(10, 4))

        for grp_key, _tkey in UBANK_GROUP_KEYS:
            var = ctk.BooleanVar(value=grp_key in UBANK_IT_OPS_GROUPS)
            cb = ctk.CTkCheckBox(
                self,
                text=grp_key,
                variable=var,
                font=ctk.CTkFont(size=11),
                checkbox_width=18,
                checkbox_height=18,
            )
            cb.pack(anchor="w", padx=22, pady=1)
            self.group_vars[grp_key] = var
            self.group_cbs[grp_key] = cb

        # ── Workflow Checkboxes ──────────────────────────────────────────────
        self.auto_process_var = ctk.BooleanVar(value=True)
        self.auto_process_cb = ctk.CTkCheckBox(
            self,
            text="",
            variable=self.auto_process_var,
            font=ctk.CTkFont(size=11),
            checkbox_width=18,
            checkbox_height=18,
        )
        self.auto_process_cb.pack(anchor="w", padx=15, pady=(10, 2))

        self.resume_checkpoint_var = ctk.BooleanVar(value=True)
        self.resume_checkpoint_cb = ctk.CTkCheckBox(
            self,
            text="",
            variable=self.resume_checkpoint_var,
            font=ctk.CTkFont(size=11),
            checkbox_width=18,
            checkbox_height=18,
        )
        self.resume_checkpoint_cb.pack(anchor="w", padx=15, pady=2)

        # ── Secondary Actions & Utilities ────────────────────────────────────
        self.actions_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=13), anchor="w"
        )
        self.actions_label.pack(fill="x", padx=15, pady=(10, 4))

        self.process_btn = ctk.CTkButton(
            self,
            text="",
            command=self.on_process,
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            fg_color=("#1f6aa5", "#1f6aa5"),
            hover_color=("#144870", "#144870"),
        )
        self.process_btn.pack(fill="x", padx=15, pady=(2, 5))

        self.probe_btn = ctk.CTkButton(
            self,
            text="",
            command=self.on_wayback_probe,
            font=ctk.CTkFont(size=12),
            height=30,
            fg_color=("gray50", "gray30"),
            hover_color=("gray40", "gray40"),
        )
        self.probe_btn.pack(fill="x", padx=15, pady=(0, 4))

        self.wayback_btn = ctk.CTkButton(
            self,
            text="",
            command=self.on_wayback_scrape,
            font=ctk.CTkFont(size=12),
            height=30,
            fg_color=("gray50", "gray30"),
            hover_color=("gray40", "gray40"),
        )
        self.wayback_btn.pack(fill="x", padx=15, pady=(0, 6))

        self.deps_btn = ctk.CTkButton(
            self,
            text="",
            command=self.on_check_deps,
            font=ctk.CTkFont(size=11),
            height=28,
            fg_color=("gray55", "gray26"),
            hover_color=("gray45", "gray36"),
        )
        self.deps_btn.pack(fill="x", padx=15, pady=(0, 4))

        self.net_btn = ctk.CTkButton(
            self,
            text="",
            command=self.on_net_test,
            font=ctk.CTkFont(size=11),
            height=28,
            fg_color=("gray55", "gray26"),
            hover_color=("gray45", "gray36"),
        )
        self.net_btn.pack(fill="x", padx=15, pady=(0, 8))

    def _attach_tooltips(self) -> None:
        self._tooltips.extend(
            [
                attach_tooltip(self.auto_process_cb, lambda: self.i18n.t("tip_auto_process")),
                attach_tooltip(self.resume_checkpoint_cb, lambda: self.i18n.t("tip_checkpoint")),
            ]
        )

    def _handle_lang_change(self, display_val: str) -> None:
        lang = DISPLAY_TO_LANG.get(display_val, "vi")
        if self.on_language_change:
            self.on_language_change(lang)

    def apply_language(self, i18n: I18n) -> None:
        self.i18n = i18n
        self.lang_label.configure(text=i18n.t("lang_label"))
        self.help_btn.configure(text=i18n.t("btn_help"))
        self.lang_menu.set(LANG_TO_DISPLAY[i18n.lang])
        self.title_label.configure(text=i18n.t("sources_title"))
        self.sources_sub_label.configure(text=i18n.t("live_sources_label"))
        for src_key, tkey in LIVE_SOURCE_KEYS:
            self.source_cbs[src_key].configure(text=i18n.t(tkey))

        self.groups_sub_label.configure(text=i18n.t("ubank_groups_label"))
        for grp_key, tkey in UBANK_GROUP_KEYS:
            self.group_cbs[grp_key].configure(text=i18n.t(tkey))

        self.auto_process_cb.configure(text=f"{i18n.t('cb_auto_process')} ⓘ")
        self.resume_checkpoint_cb.configure(text=f"{i18n.t('cb_resume_checkpoint')} ⓘ")
        self.actions_label.configure(text=i18n.t("actions_label"))
        self.process_btn.configure(text=i18n.t("btn_process"))
        self.probe_btn.configure(text=i18n.t("btn_wayback_probe"))
        self.wayback_btn.configure(text=i18n.t("btn_wayback_scrape"))
        self.deps_btn.configure(text=i18n.t("btn_check_deps"))
        self.net_btn.configure(text=i18n.t("btn_net_test"))

    def get_selected_sources(self) -> list[str]:
        return [key for key, var in self.source_vars.items() if var.get()]

    def get_selected_ubank_groups(self) -> list[str]:
        return [key for key, var in self.group_vars.items() if var.get()]

    def get_auto_process(self) -> bool:
        return bool(self.auto_process_var.get())

    def get_resume_checkpoint(self) -> bool:
        return bool(self.resume_checkpoint_var.get())

    def set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.process_btn.configure(state=state)
        self.probe_btn.configure(state=state)
        self.wayback_btn.configure(state=state)
        self.deps_btn.configure(state=state)
        self.net_btn.configure(state=state)
