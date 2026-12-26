"""Verify that the native pieces a frozen build needs are inside the exe.

Usage:
  .venv\\Scripts\\python.exe scripts\\verify_bundle.py dist\\voicebutton-cpu.exe [more.exe ...]

Why: the app loads DLLs and data files at RUNTIME that PyInstaller's dependency
scan never sees — ctranslate2 -> cuBLAS at the first transcribe, onnxruntime ->
provider DLL and capability files at session creation, onnx-asr -> .onnx
feature extractors. A green build log says nothing about those. This reads the
CArchive TOC and asserts they are packed.

The variant comes from the file name:
  every build      onnxruntime core, silero VAD (own ORT session for GigaAM), GigaAM feature extractor
  cpu / medium     + ctranslate2.dll, _portaudiowpatch.*.pyd (WASAPI loopback for the online-meeting capture)
  medium (GPU)     + cublas64_12.dll, cublasLt64_12.dll, cudart64_12.dll
  cpu              none of the CUDA DLLs (that is what makes it 6x smaller)
  lite             none of the above: no CUDA, no ctranslate2, no faster_whisper, no PyAV,
                  no loopback — and that absence is asserted, not assumed
"""
import os
import re
import sys

from PyInstaller.archive.readers import CArchiveReader

ALWAYS = [
    "onnxruntime.dll",        # ORT core (H29: it was missing from this list)
    "onnxruntime_pybind11_state.pyd",
    "onnxruntime_providers_shared.dll",
    "silero_vad_v6.onnx",     # Silero VAD: our own ORT session (GigaAM speech_spans) + Whisper's vad_filter
    "gigaam_v4.onnx",         # onnx-asr feature extractor for GigaAM v3/v4
]
FULL_ONLY = [
    "ctranslate2.dll",        # faster-whisper: the Whisper engine + mp3/m4a decoding
    "_portaudiowpatch",       # PyAudioWPatch C extension: static PortAudio with WASAPI loopback (F2)
]
# must be absent from the Lite bundle (the PyAV package shows up as "av\\..." and "av-<ver>.dist-info")
LITE_ABSENT = ["ctranslate2", "faster_whisper", "_portaudiowpatch", "pyaudiowpatch"]
# located by two substrings: distribution metadata of onnx-asr — its __init__
# reads the version through importlib.metadata at import time
ALWAYS_PAIRS = [("onnx_asr", "dist-info")]
CUDA = ["cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll"]


def _is_av(name):
    p = name.replace("/", "\\").lower()
    return p == "av" or p.startswith("av\\") or bool(re.match(r"av-[\d.]+\.dist-info", p))


def _expected_ort_version():
    try:
        from importlib.metadata import version
        return version("onnxruntime")
    except Exception:
        return None


def verify(path):
    failed = False
    r = CArchiveReader(path)
    names = list(r.toc.keys())
    size_mb = os.path.getsize(path) / 1048576
    base = os.path.basename(path).lower()
    is_cpu = base.endswith("-cpu.exe")
    is_lite = base.endswith("-lite.exe")
    variant = "lite" if is_lite else ("cpu" if is_cpu else "gpu")
    print(f"\n{path}: {size_mb:.0f} MB, {len(names)} entries in CArchive TOC, variant={variant}")
    need = ALWAYS + ([] if is_lite else FULL_ONLY) + ([] if (is_cpu or is_lite) else CUDA)
    for n in need:
        hit = [x for x in names if n in x]
        print(f"  {n:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    for a, b in ALWAYS_PAIRS:
        hit = [x for x in names if a in x and b in x]
        print(f"  {a + ' ' + b:34s} {'OK' if hit else 'MISSING'}")
        failed |= not hit
    # H29: the DLL's OWN version string must match the venv's onnxruntime — a
    # stale PyInstaller cache shipped 1.26 once while requirements said 1.32
    want = _expected_ort_version()
    ort_names = [x for x in names if x.replace("\\", "/").rsplit("/", 1)[-1] == "onnxruntime.dll"]
    if want and ort_names:
        try:
            okv = want.encode() in r.extract(ort_names[0])
        except Exception:
            okv = False
        print(f"  {'onnxruntime.dll version':34s} {want + ' OK' if okv else 'MISMATCH (expected ' + want + ')'}")
        failed |= not okv
    if is_cpu or is_lite:
        left = [x for x in names if any(c in x for c in CUDA) or "cudnn" in x.lower()]
        label = "(Lite build) CUDA DLLs absent" if is_lite else "(CPU build) CUDA DLLs absent"
        print(f"  {label:34s} {'OK' if not left else 'PRESENT: ' + str(left)}")
        failed |= bool(left)
    if is_lite:
        left = [x for x in names if any(s in x.lower() for s in LITE_ABSENT) or _is_av(x)]
        print(f"  {'(Lite build) whisper/PyAV/loopback absent':34s} "
              f"{'OK' if not left else 'PRESENT: ' + str(left[:4])}")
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
