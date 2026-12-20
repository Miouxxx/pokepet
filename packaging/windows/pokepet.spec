# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Pokepet Windows desktop app (onedir, windowed, lean Qt6)."""

from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent.parent
ICON_PATH = SPEC_DIR / "pokepet.ico"
ENTRY_SCRIPT = SPEC_DIR / "pokepet_entry.py"

EXCLUDED_MODULES = [
    # Heavy unused PySide6 modules
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtLocation",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtXml",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    # Linux-only / dev / scientific modules
    "cairo",
    "gi",
    "tkinter",
    "_tkinter",
    "pytest",
    "_pytest",
    "unittest",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
]

HIDDEN_IMPORTS = [
    "pokepet.cli",
    "pokepet.engine",
    "pokepet.gui",
    "pokepet.gui.app",
    "pokepet.gui.launcher",
    "pokepet.gui.wizard",
    "pokepet.sprite_setup",
    "pokepet.platform.windows",
    "pokepet.platform.windows.engine",
    "pokepet.platform.windows.menu",
    "pokepet.platform.windows.render",
    "pokepet.platform.windows.system",
    "pokepet.platform.linux.engine",
    "psutil",
]

# Drop unused large Qt6 binaries pulled transitively by PySide6 hooks
_DROP_BINARY_PREFIXES = (
    "qt6qml",
    "qt6quick",
    "qt6pdf",
    "qt6webengine",
    "qt6multimedia",
    "qt6charts",
    "qt6svg",
    "qt6sql",
    "qt6network",
    "qt6opengl",
    "qt6designer",
    "qt6help",
    "qt6bluetooth",
    "qt6positioning",
    "qt6sensors",
    "qt6serial",
    "qt6test",
    "qt6xml",
    "qt63d",
    "qt6virtualkeyboard",
    "opengl32sw",
    "d3dcompiler_47",
)

a = Analysis(
    [str(ENTRY_SCRIPT)],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=[(str(REPO_ROOT / "LICENSE"), ".")],
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=0,
)


def _keep_entry(entry):
    name = Path(entry[0]).name.lower()
    return not any(name.startswith(pref) for pref in _DROP_BINARY_PREFIXES)


a.binaries = [b for b in a.binaries if _keep_entry(b)]
a.datas = [d for d in a.datas if _keep_entry(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Pokepet",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Pokepet",
)
