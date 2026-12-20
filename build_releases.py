r"""
Build the portable release: dist\voicebutton.exe — ONE file.

  dist\voicebutton.exe   the app: run it — no installer, no shortcuts, no
                         registry entries; the GigaAM model (~255 MB) is
                         downloaded on first run into ~/.cache/voicebutton

PyInstaller onefile: the bootloader unpacks the ~128 MB bundle into
%TEMP%\_MEIxxxxxx at start (about 2 s warm; a fresh exe also gets scanned by
the antivirus) and removes the folder on a normal exit. That is the price of a
single file — an onedir bundle (exe + _internal\, 1144 files) starts in ~1.4 s
but is a folder, not a file.

The app is CPU-only (GigaAM-v4 via onnxruntime) — one build, nothing is patched
in voicebutton.py.

Usage (project venv):
  .venv\\Scripts\\python.exe build_releases.py
  .venv\\Scripts\\python.exe build_releases.py --distpath dist_staging
        # build elsewhere while voicebutton.exe is still running from dist\\
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
NAME = "voicebutton"


def build(dist: Path):
    print(f"\n=== Building {NAME}.exe (onefile) ===", flush=True)
    subprocess.check_call(
        [str(PY), "-m", "PyInstaller", "voicebutton.spec", "--noconfirm",
         "--distpath", str(dist), "--workpath", str(ROOT / "build" / "pyi")],
        cwd=str(ROOT),
    )
    exe = dist / f"{NAME}.exe"
    if not exe.exists():
        raise SystemExit(f"build finished but {exe} is missing")
    print(f"Done: {exe}  ({exe.stat().st_size / 1048576:.0f} MB single file)", flush=True)


def main():
    if not PY.exists():
        print(f"ERROR: Python not found at {PY}")
        sys.exit(1)
    argv = sys.argv[1:]
    dist = ROOT / "dist"
    if "--distpath" in argv:
        i = argv.index("--distpath")
        if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
            raise SystemExit("--distpath needs a folder argument")
        dist = Path(argv[i + 1])
        if not dist.is_absolute():
            dist = ROOT / dist
    build(dist)
    print(f"\nBuild complete in {dist}")


if __name__ == "__main__":
    main()
