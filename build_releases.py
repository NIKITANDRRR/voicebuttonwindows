r"""
Build the release bundle from source.

  dist/voicebutton/        onedir bundle: voicebutton.exe + _internal\ (run the exe)
  dist/voicebutton.zip     the same folder zipped — the GitHub Release asset

onedir instead of onefile: onefile unpacked ~280 MB into %TEMP%\_MEIxxxxx on
every start (1.5-2.5 s of copying plus up to 12 s of antivirus scan on a fresh
exe) before the tray icon appeared; onedir starts in ~1.4 s warm.

The app is CPU-only (GigaAM-v4 via onnxruntime) — one build, nothing is patched
in voicebutton.py.

Usage (project venv):
  .venv\\Scripts\\python.exe build_releases.py
  .venv\\Scripts\\python.exe build_releases.py --distpath dist_staging
        # build elsewhere while voicebutton.exe is still running from dist\\
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
NAME = "voicebutton"


def build(dist: Path):
    print(f"\n=== Building {NAME} ===", flush=True)
    subprocess.check_call(
        [str(PY), "-m", "PyInstaller", "voicebutton.spec", "--noconfirm",
         "--distpath", str(dist), "--workpath", str(ROOT / "build" / "pyi")],
        cwd=str(ROOT),
    )
    target = dist / NAME
    if not (target / "voicebutton.exe").exists():
        raise SystemExit(f"build finished but {target}\\voicebutton.exe is missing")
    size_mb = sum(f.stat().st_size for f in target.rglob("*") if f.is_file()) / 1048576
    print(f"Done: {target}  ({size_mb:.0f} MB folder, run {target.name}\\voicebutton.exe)", flush=True)
    zip_path = dist / f"{NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()
    shutil.make_archive(str(dist / NAME), "zip", root_dir=str(dist), base_dir=NAME)
    print(f"Zip:  {zip_path}  ({zip_path.stat().st_size / 1048576:.0f} MB)", flush=True)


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
