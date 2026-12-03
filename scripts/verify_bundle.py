# Verify that CUDA runtime DLLs are packed inside a PyInstaller one-file exe.
# Usage: .venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton-medium.exe
#
# Why: ctranslate2 loads cuBLAS lazily (LoadLibrary at the first transcribe),
# so PyInstaller's dependency scan never sees it and a green build log says
# nothing about the DLLs the app needs at runtime. This reads the CArchive
# TOC and asserts the required native DLLs are packed.
import sys

from PyInstaller.archive.readers import CArchiveReader

path = sys.argv[1]
r = CArchiveReader(path)
# toc is a dict: name -> (position, compressed, uncompressed, cipherflag, type)
names = list(r.toc.keys())
print(f"{path}: {len(names)} entries in CArchive TOC")

need = ["cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll",
        "ctranslate2.dll"]
missing = [n for n in need if not any(n in x for x in names)]
for n in need:
    hit = [x for x in names if n in x]
    print(f"  {n:22s} {'OK' if hit else 'MISSING'}")

# anything else CUDA-ish that snuck in
extra = [x for x in names if any(k in x.lower() for k in
                                  ("cudnn", "nvrtc", "nvblas"))
         and "cudart" not in x.lower()]
if extra:
    print("  extra CUDA entries:", extra)

if missing:
    print(f"FAILED: {missing} not bundled")
    sys.exit(1)
print("OK: all required DLLs bundled")
