#!/usr/bin/env python3
"""Ворота конвейера delivery-pipeline для VoiceButton (PyInstaller + whisper.cpp/Vulkan/GigaAM).

    python scripts/gate.py            все этапы → verification/<UTC>/gate.json + verification/latest.json
    python scripts/gate.py --check    быстро: свежи ли ворота для текущего дерева (код 0/1)
    python scripts/gate.py --only syntax,build,probe,version

Этапы (каждый обязан быть PASS):
  syntax   — py_compile voicebutton.py, deploy.py, make_dist.py; APP_VERSION/APP_BUILD из исходника;
  build    — .venv\\Scripts\\pyinstaller.exe voicebutton.spec --noconfirm → dist\\voicebutton.exe (свежий),
             затем deploy.py → voicebutton.exe рядом с bin/models (sha совпадает с dist), VERSION.txt;
  probe    — voicebutton.exe --probe --wav test_16k.wav: rc=0, probe-result.txt содержит ту же
             версию/штамп сборки, движок загружен, непустой текст расшифровки (строка «>> …»);
  version  — VERSION.txt == «APP_VERSION (APP_BUILD)»; папка поставки ..\\VoiceButton-dist
             (если есть) совпадает с собранным exe и VERSION.txt (иначе — обновить make_dist.py).

Не-git каталог: отпечаток дерева — sha256 файлов исходных типов (include_ext), исключая
каталоги артефактов (.venv, build, dist, bin, models, verification) и voicebutton.ini /
probe-result.txt; тот же алгоритм в хуке Hermes pipeline_gate.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFICATION = ROOT / "verification"
LATEST = VERIFICATION / "latest.json"
PY = sys.executable
WAV = "test_16k.wav"

FP_EXCLUDE_DIRS_DEFAULT = frozenset({
    ".git", ".hg", ".svn", "verification", "__pycache__", ".venv", "venv", "env",
    "node_modules", ".vs", "obj", "bin", "dist", "build", "Release", "Debug",
    ".pytest_cache", ".mypy_cache", ".idea", ".vscode",
})
FP_INCLUDE_EXT_DEFAULT = frozenset({
    ".py", ".cs", ".cpp", ".c", ".h", ".hpp", ".rc", ".rc2", ".idl", ".def", ".md",
    ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".spec", ".cmd",
    ".bat", ".ps1", ".sh", ".vcxproj", ".filters", ".props", ".sln", ".xml",
    ".html", ".js", ".css", ".ts", ".example",
})
FP_EXCLUDE_FILES_DEFAULT = frozenset({"probe-result.txt"})


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(cmd: list[str], timeout: int = 900, env: dict | None = None, cwd: Path = ROOT) -> tuple[int, str, float]:
    started = time.time()
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env, shell=False)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), time.time() - started
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or "") if isinstance(ex.stdout, str) else ""
        return 124, out + f"\n[timeout {timeout}s]", time.time() - started
    except OSError as ex:
        return 127, f"{type(ex).__name__}: {ex}", time.time() - started


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def marker_cfg() -> dict:
    try:
        data = json.loads((ROOT / ".hermes-pipeline.json").read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def delivery_dir() -> Path:
    """Папка поставки, которую запускает пользователь: delivery_dir из .hermes-pipeline.json,
    иначе соседняя ..\\VoiceButton-dist."""
    cfg = marker_cfg()
    d = cfg.get("delivery_dir")
    return Path(d) if d else (ROOT.parent / "VoiceButton-dist")


def fingerprint() -> tuple[str, str]:
    """То же, что в хуке Hermes: sha256 содержимого файлов исходных типов (каталог не git)."""
    cfg = marker_cfg()
    fp_cfg = cfg.get("fingerprint") if isinstance(cfg.get("fingerprint"), dict) else {}
    exclude_dirs = set(FP_EXCLUDE_DIRS_DEFAULT) | set(fp_cfg.get("exclude_dirs") or [])
    include_ext = set(FP_INCLUDE_EXT_DEFAULT) | {str(e).lower() for e in (fp_cfg.get("include_ext") or [])}
    exclude_files = set(FP_EXCLUDE_FILES_DEFAULT) | set(fp_cfg.get("exclude_files") or [])
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in exclude_dirs)
        for name in sorted(filenames):
            if name in exclude_files:
                continue
            if os.path.splitext(name)[1].lower() not in include_ext:
                continue
            path = Path(dirpath) / name
            rel = path.relative_to(ROOT).as_posix()
            h.update(rel.encode("utf-8", "surrogateescape"))
            h.update(b"\0")
            try:
                h.update(hashlib.sha256(path.read_bytes()).digest())
            except OSError:
                h.update(b"<missing>")
            h.update(b"\n")
    return "", h.hexdigest()[:32]


class Stage:
    def __init__(self, stage_id: str):
        self.id = stage_id
        self.status = "PASS"
        self.summary = ""
        self.log: str | None = None
        self.checks: list[dict] = []
        self.notes: list[dict] = []
        self.seconds = 0.0

    def check(self, cid: str, ok: bool, detail: str = ""):
        self.checks.append({"id": cid, "ok": bool(ok), "detail": detail})
        if not ok:
            self.status = "FAIL"

    def info(self, cid: str, ok: bool, detail: str = ""):
        """Информационная заметка: не влияет на вердикт (печатается как INFO)."""
        self.notes.append({"id": cid, "ok": bool(ok), "detail": detail})

    def to_dict(self) -> dict:
        data = {"id": self.id, "status": self.status, "summary": self.summary, "seconds": round(self.seconds, 1)}
        if self.log:
            data["log"] = self.log
        if self.checks:
            data["checks"] = self.checks
        if self.notes:
            data["notes"] = self.notes
        return data


def source_version() -> tuple[str, str]:
    src = (ROOT / "voicebutton.py").read_text(encoding="utf-8", errors="replace")
    ver = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', src)
    build = re.search(r'APP_BUILD\s*=\s*"([^"]+)"', src)
    return (ver.group(1) if ver else ""), (build.group(1) if build else "")


def stage_syntax(run_dir: Path) -> Stage:
    st = Stage("syntax")
    started = time.time()
    rc, out, secs = run([PY, "-m", "py_compile", "voicebutton.py", "deploy.py", "make_dist.py"], timeout=120)
    (run_dir / "syntax.log").write_text(out, encoding="utf-8")
    st.log = "syntax.log"
    st.check("py-compile", rc == 0, f"py_compile rc={rc}" + (": " + out.strip()[:200] if rc else ""))
    ver, build = source_version()
    st.check("app-version", bool(ver and build), f"APP_VERSION={ver!r}, APP_BUILD={build!r}")
    st.seconds = time.time() - started
    st.summary = f"APP_VERSION={ver}, APP_BUILD={build}"
    return st


def stage_build(run_dir: Path) -> Stage:
    st = Stage("build")
    started = time.time()
    ver, build = source_version()
    prc, pout, _ = run([PY, "-c", "import PyInstaller; print(PyInstaller.__version__)"], timeout=60)
    st.check("pyinstaller-found", prc == 0, f"PyInstaller {pout.strip()} (python -m PyInstaller)")
    if prc != 0:
        st.seconds = time.time() - started
        st.summary = "нет PyInstaller в этом python"
        return st

    rc, out, secs = run([PY, "-m", "PyInstaller", "voicebutton.spec", "--noconfirm"], timeout=1800)
    (run_dir / "build.log").write_text(out, encoding="utf-8")
    st.log = "build.log"
    dist_exe = ROOT / "dist" / "voicebutton" / "voicebutton.exe"
    st.check("pyinstaller-exit", rc == 0, f"pyinstaller rc={rc} ({secs:.1f}s)")
    fresh = dist_exe.exists() and dist_exe.stat().st_mtime >= started - 5
    st.check("dist-exe-fresh", fresh,
             f"dist\\voicebutton\\voicebutton.exe {dist_exe.stat().st_size / 1e6:.1f} MB, mtime={datetime.fromtimestamp(dist_exe.stat().st_mtime).strftime('%H:%M:%S')}"
             if dist_exe.exists() else "dist\\voicebutton\\voicebutton.exe отсутствует")
    if not (rc == 0 and fresh):
        st.seconds = time.time() - started
        st.summary = f"pyinstaller rc={rc}, сборка не удалась"
        return st

    rc2, out2, _ = run([PY, "deploy.py"], timeout=300)
    (run_dir / "deploy.log").write_text(out2, encoding="utf-8")
    root_exe = ROOT / "voicebutton.exe"
    same = root_exe.exists() and sha256_file(root_exe) == sha256_file(dist_exe)
    internal_ok = (ROOT / "_internal").is_dir()
    st.check("deploy-exe-sync", rc2 == 0 and same and internal_ok,
             f"deploy.py rc={rc2}; voicebutton.exe == dist\\voicebutton\\voicebutton.exe: {same}; _internal: {internal_ok}")
    expected_version = f"{ver} ({build})"
    version_text = (ROOT / "VERSION.txt").read_text(encoding="utf-8", errors="replace").strip() if (ROOT / "VERSION.txt").exists() else ""
    st.check("version-txt", version_text == expected_version,
             f"VERSION.txt={version_text!r}, ожидалось {expected_version!r}")
    st.seconds = time.time() - started
    bundle = ROOT / "dist" / "voicebutton"
    bundle_mb = sum(p.stat().st_size for p in bundle.rglob("*") if p.is_file()) / 1e6 if bundle.exists() else 0.0
    st.summary = f"pyinstaller {secs:.0f}s, onedir {bundle_mb:.0f} MB, version {version_text}"
    return st


def stage_probe(run_dir: Path) -> Stage:
    st = Stage("probe")
    started = time.time()
    ver, build = source_version()
    exe = ROOT / "voicebutton.exe"
    if not exe.exists():
        st.check("exe-exists", False, "voicebutton.exe отсутствует")
        st.seconds = time.time() - started
        return st
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_") and k not in ("_MEIPASS2", "_MEIPASS")}
    rc, out, secs = run([str(exe), "--probe", "--wav", WAV], timeout=600, env=env)
    (run_dir / "probe.log").write_text(out, encoding="utf-8")
    st.log = "probe.log"
    st.check("probe-exit", rc == 0, f"voicebutton.exe --probe --wav {WAV}: rc={rc} ({secs:.1f}s)")
    result_path = ROOT / "probe-result.txt"
    text = result_path.read_text(encoding="utf-8", errors="replace") if result_path.exists() else ""
    fresh = result_path.exists() and result_path.stat().st_mtime >= started - 2
    st.check("probe-result-fresh", fresh, "probe-result.txt обновлён пробой" if fresh else "probe-result.txt не обновлён")
    lines = text.splitlines()
    first = lines[0] if lines else ""
    st.check("probe-stamp", f"VoiceButton probe {ver} (build {build})" in first, first[:120])
    st.check("probe-engine", "=== engine:" in text and "LOAD FAILED" not in text and "нет моделей" not in text,
             next((ln.strip() for ln in lines if ln.startswith("=== engine:")), "строка движка не найдена"))
    result_lines = [ln for ln in lines if ln.strip().startswith(">> ")]
    transcript = result_lines[-1].strip()[3:].strip() if result_lines else ""
    st.check("probe-transcript", len(transcript) >= 20, f"расшифровка ({len(transcript)} симв.): {transcript[:80]}")
    st.seconds = time.time() - started
    st.summary = f"rc={rc}, {secs:.1f}s, текст: {transcript[:70]}"
    return st


def stage_version() -> Stage:
    st = Stage("version")
    started = time.time()
    ver, build = source_version()
    expected = f"{ver} ({build})"
    root_version = (ROOT / "VERSION.txt").read_text(encoding="utf-8", errors="replace").strip() if (ROOT / "VERSION.txt").exists() else ""
    st.check("root-version", root_version == expected, f"VERSION.txt={root_version!r}")
    dist_exe = ROOT / "dist" / "voicebutton" / "voicebutton.exe"
    built_ok = dist_exe.exists()
    if not built_ok:
        st.check("dist-exe", False, "dist\\voicebutton\\voicebutton.exe отсутствует (сначала build)")
    delivery = delivery_dir()
    if delivery.exists():
        dist_target_exe = delivery / "voicebutton.exe"
        st.check("delivery-exe-present", dist_target_exe.exists() and bool(built_ok),
                 f"{delivery.name}\\voicebutton.exe на месте")
        st.check("delivery-internal-present", (delivery / "_internal").is_dir(),
                 f"{delivery.name}\\_internal на месте")
        dist_version = (delivery / "VERSION.txt").read_text(encoding="utf-8", errors="replace").strip() if (delivery / "VERSION.txt").exists() else ""
        st.check("delivery-version", dist_version == expected,
                 f"{delivery.name}\\VERSION.txt={dist_version!r}" +
                 ("" if dist_version == expected else
                  f" — закрой запущенный voicebutton.exe и обнови поставку: python deploy.py {delivery}"))
        same_exe = (built_ok and dist_target_exe.exists() and
                    sha256_file(dist_target_exe) == sha256_file(dist_exe))
        st.info("delivery-exe-bytes", same_exe,
                "байты exe совпадают со свежей сборкой" if same_exe else
                "exe в поставке — другой сборки (PyInstaller не побайтно воспроизводим); обнови deploy.py при закрытом приложении")
    else:
        st.check("delivery-dir", True, "папки поставки нет — проверка поставки пропущена")
    st.seconds = time.time() - started
    st.summary = f"версия {expected}"
    return st


def check_mode() -> int:
    if not LATEST.exists():
        print("ворота не запускались: verification/latest.json отсутствует")
        return 1
    gate = json.loads(LATEST.read_text(encoding="utf-8"))
    head, fp = fingerprint()
    if gate.get("fingerprint") != fp:
        print(f"ворота устарели: рабочее дерево изменилось после прогона (отпечаток "
              f"{str(gate.get('fingerprint'))[:8]} → {fp[:8]})")
        return 1
    if gate.get("verdict") != "PASS":
        print("ворота FAIL: " + "; ".join(gate.get("failures", []))[:800])
        return 1
    print(f"ворота PASS: {gate.get('created_at')}, отпечаток {fp[:8]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Ворота конвейера delivery-pipeline (VoiceButton)")
    parser.add_argument("--only", default="", help="этапы через запятую: syntax,build,probe,version")
    parser.add_argument("--check", action="store_true", help="только проверить свежесть/вердикт последнего прогона")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check_mode()

    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = VERIFICATION / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    head, fp = fingerprint()

    stages: list[Stage] = []
    if not only or "syntax" in only:
        stages.append(stage_syntax(run_dir))
    if not only or "build" in only:
        stages.append(stage_build(run_dir))
    if not only or "probe" in only:
        stages.append(stage_probe(run_dir))
    if not only or "version" in only:
        stages.append(stage_version())

    failures: list[str] = []
    for stage in stages:
        if stage.status != "PASS":
            bad = [c["id"] + ": " + c["detail"] for c in stage.checks if not c["ok"]]
            failures.extend(f"[{stage.id}] {b}" if b else f"[{stage.id}] FAIL" for b in bad or ["FAIL"])

    verdict = "PASS" if stages and all(s.status == "PASS" for s in stages) else "FAIL"
    gate = {
        "schema": 1,
        "created_at": now_utc(),
        "repo": str(ROOT),
        "head": head,
        "fingerprint": fp,
        "verdict": verdict,
        "failures": failures,
        "stages": [s.to_dict() for s in stages],
    }
    (run_dir / "gate.json").write_text(json.dumps(gate, ensure_ascii=False, indent=2), encoding="utf-8")
    LATEST.write_text(json.dumps(gate, ensure_ascii=False, indent=2), encoding="utf-8")

    if not args.quiet:
        for stage in gate["stages"]:
            print(f"[{stage['status']}] {stage['id']:<8} {stage['summary']} ({stage['seconds']}s)")
            for chk in stage.get("checks", []):
                if not chk["ok"]:
                    print(f"    FAIL {chk['id']}: {chk['detail']}")
            for note in stage.get("notes", []):
                if not note["ok"]:
                    print(f"    INFO {note['id']}: {note['detail']}")
        print(f"\nVERDICT: {gate['verdict']} ({gate['created_at']}, fingerprint {gate['fingerprint'][:8]})")
        print("gate.json: " + str(LATEST))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
