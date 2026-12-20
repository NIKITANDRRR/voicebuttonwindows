r"""Verify that the native pieces a frozen build needs are inside the bundle.

Usage:
  .venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton [more ...]

A bundle is a onedir FOLDER (voicebutton\voicebutton.exe + _internal\). A path
to the exe inside the folder works too.

Why: the app loads DLLs and data files at RUNTIME that PyInstaller's dependency
scan never sees — onnxruntime -> provider DLL and capability files at session
creation, onnx-asr -> .onnx feature extractors, Silero VAD from assets/. A green
build log says nothing about those. This walks the bundle and asserts they are
packed — and that the removed Whisper/GPU stack did not sneak back in.
"""
import os
import sys

ALWAYS = [
    "onnxruntime_pybind11_state.pyd",
    "onnxruntime_providers_shared.dll",
    "silero_vad_v6.onnx",     # speech_spans VAD (assets/)
    "gigaam_v4.onnx",         # onnx-asr feature extractor for GigaAM v3/v4
]
# located by two substrings: distribution metadata of onnx-asr — its __init__
# reads the version through importlib.metadata at import time
ALWAYS_PAIRS = [("onnx_asr", "dist-info")]
# the CPU-only build must NOT carry the Whisper/GPU stack (~150 MB)
FORBIDDEN = ["ctranslate2", "avcodec-", "faster_whisper", "tokenizers", "hf_xet", "cublas"]


def _bundle(path):
    root = path if os.path.isdir(path) else os.path.dirname(path)
    internal = os.path.join(root, "_internal")
    if not os.path.isdir(internal):
        raise SystemExit(f"{path}: not a onedir bundle (no _internal folder)")
    names = []
    for dirpath, _dirs, files in os.walk(internal):
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), internal)
            names.append(rel.replace(os.sep, "/"))
    # top-level DLLs next to the exe (PyInstaller keeps some there)
    for f in os.listdir(root):
        if f.lower().endswith((".dll", ".pyd")):
            names.append(f)
    return names


def verify(path):
    failed = False
    names = _bundle(path)
    root = path if os.path.isdir(path) else os.path.dirname(path)
    exe = os.path.join(root, "voicebutton.exe")
    size_mb = sum(os.path.getsize(os.path.join(d, f))
                  for d, _s, fs in os.walk(root) for f in fs) / 1048576
    print(f"\n{path}: {size_mb:.0f} MB folder, {len(names)} files")
    if not os.path.exists(exe):
        print("  voicebutton.exe MISSING")
        failed = True
    for n in ALWAYS:
        hit = [x for x in names if n in x]
        print(f"  {n:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    for a, b in ALWAYS_PAIRS:
        hit = [x for x in names if a in x and b in x]
        print(f"  {a + ' ' + b:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    left = [x for x in names if any(c in x.lower() for c in FORBIDDEN)]
    print(f"  {'(CPU-only) Whisper/CUDA absent':34s} {'OK' if not left else 'PRESENT: ' + str(left)}")
    failed |= bool(left)
    return not failed


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    ok = all([verify(p) for p in sys.argv[1:]])
    print("\nOK: all required files bundled" if ok else "\nFAILED: see MISSING above")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
