"""
Build the release bundles from ONE source. The variants differ only by what
this script patches before each PyInstaller run (and restores afterwards):

  dist/voicebutton-cpu/       THE build, recommended everywhere: GigaAM-v4 engine
                              (Russian + English) on any x64 CPU, no GPU needed,
                              no CUDA runtime inside
  dist/voicebutton-medium/    for NVIDIA owners who prefer Whisper: medium on CUDA,
                              any language, with the CUDA runtime bundled

Both are onedir bundles (voicebutton.exe + _internal\\, run voicebutton.exe):
onefile unpacked ~280 MB into %TEMP%\\_MEIxxxxx on every start — 1.5-2.5 s of
copying plus up to 12 s of antivirus scan on a fresh exe before the tray icon
appeared. The script also packs each folder into <name>.zip — that zip is what
a GitHub Release asset should be.

In git there is nothing to branch: one commit, one tag, one GitHub Release
with the zips attached. (large-v3 is still selectable in the tray "Model" menu
of the GPU build; it is not shipped as a separate file any more.)

Usage (project venv):
  .venv\\Scripts\\python.exe build_releases.py                  # both
  .venv\\Scripts\\python.exe build_releases.py cpu              # builds whose name contains "cpu"
  .venv\\Scripts\\python.exe build_releases.py --distpath dist_staging
        # build elsewhere while voicebutton.exe is still running from dist\\
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
SRC = ROOT / "voicebutton.py"

# name, MODEL_SIZE, ENGINE (code default before the ini), output folder, spec variant
BUILDS = [
    ("cpu",    "medium",    "gigaam", "voicebutton-cpu",    "cpu"),
    ("medium", "medium",    "auto",   "voicebutton-medium", "gpu"),
]


def patch_setting(name: str, value: str) -> str:
    """Set `NAME = "..."` in voicebutton.py, return the previous value."""
    text = SRC.read_text(encoding="utf-8")
    m = re.search(rf'^{name}\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise RuntimeError(f"{name} not found in voicebutton.py")
    SRC.write_text(
        re.sub(rf'^{name}\s*=\s*"[^"]+"', f'{name} = "{value}"', text, count=1, flags=re.MULTILINE),
        encoding="utf-8",
    )
    return m.group(1)


def build(out_name: str, variant: str, dist: Path):
    print(f"\n=== Building {out_name} (variant={variant}) ===", flush=True)
    env = dict(os.environ, VOICEBUTTON_VARIANT=variant)
    # a workpath per variant: PyInstaller's incremental cache does not know
    # about the env var, so CPU and GPU analyses must never share a folder
    subprocess.check_call(
        [str(PY), "-m", "PyInstaller", "voicebutton.spec", "--noconfirm",
         "--distpath", str(dist), "--workpath", str(ROOT / "build" / f"pyi-{variant}")],
        cwd=str(ROOT), env=env,
    )
    built, target = dist / "voicebutton", dist / out_name
    if target.exists():
        try:
            shutil.rmtree(target)
        except PermissionError:
            raise SystemExit(
                f"{target} is in use — close VoiceButton (tray → Exit) and rebuild, "
                f"or build elsewhere with --distpath") from None
    shutil.move(str(built), str(target))
    size_mb = sum(f.stat().st_size for f in target.rglob("*") if f.is_file()) / 1048576
    print(f"Done: {target}  ({size_mb:.0f} MB folder, run {target.name}\\voicebutton.exe)", flush=True)
    zip_path = dist / f"{out_name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    shutil.make_archive(str(dist / out_name), "zip", root_dir=str(dist), base_dir=out_name)
    print(f"Zip:  {zip_path}  ({zip_path.stat().st_size / 1048576:.0f} MB)", flush=True)


def current(name: str) -> str:
    """Current `NAME = "..."` value in voicebutton.py."""
    m = re.search(rf'^{name}\s*=\s*"([^"]+)"', SRC.read_text(encoding="utf-8"), re.MULTILINE)
    if not m:
        raise RuntimeError(f"{name} not found in voicebutton.py")
    return m.group(1)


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
        del argv[i:i + 2]
    wanted = [a.lower() for a in argv if not a.startswith("--")]
    builds = [b for b in BUILDS if not wanted or any(w in b[0] or w in b[3].lower() for w in wanted)]
    if not builds:
        raise SystemExit(f"No build matches {wanted}. Known: {[b[0] for b in BUILDS]}")

    restore = {name: current(name) for name in ("MODEL_SIZE", "ENGINE")}
    try:
        for _name, model, eng, out_name, variant in builds:
            patch_setting("MODEL_SIZE", model)
            patch_setting("ENGINE", eng)
            build(out_name, variant, dist)
    finally:
        for name, value in restore.items():
            patch_setting(name, value)
    print(f"\nAll builds complete in {dist}  (restored {restore})")


if __name__ == "__main__":
    main()
