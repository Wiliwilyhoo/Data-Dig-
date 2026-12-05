"""Entry point for the Bank Job Scraper desktop GUI with zero-setup dependency bootstrap."""

from __future__ import annotations

import importlib.metadata
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CORE_BOOTSTRAP_PACKAGES = (
    "customtkinter",
    "beautifulsoup4",
    "lxml",
    "pandas",
    "pyarrow",
    "PyYAML",
    "httpx",
    "curl_cffi",
    "openpyxl",
)


def _find_missing_core_packages() -> list[str]:
    missing: list[str] = []
    for pkg in CORE_BOOTSTRAP_PACKAGES:
        try:
            importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            missing.append(pkg)
    return missing


def _ensure_dependencies_interactive() -> bool:
    missing = _find_missing_core_packages()
    if not missing:
        return True

    req_file = ROOT / "requirements.txt"
    msg = (
        f"Thiếu {len(missing)} thư viện cần thiết: {', '.join(missing)}.\n"
        f"Missing {len(missing)} required packages.\n\n"
        "Bạn có muốn tự động cài đặt từ requirements.txt ngay bây giờ không?\n"
        "Install requirements.txt automatically now?"
    )
    should_install = False
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        should_install = messagebox.askyesno("Bank Job Scraper — Setup", msg)
        root.destroy()
    except Exception:
        print(msg)
        ans = input("Install now? [Y/n]: ").strip().lower()
        should_install = ans in ("", "y", "yes")

    if not should_install:
        return False

    print(f"Installing dependencies from {req_file}...", flush=True)
    rc = subprocess.call([sys.executable, "-m", "pip", "install", "-r", str(req_file)])
    if rc != 0:
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Install Failed / Cài đặt thất bại",
                "pip install failed. Check internet connection or run:\npip install -r requirements.txt",
            )
            root.destroy()
        except Exception:
            pass
        return False
    return True


def setup_logging(log_dir: Path | str) -> logging.Logger:
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_path / f"scraper_{ts}.log"

    logger = logging.getLogger("bank_job_scraper")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter("%(asctime)s | %(message)s", "%H:%M:%S"))
        logger.addHandler(fh)
        logger.addHandler(ch)
    return logger


def main() -> None:
    os.chdir(ROOT)
    if not _ensure_dependencies_interactive():
        sys.exit(1)

    import customtkinter as ctk

    logger = setup_logging(ROOT / "logs")
    logger.info("Bank Job Scraper GUI starting...")

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    from gui.app import App

    app = App()
    app.mainloop()
    logger.info("Application closed.")


if __name__ == "__main__":
    main()
