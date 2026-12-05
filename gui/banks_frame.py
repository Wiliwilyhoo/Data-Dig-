from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, Optional

import customtkinter as ctk
import pandas as pd
import yaml

from gui.i18n import I18n

BIG4_IDS = {"VCB", "BID", "CTG", "AGR"}


class BankItem(ctk.CTkFrame):
    """Single target bank card row matching bank_reviews_scraper's card styling."""

    def __init__(
        self,
        master,
        bank: dict,
        index: int,
        i18n: I18n,
        selected_default: bool = True,
        on_toggle: Optional[Callable[[], None]] = None,
        **kwargs,
    ):
        bg_color = ("gray92", "gray17") if index % 2 == 0 else ("gray88", "gray20")
        super().__init__(master, fg_color=bg_color, corner_radius=6, **kwargs)

        self.bank = bank
        self.bank_id: str = bank["id"]
        self.is_big4: bool = self.bank_id in BIG4_IDS
        self.has_portal: bool = bool(bank.get("portal_scraper"))
        self.raw_count: int = 0
        self.clean_count: int = 0

        self.selected_var = ctk.BooleanVar(value=selected_default)
        self._on_toggle = on_toggle
        self._i18n = i18n

        self._build_ui()
        self.apply_language(i18n)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)

        self.checkbox = ctk.CTkCheckBox(
            self,
            text="",
            variable=self.selected_var,
            command=self._handle_toggle,
            width=24,
            checkbox_width=20,
            checkbox_height=20,
        )
        self.checkbox.grid(row=0, column=0, rowspan=2, padx=(8, 4), pady=8, sticky="ns")

        title_text = f"{self.bank_id} — {self.bank['name_en']} ({self.bank['name_vi']})"
        if len(title_text) > 74:
            title_text = title_text[:71] + "..."

        self.name_label = ctk.CTkLabel(
            self,
            text=title_text,
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        )
        self.name_label.grid(row=0, column=1, padx=(4, 8), pady=(8, 0), sticky="w")

        self.info_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.info_label.grid(row=1, column=1, padx=(4, 8), pady=(0, 8), sticky="w")

        right_frame = ctk.CTkFrame(self, fg_color="transparent")
        right_frame.grid(row=0, column=2, rowspan=2, padx=(4, 10), pady=8, sticky="e")

        tier_color = "#1a5276" if self.is_big4 else "#1e8449"
        self.tier_badge = ctk.CTkLabel(
            right_frame,
            text="",
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color=tier_color,
            text_color="white",
            corner_radius=4,
            padx=6,
            pady=1,
        )
        self.tier_badge.pack(anchor="e", pady=(0, 2))

        if self.has_portal:
            self.portal_badge = ctk.CTkLabel(
                right_frame,
                text="",
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color="#d35400",
                text_color="white",
                corner_radius=4,
                padx=6,
                pady=1,
            )
            self.portal_badge.pack(anchor="e")
        else:
            self.portal_badge = None

    def _handle_toggle(self) -> None:
        if self._on_toggle:
            self._on_toggle()

    def set_counts(self, raw_count: int, clean_count: int) -> None:
        self.raw_count = raw_count
        self.clean_count = clean_count
        self._refresh_info_label()

    def _refresh_info_label(self) -> None:
        domains = ", ".join(self.bank.get("career_domains", [])) or self._i18n.t("no_domains")
        if len(domains) > 48:
            domains = domains[:45] + "..."
        self.info_label.configure(
            text=self._i18n.t(
                "bank_info_line",
                domains=domains,
                raw_cnt=self.raw_count,
                clean_cnt=self.clean_count,
            )
        )

    def apply_language(self, i18n: I18n) -> None:
        self._i18n = i18n
        self.tier_badge.configure(
            text=f" {i18n.t('badge_big4') if self.is_big4 else i18n.t('badge_tmcp')} "
        )
        if self.portal_badge is not None:
            self.portal_badge.configure(text=f" {i18n.t('badge_portal')} ")
        self._refresh_info_label()

    @property
    def is_selected(self) -> bool:
        return self.selected_var.get()

    def set_selected(self, selected: bool) -> None:
        self.selected_var.set(selected)


