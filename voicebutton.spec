# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for VoiceButton (папка: voicebutton.exe + _internal).

Папка (onedir), а не onefile: onefile распаковывал ~280 МБ в %TEMP%\_MEIxxxxx
на каждом запуске (1.5–2.5 с, а после проверки Kaspersky — до 12 с паузы до
распаковки). В onedir ничего не распаковывается, старт — как у обычного exe.

The whisper.cpp Vulkan bundle (bin\\whisper-server.exe + ggml*.dll) and the
models are NOT packed: they live next to the exe, so the exe stays small and
models can be swapped without rebuilding.
"""
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

datas, binaries, hiddenimports = [], [], []

for pkg in ("faster_whisper", "ctranslate2", "av", "sounddevice", "pystray", "PIL",
            "onnx_asr", "onnxruntime"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

binaries += collect_dynamic_libs("ctranslate2")

hiddenimports += [
    "keyboard", "pyperclip", "pyautogui",
    "numpy", "onnxruntime",
    "tkinter", "tkinter.ttk", "tkinter.messagebox",
]

a = Analysis(
    ["voicebutton.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "matplotlib", "scipy", "pandas", "IPython", "pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="voicebutton",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="voicebutton",
)
