"""Verify that the native pieces a frozen build needs are inside the exe.

Usage:
  .venv\\Scripts\\python.exe scripts\\verify_bundle.py dist\\voicebutton-cpu.exe [more.exe ...]

Why: the app loads DLLs and data files at RUNTIME that PyInstaller's dependency
scan never sees — ctranslate2 -> cuBLAS at the first transcribe, onnxruntime ->
provider DLL and capability files at session creation, onnx-asr -> .onnx
feature extractors. A green build log says nothing about those. This reads the
CArchive TOC and asserts they are packed.

The variant comes from the file name (*-cpu.exe = CPU release):
  every build  ctranslate2.dll, onnxruntime core, silero VAD, GigaAM feature extractor,
               _portaudiowpatch.*.pyd (WASAPI loopback for the online-meeting capture)
  GPU builds   cublas64_12.dll, cublasLt64_12.dll, cudart64_12.dll
  CPU build    none of the CUDA DLLs (that is what makes it 6x smaller)
"""
import os
import sys

from PyInstaller.archive.readers import CArchiveReader

ALWAYS = [
    "ctranslate2.dll",
    "onnxruntime_pybind11_state.pyd",
    "onnxruntime_providers_shared.dll",
    "silero_vad_v6.onnx",     # faster-whisper VAD (Whisper path + GigaAM speech_spans)
    "gigaam_v4.onnx",         # onnx-asr feature extractor for GigaAM v3/v4
    "_portaudiowpatch",       # PyAudioWPatch C extension: static PortAudio with WASAPI loopback (F2)
]
# located by two substrings: distribution metadata of onnx-asr — its __init__
# reads the version through importlib.metadata at import time
ALWAYS_PAIRS = [("onnx_asr", "dist-info")]
CUDA = ["cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll"]


def verify(path):
    failed = False
    r = CArchiveReader(path)
    names = list(r.toc.keys())
    size_mb = os.path.getsize(path) / 1048576
    is_cpu = os.path.basename(path).lower().endswith("-cpu.exe")
    print(f"\n{path}: {size_mb:.0f} MB, {len(names)} entries in CArchive TOC, "
          f"variant={'cpu' if is_cpu else 'gpu'}")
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
