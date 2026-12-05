from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional


class HoverTooltip:
    """
    Lightweight, dark-themed hover tooltip for CustomTkinter and Tkinter widgets.
    Supports dynamic text providers (live language switching) and multi-monitor setups
    (including monitors with negative X/Y coordinates).
    """

    def __init__(
        self,
        widget,
        text_provider: Callable[[], str],
        delay_ms: int = 350,
        wraplength: int = 300,
    ):
        self.widget = widget
        self.text_provider = text_provider
        self.delay_ms = delay_ms
        self.wraplength = wraplength

        self._after_id: Optional[str] = None
        self._tip_win: Optional[tk.Toplevel] = None
        self._tip_label: Optional[tk.Label] = None
        self._pointer_x: Optional[int] = None
        self._pointer_y: Optional[int] = None

        self._bind_recursive(widget)

    def _bind_recursive(self, target) -> None:
        targets = [target]
        try:
            targets.extend(target.winfo_children())
        except Exception:
            pass
        for attr in ("_text_label", "_canvas"):
            child = getattr(target, attr, None)
            if child is not None and child not in targets:
                targets.append(child)

        for w in targets:
            try:
                w.bind("<Enter>", self._on_enter, add="+")
                w.bind("<Leave>", self._on_leave, add="+")
                w.bind("<ButtonPress>", self._on_leave, add="+")
            except Exception:
                pass
        try:
            target.bind("<Destroy>", self._on_destroy, add="+")
        except Exception:
            pass

    def _on_enter(self, event=None) -> None:
        if event is not None:
            self._pointer_x = getattr(event, "x_root", None)
            self._pointer_y = getattr(event, "y_root", None)
        self._cancel_pending()
        try:
            self._after_id = self.widget.after(self.delay_ms, self.show)
        except Exception:
            pass

    def _on_leave(self, _event=None) -> None:
        self.hide()

    def _on_destroy(self, _event=None) -> None:
        self.hide()

    def _cancel_pending(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def current_text(self) -> str:
        try:
            return str(self.text_provider() or "").strip()
        except Exception:
            return ""

    def show(self) -> None:
        self._cancel_pending()
        text = self.current_text()
        if not text:
            return
        try:
            if not self.widget.winfo_exists():
                return
        except Exception:
            return

        if self._tip_win is not None:
            self.hide()

        win = tk.Toplevel(self.widget)
        win.wm_overrideredirect(True)
        try:
            win.wm_attributes("-topmost", True)
        except Exception:
            pass

        border = tk.Frame(win, bg="#3a4b5c", bd=0)
        border.pack(fill="both", expand=True)

        lbl = tk.Label(
            border,
            text=text,
            justify="left",
            wraplength=self.wraplength,
            bg="#1d232a",
            fg="#f0f4f8",
            font=("Segoe UI", 9),
            padx=10,
            pady=6,
        )
        lbl.pack(padx=1, pady=1)

        win.update_idletasks()
        tip_w = win.winfo_reqwidth()
        tip_h = win.winfo_reqheight()

        if self._pointer_x is not None and self._pointer_y is not None:
            base_x = self._pointer_x + 14
            base_y = self._pointer_y + 18
        else:
            try:
                base_x = self.widget.winfo_rootx() + 18
                base_y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            except Exception:
                base_x, base_y = 40, 40

        # Avoid clipping off primary screen while preserving negative secondary-monitor coordinates
        try:
            sw = self.widget.winfo_screenwidth()
            sh = self.widget.winfo_screenheight()
            if 0 <= base_x and base_x + tip_w > sw - 8:
                base_x = max(8, base_x - tip_w - 20)
            if 0 <= base_y and base_y + tip_h > sh - 8:
                base_y = max(8, base_y - tip_h - 26)
        except Exception:
            pass

        win.wm_geometry(f"+{int(base_x)}+{int(base_y)}")
        self._tip_win = win
        self._tip_label = lbl

    def hide(self) -> None:
        self._cancel_pending()
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None
            self._tip_label = None


def attach_tooltip(
    widget,
    text_provider: Callable[[], str],
    delay_ms: int = 350,
    wraplength: int = 300,
) -> HoverTooltip:
    """Attach a HoverTooltip to a widget and return the tooltip controller."""
    return HoverTooltip(
        widget=widget,
        text_provider=text_provider,
        delay_ms=delay_ms,
        wraplength=wraplength,
    )
