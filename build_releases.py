"""
Build the release EXEs from ONE source. The variants differ only by what this
script patches before each PyInstaller run (and restores afterwards):

  dist/voicebutton-cpu.exe     THE build, recommended everywhere: GigaAM-v4 engine
                               (Russian + English) on any x64 CPU, no GPU needed,
                               no CUDA runtime inside (100 MB)
  dist/voicebutton-medium.exe  for NVIDIA owners who prefer Whisper: medium on CUDA,
                               any language, with the CUDA runtime bundled (~790 MB)

In git there is nothing to branch: one commit, one tag, one GitHub Release
with the EXEs attached. (large-v3 is still selectable in the tray "Model" menu
of the GPU build; it is not shipped as a separate file any more.)

Usage (project venv):
  .venv\\Scripts\\python.exe build_releases.py                  # both
  .venv\\Scripts\\python.exe build_releases.py cpu              # builds whose name contains "cpu"
  .venv\\Scripts\\python.exe build_releases.py --distpath dist_staging
        # build elsewhere while voicebutton-medium.exe is still running from dist\\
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

# name, MODEL_SIZE, ENGINE (code default before the ini), output file, spec variant
BUILDS = [
    ("cpu",    "medium",    "gigaam", "voicebutton-cpu.exe",    "cpu"),
    ("medium", "medium",    "auto",   "voicebutton-medium.exe", "gpu"),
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
    built, target = dist / "voicebutton.exe", dist / out_name
    if target.exists():
        try:
            target.unlink()
        except PermissionError:
            raise SystemExit(
                f"{target} is running — close VoiceButton (tray → Exit) and rebuild, "
                f"or build elsewhere with --distpath") from None
    shutil.move(str(built), str(target))
    print(f"Done: {target}  ({target.stat().st_size / 1048576:.0f} MB)", flush=True)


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
