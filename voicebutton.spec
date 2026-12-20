# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import (
    copy_metadata,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

# ── onnxruntime (the GigaAM engine) ───────────────────────────────────────
# onnxruntime loads onnxruntime_providers_shared.dll and reads its capability
# files when a session is created — at runtime, invisible to the dependency
# scanner. onnx-asr ships its feature extractors as .onnx/.npz data files
# (preprocessors/data/gigaam_v4.onnx is the one GigaAM-v4 needs). Its
# __init__ also asks importlib.metadata for its own version at import time —
# without the dist-info the frozen app dies with
# "PackageNotFoundError: onnx-asr" the moment the engine loads.
onnx_binaries = collect_dynamic_libs("onnxruntime")
onnx_datas = (collect_data_files("onnxruntime") + collect_data_files("onnx_asr")
              + copy_metadata("onnx-asr"))

a = Analysis(
    ['voicebutton.py'],
    pathex=[],
    binaries=onnx_binaries,
    datas=[
        # Silero VAD (speech_spans) — 1.2 MB model, read from assets/ at runtime
        (os.path.join(SPECPATH, 'assets', 'silero_vad_v6.onnx'), 'assets'),
    ] + onnx_datas,
    hiddenimports=[
        'onnx_asr',
        'onnxruntime',
        'huggingface_hub',
        'keyboard',
        'sounddevice',
        'numpy',
        'pyautogui',
        'pyperclip',
        'pystray',
        'PIL',
        'PIL.Image',
        'PIL.ImageDraw',
        'ctypes',
        'threading',
    ] + collect_submodules("onnx_asr"),
    # The Whisper/GPU stack is gone from the project — keep any dependency from
    # dragging it back in (it was ~150 MB of the bundle: ctranslate2, PyAV,
    # tokenizers, hf_xet, faster_whisper).
    excludes=['faster_whisper', 'ctranslate2', 'av', 'tokenizers', 'hf_xet', 'torch'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,   # onedir: DLLs/data go to _internal, not inside the exe
    name='voicebutton',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=['onnxruntime.dll', 'onnxruntime_providers_shared.dll',
                 'onnxruntime_pybind11_state.pyd'],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# onedir bundle: dist\voicebutton\voicebutton.exe + dist\voicebutton\_internal\.
# onefile unpacked ~280 MB into %TEMP%\_MEIxxxxx on EVERY start (1.5-2.5 s of
# copying, plus up to 12 s of antivirus scan on a fresh exe) before the tray
# icon appeared. With onedir the start is ~1.4 s warm / ~8 s cold.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=['onnxruntime.dll', 'onnxruntime_providers_shared.dll',
                 'onnxruntime_pybind11_state.pyd'],
    name='voicebutton',
)