class BanksFrame(ctk.CTkFrame):
    """
    Right-top panel with dual views:
      1) Target Banks checklist (18 Vietnamese banks, Top 15 selected by default)
      2) Paginated & debounced Cleaned Jobs Preview (reads output/jobs_cleaned.parquet)
    """

    def __init__(self, master, banks_config: Path | str, i18n: I18n, **kwargs):
        super().__init__(master, **kwargs)
        self.i18n = i18n
        with open(banks_config, "r", encoding="utf-8") as f:
            self.banks_data: list[dict] = yaml.safe_load(f).get("banks", [])

        self.top15_ids = {b["id"] for b in self.banks_data[:15]}
        self.bank_items: list[BankItem] = []
        self._active_tab = "banks"
        self._preview_df: Optional[pd.DataFrame] = None
        self._preview_cards: list[ctk.CTkFrame] = []
        self._last_output_dir: Optional[Path] = None
        self._preview_page: int = 1
        self._page_size: int = 40
        self._filter_after_id: Optional[str] = None

        self._build_ui()
        self.apply_language(self.i18n)

    def _build_ui(self) -> None:
        # ── Header ───────────────────────────────────────────────────────────
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 5))

        self.title_label = ctk.CTkLabel(
            header, text="", font=ctk.CTkFont(size=18, weight="bold"), anchor="w"
        )
        self.title_label.pack(side="left")

        self.tab_var = ctk.StringVar(value=self.i18n.t("tab_banks"))
        self.tab_switch = ctk.CTkSegmentedButton(
            header,
            values=[self.i18n.t("tab_banks"), self.i18n.t("tab_preview")],
            variable=self.tab_var,
            command=self._on_tab_changed,
            font=ctk.CTkFont(size=12),
        )
        self.tab_switch.pack(side="right", padx=(10, 0))

        self.count_label = ctk.CTkLabel(
            header,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=("gray50", "gray60"),
        )
        self.count_label.pack(side="right", padx=10)

        # ── View 1: Banks Container ──────────────────────────────────────────
        self.banks_view = ctk.CTkFrame(self, fg_color="transparent")
        self.banks_view.pack(fill="both", expand=True)

        controls = ctk.CTkFrame(self.banks_view, fg_color="transparent")
        controls.pack(fill="x", padx=10, pady=(0, 5))

        self.btn_sel_all = ctk.CTkButton(
            controls, text="", command=self._select_all, width=82, height=28,
            font=ctk.CTkFont(size=11), fg_color=("gray60", "gray35"), hover_color=("gray50", "gray45"),
        )
        self.btn_sel_all.pack(side="left", padx=(0, 4))

        self.btn_desel_all = ctk.CTkButton(
            controls, text="", command=self._deselect_all, width=82, height=28,
            font=ctk.CTkFont(size=11), fg_color=("gray60", "gray35"), hover_color=("gray50", "gray45"),
        )
        self.btn_desel_all.pack(side="left", padx=(0, 4))

        self.btn_big4 = ctk.CTkButton(
            controls, text="", command=self._select_big4, width=72, height=28,
            font=ctk.CTkFont(size=11), fg_color=("gray60", "gray35"), hover_color=("gray50", "gray45"),
        )
        self.btn_big4.pack(side="left", padx=(0, 4))

        self.btn_top15 = ctk.CTkButton(
            controls, text="", command=self._select_top15, width=76, height=28,
            font=ctk.CTkFont(size=11), fg_color=("gray60", "gray35"), hover_color=("gray50", "gray45"),
        )
        self.btn_top15.pack(side="left", padx=(0, 4))

        self.btn_portal = ctk.CTkButton(
            controls, text="", command=self._select_with_portal, width=84, height=28,
            font=ctk.CTkFont(size=11), fg_color=("gray60", "gray35"), hover_color=("gray50", "gray45"),
        )
        self.btn_portal.pack(side="left", padx=(0, 4))

        filter_bar = ctk.CTkFrame(self.banks_view, fg_color="transparent")
        filter_bar.pack(fill="x", padx=10, pady=(2, 4))
        ctk.CTkLabel(filter_bar, text="🔎", font=ctk.CTkFont(size=14), width=24).pack(
            side="left", padx=(0, 4)
        )
        self.bank_filter_var = ctk.StringVar()
        self.bank_filter_entry = ctk.CTkEntry(
            filter_bar,
            textvariable=self.bank_filter_var,
            font=ctk.CTkFont(size=12),
            height=30,
        )
        self.bank_filter_entry.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.bank_filter_var.trace_add("write", lambda *_: self._apply_bank_filter())

        self.bank_filter_count_lbl = ctk.CTkLabel(
            filter_bar, text="", font=ctk.CTkFont(size=11), text_color=("gray50", "gray55"), width=55
        )
        self.bank_filter_count_lbl.pack(side="left")

        ctk.CTkButton(
            filter_bar,
            text="✕",
            command=lambda: self.bank_filter_var.set(""),
            width=30,
            height=28,
            font=ctk.CTkFont(size=13),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        ).pack(side="left", padx=(2, 0))

        self.banks_scroll = ctk.CTkScrollableFrame(
            self.banks_view, fg_color=("gray95", "gray14"), corner_radius=8
        )
        self.banks_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        for idx, bank in enumerate(self.banks_data):
            item = BankItem(
                self.banks_scroll,
                bank=bank,
                index=idx,
                i18n=self.i18n,
                selected_default=(bank["id"] in self.top15_ids),
                on_toggle=self._update_count_label,
            )
            item.pack(fill="x", padx=5, pady=2)
            self.bank_items.append(item)

        # ── View 2: Cleaned Data Preview Container ───────────────────────────
        self.preview_view = ctk.CTkFrame(self, fg_color="transparent")

        prev_bar = ctk.CTkFrame(self.preview_view, fg_color="transparent")
        prev_bar.pack(fill="x", padx=10, pady=(0, 5))

        self.preview_filter_var = ctk.StringVar()
        self.preview_filter_entry = ctk.CTkEntry(
            prev_bar, textvariable=self.preview_filter_var, font=ctk.CTkFont(size=12), height=30
        )
        self.preview_filter_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.preview_filter_var.trace_add("write", lambda *_: self._schedule_preview_filter())

        self.btn_refresh_preview = ctk.CTkButton(
            prev_bar,
            text="",
            command=self._manual_refresh_preview,
            width=96,
            height=30,
            font=ctk.CTkFont(size=11),
            fg_color=("#1f6aa5", "#1f6aa5"),
            hover_color=("#144870", "#144870"),
        )
        self.btn_refresh_preview.pack(side="left")

        prev_meta_bar = ctk.CTkFrame(self.preview_view, fg_color="transparent")
        prev_meta_bar.pack(fill="x", padx=12, pady=(0, 4))

        self.preview_summary_lbl = ctk.CTkLabel(
            prev_meta_bar,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=("gray50", "gray60"),
            anchor="w",
        )
        self.preview_summary_lbl.pack(side="left", fill="x", expand=True)

        self.btn_prev_page = ctk.CTkButton(
            prev_meta_bar,
            text="",
            command=self._prev_page,
            width=66,
            height=24,
            font=ctk.CTkFont(size=10),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        )
        self.btn_prev_page.pack(side="left", padx=(6, 4))

        self.page_info_lbl = ctk.CTkLabel(
            prev_meta_bar, text="", font=ctk.CTkFont(size=10), width=68
        )
        self.page_info_lbl.pack(side="left")

        self.btn_next_page = ctk.CTkButton(
            prev_meta_bar,
            text="",
            command=self._next_page,
            width=66,
            height=24,
            font=ctk.CTkFont(size=10),
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray45"),
        )
        self.btn_next_page.pack(side="left", padx=(4, 0))

        self.preview_scroll = ctk.CTkScrollableFrame(
            self.preview_view, fg_color=("gray95", "gray14"), corner_radius=8
        )
        self.preview_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.preview_empty_lbl = ctk.CTkLabel(
            self.preview_scroll,
            text="",
            font=ctk.CTkFont(size=14),
            text_color=("gray50", "gray50"),
            justify="center",
        )

    def _on_tab_changed(self, tab_display: str) -> None:
        if tab_display == self.i18n.t("tab_preview"):
            self._active_tab = "preview"
            self.banks_view.pack_forget()
            self.preview_view.pack(fill="both", expand=True)
            if self._last_output_dir is not None:
                self.refresh_preview(self._last_output_dir)
        else:
            self._active_tab = "banks"
            self.preview_view.pack_forget()
            self.banks_view.pack(fill="both", expand=True)

    def _manual_refresh_preview(self) -> None:
        if self._last_output_dir is not None:
            self.refresh_preview(self._last_output_dir)

    def _schedule_preview_filter(self) -> None:
        if self._filter_after_id is not None:
            try:
                self.after_cancel(self._filter_after_id)
            except Exception:
                pass
        self._preview_page = 1
        self._filter_after_id = self.after(250, self._render_preview_cards)

    def _prev_page(self) -> None:
        if self._preview_page > 1:
            self._preview_page -= 1
            self._render_preview_cards()

    def _next_page(self) -> None:
        self._preview_page += 1
        self._render_preview_cards()

    def set_low_resource_mode(self, enabled: bool) -> None:
        self._page_size = 20 if enabled else 40
        self._preview_page = 1
        if self._active_tab == "preview":
            self._render_preview_cards()

    def apply_language(self, i18n: I18n) -> None:
        self.i18n = i18n
        self.title_label.configure(text=i18n.t("banks_title"))
        self.tab_switch.configure(values=[i18n.t("tab_banks"), i18n.t("tab_preview")])
        self.tab_switch.set(
            i18n.t("tab_preview") if self._active_tab == "preview" else i18n.t("tab_banks")
        )

        self.btn_sel_all.configure(text=i18n.t("btn_select_all"))
        self.btn_desel_all.configure(text=i18n.t("btn_deselect_all"))
        self.btn_big4.configure(text=i18n.t("btn_big4"))
        self.btn_top15.configure(text=i18n.t("btn_top15"))
        self.btn_portal.configure(text=i18n.t("btn_with_portal"))
        self.bank_filter_entry.configure(placeholder_text=i18n.t("filter_banks_placeholder"))

        for item in self.bank_items:
            item.apply_language(i18n)

        self.preview_filter_entry.configure(placeholder_text=i18n.t("preview_filter_placeholder"))
        self.btn_refresh_preview.configure(text=i18n.t("btn_refresh_preview"))
        self.btn_prev_page.configure(text=i18n.t("btn_prev_page"))
        self.btn_next_page.configure(text=i18n.t("btn_next_page"))
        self.preview_empty_lbl.configure(text=i18n.t("preview_empty"))
        self._update_count_label()
        if self._active_tab == "preview":
            self._render_preview_cards()

    def _select_all(self) -> None:
        for item in self.bank_items:
            if item.winfo_ismapped():
                item.set_selected(True)
        self._update_count_label()

    def _deselect_all(self) -> None:
        for item in self.bank_items:
            if item.winfo_ismapped():
                item.set_selected(False)
        self._update_count_label()

    def _select_big4(self) -> None:
        for item in self.bank_items:
            item.set_selected(item.is_big4)
        self._update_count_label()

    def _select_top15(self) -> None:
        for item in self.bank_items:
            item.set_selected(item.bank_id in self.top15_ids)
        self._update_count_label()

    def _select_with_portal(self) -> None:
        for item in self.bank_items:
            item.set_selected(item.has_portal)
        self._update_count_label()

    def _apply_bank_filter(self) -> None:
        q = self.bank_filter_var.get().strip().lower()
        visible = 0
        for item in self.bank_items:
            b = item.bank
            haystack = " ".join(
                [b["id"], b["name_en"], b["name_vi"], " ".join(b.get("career_domains", []))]
            ).lower()
            if not q or q in haystack:
                item.pack(fill="x", padx=5, pady=2)
                visible += 1
            else:
                item.pack_forget()
        self.bank_filter_count_lbl.configure(
            text=f"{visible}/{len(self.bank_items)}" if q else ""
        )

    def _update_count_label(self) -> None:
        selected = sum(1 for it in self.bank_items if it.is_selected)
        self.count_label.configure(
            text=self.i18n.t("banks_count", selected=selected, total=len(self.bank_items))
        )

    def get_selected_bank_ids(self) -> list[str]:
        return [it.bank_id for it in self.bank_items if it.is_selected]

    def set_selected_bank_ids(self, bank_ids: list[str]) -> None:
        wanted = set(bank_ids)
        for item in self.bank_items:
            item.set_selected(item.bank_id in wanted)
        self._update_count_label()

    def update_bank_counts(
        self, raw_counts: dict[str, int], clean_counts: dict[str, int]
    ) -> None:
        for item in self.bank_items:
            item.set_counts(
                raw_counts.get(item.bank_id, 0),
                clean_counts.get(item.bank_id, 0),
            )

    def refresh_preview(self, output_dir: Path | str) -> int:
        out_path = Path(output_dir)
        self._last_output_dir = out_path
        parquet_path = out_path / "jobs_cleaned.parquet"
        if not parquet_path.exists():
            self._preview_df = None
            if self._active_tab == "preview":
                self._render_preview_cards()
            return 0
        try:
            cols = [
                "bank_id",
                "title",
                "posted_date",
                "posted_year",
                "date_source",
                "role_category",
                "primary_source",
                "source_count",
                "detected_tech_domains",
                "detected_tech_keywords",
            ]
            self._preview_df = pd.read_parquet(parquet_path, columns=cols)
        except Exception:
            try:
                self._preview_df = pd.read_parquet(parquet_path)
            except Exception:
                self._preview_df = None
                if self._active_tab == "preview":
                    self._render_preview_cards()
                return 0

        if self._active_tab == "preview":
            self._render_preview_cards()
        return len(self._preview_df)

    def _render_preview_cards(self) -> None:
        self._filter_after_id = None
        for card in self._preview_cards:
            card.destroy()
        self._preview_cards.clear()

        if self._preview_df is None or self._preview_df.empty:
            self.preview_summary_lbl.configure(text="")
            self.page_info_lbl.configure(text="")
            self.btn_prev_page.configure(state="disabled")
            self.btn_next_page.configure(state="disabled")
            self.preview_empty_lbl.configure(text=self.i18n.t("preview_empty"))
            self.preview_empty_lbl.pack(expand=True, pady=50)
            return

        if self.preview_empty_lbl.winfo_ismapped():
            self.preview_empty_lbl.pack_forget()

        df = self._preview_df
        q = self.preview_filter_var.get().strip().lower()
        if q:
            mask = (
                df["bank_id"].astype(str).str.lower().str.contains(q, regex=False)
                | df["title"].astype(str).str.lower().str.contains(q, regex=False)
                | df["detected_tech_keywords"].astype(str).str.lower().str.contains(q, regex=False)
                | df["primary_source"].astype(str).str.lower().str.contains(q, regex=False)
            )
            df_filtered = df[mask]
        else:
            df_filtered = df

        total_matched = len(df_filtered)
        total_pages = max(1, math.ceil(total_matched / self._page_size))
        self._preview_page = max(1, min(self._preview_page, total_pages))
        start = (self._preview_page - 1) * self._page_size
        shown_df = df_filtered.iloc[start : start + self._page_size]

        self.preview_summary_lbl.configure(
            text=self.i18n.t("preview_summary", shown=total_matched, total=len(df))
        )
        self.page_info_lbl.configure(
            text=self.i18n.t("preview_page_info", page=self._preview_page, total_pages=total_pages)
        )
        self.btn_prev_page.configure(state="normal" if self._preview_page > 1 else "disabled")
        self.btn_next_page.configure(
            state="normal" if self._preview_page < total_pages else "disabled"
        )

        for idx, (_, row) in enumerate(shown_df.iterrows()):
            bg = ("gray92", "gray17") if idx % 2 == 0 else ("gray88", "gray20")
            card = ctk.CTkFrame(self.preview_scroll, fg_color=bg, corner_radius=6)
            card.pack(fill="x", padx=5, pady=2)
            card.grid_columnconfigure(1, weight=1)

            badge = ctk.CTkLabel(
                card,
                text=f" {row['bank_id']} ",
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color="#1f6aa5",
                text_color="white",
                corner_radius=4,
                padx=6,
                pady=2,
            )
            badge.grid(row=0, column=0, rowspan=2, padx=(8, 8), pady=8, sticky="ns")

            title_txt = str(row.get("title") or "")
            if len(title_txt) > 85:
                title_txt = title_txt[:82] + "..."
            ctk.CTkLabel(
                card,
                text=title_txt,
                font=ctk.CTkFont(size=12, weight="bold"),
                anchor="w",
            ).grid(row=0, column=1, padx=(0, 8), pady=(6, 0), sticky="w")

            tech_txt = str(row.get("detected_tech_domains") or "-")
            meta_txt = self.i18n.t(
                "preview_meta",
                date=row.get("posted_date") or row.get("posted_year") or "?",
                date_src=row.get("date_source") or "?",
                role=row.get("role_category") or "?",
                source=row.get("primary_source") or "?",
                src_cnt=int(row.get("source_count") or 1),
                tech=tech_txt,
            )
            ctk.CTkLabel(
                card,
                text=meta_txt,
                font=ctk.CTkFont(size=10),
                text_color=("gray40", "gray60"),
                anchor="w",
            ).grid(row=1, column=1, padx=(0, 8), pady=(0, 6), sticky="w")

            self._preview_cards.append(card)
