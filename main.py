#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_VERSION = "1.0.0"

# When running from source or frozen PyInstaller bundle, ensure package root is importable
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS"))
else:
    _BUNDLE_ROOT = Path(__file__).resolve().parent

if str(_BUNDLE_ROOT) not in sys.path:
    sys.path.insert(0, str(_BUNDLE_ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import DARK_STUDIO_QSS, configure_app_font


def main() -> int:
    if "--version" in sys.argv:
        print(f"SmartMP3Organizer {APP_VERSION}")
        return 0

    self_test = "--self-test" in sys.argv
    if self_test and sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    # Enable crisp High-DPI scaling on Windows and Retina macOS displays
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    qt_args = [a for a in sys.argv if a not in ("--self-test",)]
    app = QApplication(qt_args)
    app.setApplicationName("Smart MP3 Organizer")
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("SmartMP3Tools")

    configure_app_font(app)
    app.setStyleSheet(DARK_STUDIO_QSS)

    window = MainWindow()

    if self_test:
        # Verify core libraries and UI instantiation inside frozen executable
        import certifi
        import mutagen
        import PIL
        import requests

        assert Path(certifi.where()).exists()
        assert mutagen is not None and PIL is not None and requests is not None
        window.show()
        app.processEvents()
        window.close()
        print(f"SELF-TEST OK (SmartMP3Organizer v{APP_VERSION})")
        return 0

    window.show()

    # Optional CLI path argument: `SmartMP3Organizer.exe "C:\Music"`
    cli_paths = [
        Path(arg).expanduser()
        for arg in qt_args[1:]
        if not arg.startswith("-") and Path(arg).expanduser().exists()
    ]
    if cli_paths:
        window.load_paths(cli_paths, replace_existing=True)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
