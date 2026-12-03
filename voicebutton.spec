# -*- mode: python ; coding: utf-8 -*-
import glob
import os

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
            "  .venv\\Scripts\\pip install "
            "nvidia-cublas-cu12==12.4.5.8 nvidia-cuda-runtime-cu12==12.4.127"
        )
    return (hits[0], '.')


cuda_binaries = [
    _nvidia_dll('cublas64_12.dll'),
    _nvidia_dll('cublasLt64_12.dll'),
    _nvidia_dll('cudart64_12.dll'),
]

a = Analysis(
    ['voicebutton.py'],
    pathex=[],
    binaries=cuda_binaries,
    datas=[
        (os.path.join(SPECPATH, '.venv', 'Lib', 'site-packages', 'faster_whisper', 'assets'), 'faster_whisper\\assets'),
    ],
    hiddenimports=[
        'faster_whisper',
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
    ],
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
    a.binaries,
    a.datas,
    [],
    name='voicebutton',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=['cublas64_12.dll', 'cublasLt64_12.dll', 'cudart64_12.dll'],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
