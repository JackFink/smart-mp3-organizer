# -*- mode: python ; coding: utf-8 -*-
import sys
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

# Include SSL root certificates for online iTunes / MusicBrainz HTTPS requests
datas = collect_data_files("certifi")

# Exclude heavy unused Qt / stdlib modules to keep the single-file executable compact and fast
excludes = [
    "tkinter",
    "_tkinter",
    "unittest",
    "pytest",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetworkAuth",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "certifi",
        "mutagen.mp3",
        "mutagen.id3",
        "PIL.Image",
        "PIL.ImageOps",
        "core.models",
        "core.tag_manager",
        "core.online_search",
        "core.organizer",
        "ui.theme",
        "ui.widgets",
        "ui.dialogs",
        "ui.main_window",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Single-file executable (--onefile, GUI mode with no background console window)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SmartMP3Organizer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# On macOS, also wrap the single-file executable inside a native double-clickable .app bundle
if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="SmartMP3Organizer.app",
        icon=None,
        bundle_identifier="com.smartmp3tools.organizer",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleDisplayName": "Smart MP3 Organizer",
            "CFBundleShortVersionString": "1.0.0",
        },
    )
