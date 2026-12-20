# -*- mode: python ; coding: utf-8 -*-
import glob
import os

from PyInstaller.utils.hooks import (
    copy_metadata,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

# VOICEBUTTON_VARIANT=cpu builds the CPU release: GigaAM engine by default and
# NO CUDA runtime in the bundle (~0.5 GB smaller). Any other value (or unset)
# builds the GPU release with the CUDA runtime below. Set by build_releases.py.
CPU_VARIANT = os.environ.get("VOICEBUTTON_VARIANT", "").lower() == "cpu"

# ── CUDA 12 runtime DLLs ──────────────────────────────────────────────────
# ctranslate2 loads cuBLAS LAZILY (at first transcribe, not at import), so
# PyInstaller's dependency scanner never sees it: a build without these DLLs
# starts fine (tray green, model loaded) but the FIRST F9 transcription dies
# with "Library cublas64_12.dll is not found" — and the exception used to
# kill the keyboard-hook thread (fixed in voicebutton.py as well).
# cublas64_12.dll statically imports cublasLt64_12.dll; ctranslate2.dll
# imports cudart64_12.dll. cuDNN is not needed (verified on RTX 4070).
def _nvidia_dll(name):
    hits = glob.glob(os.path.join(SPECPATH, '.venv', 'Lib', 'site-packages',
                                  'nvidia', '*', 'bin', name))
    if not hits:
        raise RuntimeError(
            f"{name} not found in .venv. Install with:\n"
            "  .venv\\\\Scripts\\pip install "
            "nvidia-cublas-cu12==12.4.5.8 nvidia-cuda-runtime-cu12==12.4.127"
        )
    return (hits[0], '.')


cuda_binaries = [] if CPU_VARIANT else [
    _nvidia_dll('cublas64_12.dll'),
    _nvidia_dll('cublasLt64_12.dll'),
    _nvidia_dll('cudart64_12.dll'),
]

# ── onnxruntime (GigaAM engine) ───────────────────────────────────────────
# The same trap as cuBLAS, one layer down: onnxruntime loads
# onnxruntime_providers_shared.dll and reads its capability files when a
# session is created — at runtime, invisible to the dependency scanner.
# onnx-asr ships its feature extractors as .onnx/.npz data files
# (preprocessors/data/gigaam_v4.onnx is the one GigaAM-v4 needs). Its
# __init__ also asks importlib.metadata for its own version at import time —
# without the dist-info the frozen app dies with
# "PackageNotFoundError: onnx-asr" the moment the engine loads (seen 14.12.2026).
onnx_binaries = collect_dynamic_libs("onnxruntime")
onnx_datas = (collect_data_files("onnxruntime") + collect_data_files("onnx_asr")
              + copy_metadata("onnx-asr"))

a = Analysis(
    ['voicebutton.py'],
    pathex=[],
    binaries=cuda_binaries + onnx_binaries,
    datas=[
        (os.path.join(SPECPATH, '.venv', 'Lib', 'site-packages', 'faster_whisper', 'assets'), 'faster_whisper\\assets'),
    ] + onnx_datas,
    hiddenimports=[
        'faster_whisper',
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
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    upx_exclude=['cublas64_12.dll', 'cublasLt64_12.dll', 'cudart64_12.dll',
                 'onnxruntime.dll', 'onnxruntime_providers_shared.dll',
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
    upx_exclude=['cublas64_12.dll', 'cublasLt64_12.dll', 'cudart64_12.dll',
                 'onnxruntime.dll', 'onnxruntime_providers_shared.dll',
                 'onnxruntime_pybind11_state.pyd'],
    name='voicebutton',
)
