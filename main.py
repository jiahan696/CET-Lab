"""Application entry point.

Run in development:
    flet run main.py

Package for Windows:
    flet pack main.py --name CET-Glass-Lab ...
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import flet as ft

from cetapp.app import main as app_main


def _use_bundled_flet_view() -> None:
    """Launch the desktop client shipped inside the PyInstaller bundle.

    Without this, Flet falls back to ~/.flet/client and, on a clean VM with no
    cache, tries to download the client from GitHub at startup. Offline VMs
    then crash with WinError 10061 before the first frame is shown.
    """
    if not getattr(sys, "frozen", False):
        return
    meipass = getattr(sys, "_MEIPASS", "")
    if not meipass:
        return
    view_dir = Path(meipass) / "flet_desktop" / "app" / "flet"
    if (view_dir / "flet.exe").is_file():
        os.environ.setdefault("FLET_VIEW_PATH", str(view_dir))


def main(page: ft.Page) -> None:
    app_main(page)


if __name__ == "__main__":
    _use_bundled_flet_view()
    ft.run(main, assets_dir="assets")
