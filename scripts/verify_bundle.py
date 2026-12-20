r"""Verify that the native pieces a frozen build needs are inside the bundle.

Usage:
  .venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton-cpu [more ...]

A bundle is a onedir FOLDER (voicebutton-cpu\voicebutton.exe + _internal\).
A path to the exe inside the folder works too; a onefile .exe from an older
build is still accepted (its CArchive TOC is read instead).

Why: the app loads DLLs and data files at RUNTIME that PyInstaller's dependency
scan never sees — ctranslate2 -> cuBLAS at the first transcribe, onnxruntime ->
provider DLL and capability files at session creation, onnx-asr -> .onnx
feature extractors. A green build log says nothing about those. This walks the
bundle and asserts they are packed.

The variant comes from the name (*-cpu = CPU release):
  every build  ctranslate2.dll, onnxruntime core, silero VAD, GigaAM feature extractor
  GPU builds   cublas64_12.dll, cublasLt64_12.dll, cudart64_12.dll
  CPU build    none of the CUDA DLLs (that is what makes it 6x smaller)
"""
import os
import sys

ALWAYS = [
    "ctranslate2.dll",
    "onnxruntime_pybind11_state.pyd",
    "onnxruntime_providers_shared.dll",
    "silero_vad_v6.onnx",     # faster-whisper VAD (Whisper path + GigaAM speech_spans)
    "gigaam_v4.onnx",         # onnx-asr feature extractor for GigaAM v3/v4
]
# located by two substrings: distribution metadata of onnx-asr — its __init__
# reads the version through importlib.metadata at import time
ALWAYS_PAIRS = [("onnx_asr", "dist-info")]
CUDA = ["cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll"]


def _bundle(path):
    """(names, folder?) for a onedir folder, its exe, or a onefile exe."""
    root = path if os.path.isdir(path) else os.path.dirname(path)
    internal = os.path.join(root, "_internal")
    if os.path.isdir(internal):
        names = []
        for dirpath, _dirs, files in os.walk(internal):
            for f in files:
                rel = os.path.relpath(os.path.join(dirpath, f), internal)
                names.append(rel.replace(os.sep, "/"))
        # top-level DLLs next to the exe (PyInstaller keeps some there)
        for f in os.listdir(root):
            if f.lower().endswith((".dll", ".pyd")):
                names.append(f)
        return names, True
    from PyInstaller.archive.readers import CArchiveReader
    return list(CArchiveReader(path).toc.keys()), False


def verify(path):
    failed = False
    names, is_folder = _bundle(path)
    if is_folder:
        exe = os.path.join(path, "voicebutton.exe")
        size_mb = sum(os.path.getsize(os.path.join(d, f))
                      for d, _s, fs in os.walk(path) for f in fs) / 1048576
        what = f"{size_mb:.0f} MB folder, {len(names)} files"
    else:
        size_mb = os.path.getsize(path) / 1048576
        what = f"{size_mb:.0f} MB, {len(names)} entries in CArchive TOC"
    is_cpu = "-cpu" in os.path.basename(os.path.normpath(path)).lower()
    print(f"\n{path}: {what}, variant={'cpu' if is_cpu else 'gpu'}")
    if is_folder and not os.path.exists(exe):
        print("  voicebutton.exe MISSING")
        failed = True
    need = ALWAYS + ([] if is_cpu else CUDA)
    for n in need:
        hit = [x for x in names if n in x]
        print(f"  {n:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    for a, b in ALWAYS_PAIRS:
        hit = [x for x in names if a in x and b in x]
        print(f"  {a + ' ' + b:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    if is_cpu:
        left = [x for x in names if any(c in x for c in CUDA) or "cudnn" in x.lower()]
        print(f"  {'(CPU build) CUDA DLLs absent':34s} {'OK' if not left else 'PRESENT: ' + str(left)}")
        failed |= bool(left)
    extra = [x for x in names if "nvrtc" in x.lower() or "nvblas" in x.lower()]
    if extra:
        print("  unexpected CUDA entries:", extra)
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
