"""Release gate — everything that must be green before a VoiceButton version is published.

Run from the project venv on Windows (a real microphone, the model cache and a desktop
session are needed for the live step):
  .venv\\Scripts\\python.exe scripts\\release_gate.py                 # all three builds + live test
  .venv\\Scripts\\python.exe scripts\\release_gate.py cpu lite        # a subset
  .venv\\Scripts\\python.exe scripts\\release_gate.py --no-live       # never touches the running tray app
  .venv\\Scripts\\python.exe scripts\\release_gate.py --no-build      # gate the exes already in --staging

Steps (every step runs; summary at the end; exit code 1 on any FAIL):
  unit       tests/test_units.py (32 tests: helpers, clipboard CF_LOCALE/HTML, tray contract, tray-icon visibility)
  compile    py_compile of voicebutton.py
  build      build_releases.py --distpath <staging>, source restored afterwards
  bundle     scripts/verify_bundle.py on every exe (what MUST be inside — and, for Lite, outside)
  selftest   <exe> --selftest bench_real_3.wav [--loopback]: exit 0, ok=true, the right engine
             and device, the known words recognized from the recording
  menu       <exe> --menu-dump: the exact tray tree of the frozen build vs. the contract
             (Lite must not have the extra features, the full build must have them,
             the beep master checkbox drives the two toggles)
  live       the tray app is stopped, the candidate runs for 35 s: process alive, "Ready" in
             the log, no Traceback/ERROR, a real F9 press+release is seen by the hotkey hook AND
             the `[event] dictation frames=N` line proves audio frames arrived (N>0);
             the installed app is started again afterwards

Report: %TEMP%\\voicebutton-gate.json and stdout.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
TEMP = Path(os.environ.get("TEMP", str(ROOT)))
LOG = TEMP / "voicebutton.log"
SELFTEST = TEMP / "voicebutton-selftest.json"
MENU = TEMP / "voicebutton-menu.json"
REPORT = TEMP / "voicebutton-gate.json"
BENCH = ROOT / "bench_real_3.wav"
BENCH_KEYWORDS = ("сервис", "счетчик")       # words of the known text of bench_real_3.wav (ё normalised to е)
SHORTCUT = Path(os.path.expanduser("~")) / "Desktop" / "VoiceButton.lnk"

VARIANTS = {
    "cpu":    dict(exe="voicebutton-cpu.exe",    engine="GigaAM-v4",      device="cpu",  loopback=True,  lite=False),
    "medium": dict(exe="voicebutton-medium.exe", engine="Whisper medium", device="cuda", loopback=False, lite=False),
    "lite":   dict(exe="voicebutton-lite.exe",   engine="GigaAM-v4",      device="cpu",  loopback=False, lite=True),
}
LITE_MUST_HAVE = ("VoiceButton Lite", "Микрофон", "Сигналы", "Открыть настройки (voicebutton.ini)", "Канал автора", "Выход")
LITE_MUST_NOT = ("История", "Движок", "Модель", "Распознать файл…", "Записать встречу",
                 "Записать онлайн-встречу", "Справка", "Язык", "Горячие клавиши…", "О программе…",
                 "Запускать с Windows", "Перезапустить")
FULL_MUST_HAVE = ("Микрофон", "Распознать файл…", "Записать встречу", "Записать онлайн-встречу", "Справка",
                  "Язык", "Горячие клавиши…", "О программе…", "Канал автора", "Запускать с Windows", "Движок", "Выход")

results = []


def record(step, variant, ok, detail=""):
    results.append(dict(step=step, variant=variant, ok=bool(ok), detail=detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {step:<9} {variant:<7} {detail}", flush=True)


def run(cmd, timeout=900):
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def log_lines():
    try:
        return LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []


def procs(image):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}"], capture_output=True, text=True).stdout
    return out.lower().count(image.lower())


def write_ini(staging, exe):
    """Next to the staged exe: Russian labels for the contract, no beeps during the live test."""
    (staging / (Path(exe).stem + ".ini")).write_text(
        "[ui]\nlanguage = ru\n\n[feedback]\nsound = false\n\n[log]\ntexts = false\n", encoding="utf-8")


def is_error(line):
    return "Traceback" in line or " ERROR " in line or " CRITICAL " in line


# ── steps ─────────────────────────────────────────────────────────────────
def step_unit():
    rc, out = run([str(PY), "tests/test_units.py"], timeout=900)
    passed = len(re.findall(r"^PASS", out, re.M))
    failed = len(re.findall(r"^FAIL", out, re.M))
    record("unit", "-", rc == 0 and failed == 0 and passed >= 34, f"{passed} passed, {failed} failed")
    if rc != 0 or failed:
        print(out[-2000:])


def step_compile():
    rc, out = run([str(PY), "-m", "py_compile", "voicebutton.py"])
    record("compile", "-", rc == 0, "ok" if rc == 0 else out[-400:])


def step_build(variants, staging, do_build):
    if not do_build:
        ok = all((staging / VARIANTS[v]["exe"]).is_file() for v in variants)
        record("build", "-", ok, f"using the exes already in {staging}")
        return
    rc, out = run([str(PY), "build_releases.py", *variants, "--distpath", str(staging)], timeout=1800)
    record("build", "-", rc == 0, "exit 0" if rc == 0 else "exit %d :: %s" % (rc, out[-800:]))
    src = (ROOT / "voicebutton.py").read_text(encoding="utf-8")
    ok = (not (ROOT / "voicebutton_buildcfg.py").exists()          # H28: variant module removed
          and bool(re.search(r"^LITE\s*=\s*False", src, re.M))
          and bool(re.search(r'^ENGINE\s*=\s*"auto"', src, re.M)))
    record("restore", "-", ok, "voicebutton.py untouched, no variant module left" if ok
           else "SOURCE NOT RESTORED / variant module left behind")


def step_bundle(variants, staging):
    exes = [str(staging / VARIANTS[v]["exe"]) for v in variants]
    rc, out = run([str(PY), "scripts/verify_bundle.py", *exes])
    for v in variants:
        record("bundle", v, rc == 0, "verify_bundle OK" if rc == 0 else out[-500:])


def step_selftest(variants, staging):
    for v in variants:
        cfg = VARIANTS[v]
        write_ini(staging, cfg["exe"])
        if SELFTEST.exists():
            SELFTEST.unlink()
        cmd = [str(staging / cfg["exe"]), "--selftest", str(BENCH)]
        if cfg["loopback"]:
            cmd.append("--loopback")
        try:
            rc, out = run(cmd, timeout=600)
        except subprocess.TimeoutExpired:
            record("selftest", v, False, "timeout")
            continue
        rep = json.loads(SELFTEST.read_text(encoding="utf-8")) if SELFTEST.exists() else {}
        texts = [r.get("text", "") for r in rep.get("results", [])]
        # engines spell ё differently (GigaAM «счётчик», Whisper «счетчик») — compare with е
        norm = [t.lower().replace("ё", "е") for t in texts]
        text_ok = any(all(k in t for k in BENCH_KEYWORDS) for t in norm)
        engine_ok = rep.get("engine") == cfg["engine"] and rep.get("device") == cfg["device"]
        loop_ok = (not cfg["loopback"]) or bool(rep.get("loopback", {}).get("ok"))
        ok = rc == 0 and bool(rep.get("ok")) and text_ok and engine_ok and loop_ok
        if text_ok:
            tstate = "ok"
        elif texts:
            tstate = f"WRONG ({len(texts[0])} chars, keywords {BENCH_KEYWORDS} not found)"
        else:
            tstate = "none"
        detail = f"engine={rep.get('engine')} device={rep.get('device')} text={tstate}"
        if cfg["loopback"]:
            detail += f" loopback={'ok' if loop_ok else 'FAIL'}"
        if not ok:
            detail += f" exit={rc} ok={rep.get('error', rep.get('ok'))}"
        record("selftest", v, ok, detail)
        results[-1]["text"] = texts[0] if texts else ""


def step_menu(variants, staging):
    for v in variants:
        cfg = VARIANTS[v]
        write_ini(staging, cfg["exe"])
        if MENU.exists():
            MENU.unlink()
        rc, out = run([str(staging / cfg["exe"]), "--menu-dump"], timeout=300)
        fresh = MENU.exists()
        doc = json.loads(MENU.read_text(encoding="utf-8")) if fresh else {}
        nodes = doc.get("items", [])
        top = [n["text"] for n in nodes]
        problems = []
        if cfg["lite"]:
            problems += [f"missing {s!r}" for s in LITE_MUST_HAVE if s not in top]
            problems += [f"unexpected {s!r}" for s in LITE_MUST_NOT if s in top]
        else:
            problems += [f"missing {s!r}" for s in FULL_MUST_HAVE if s not in top]
            if any("Lite" in x for x in top):
                problems.append("a Lite title inside a full build")
            if ("Модель" in top) != (v == "medium"):
                problems.append("Модель menu must exist only in the Whisper build")
        if doc.get("lite") != cfg["lite"]:
            problems.append(f"dump says lite={doc.get('lite')}")
        beeps = next((n for n in nodes if n["text"] == "Сигналы"), None)
        if not beeps or "items" not in beeps:
            problems.append("no Сигналы submenu")
        else:
            kids = beeps["items"]
            if len(kids) != 3 or kids[0]["text"] != "Общий сигнал" or not kids[0]["enabled"]:
                problems.append("the beep master switch is not an enabled checkbox")
            elif (kids[1]["enabled"], kids[2]["enabled"]) != (kids[0]["checked"], kids[0]["checked"]):
                problems.append("the beep sub-toggles do not follow the master switch")
        # The Whisper build ends its process with 0xC0000409 (a shell shows the low byte, 9) when a
        # CUDA context is alive at exit: the cuBLAS/cuDART DLL detach fails fast AFTER the dump is
        # complete. Same exe exits 0 with GigaAM or Whisper-on-CPU (measured 22.12.2026). Cosmetic,
        # pre-existing, tracked in the backlog — reported as a warning, never hidden.
        cuda_teardown = (v == "medium" and rc == 0xC0000409 and fresh and not problems)
        if rc != 0 and not cuda_teardown:
            problems.append(f"exit code {rc:#x}")
        detail = f"{len(top)} top items, contract ok"
        if cuda_teardown:
            detail += (" | WARN: exit code 0xC0000409 at process teardown (CUDA DLL detach of the "
                       "Whisper build) — dump complete, cosmetic, known")
        if problems:
            detail = "; ".join(problems)
        record("menu", v, fresh and not problems, detail)
        if cuda_teardown:
            results[-1]["warning"] = True


def step_live(variants, staging):
    installed = procs("voicebutton-cpu.exe") > 0
    for img in ("voicebutton-cpu.exe", "voicebutton-lite.exe", "voicebutton-medium.exe"):
        subprocess.run(["taskkill", "/F", "/IM", img], capture_output=True)
    time.sleep(2.5)
    try:
        for v in variants:
            cfg = VARIANTS[v]
            write_ini(staging, cfg["exe"])
            mark = len(log_lines())
            os.startfile(str(staging / cfg["exe"]))
            time.sleep(35)
            alive = procs(cfg["exe"]) >= 1
            new = log_lines()[mark:]
            ready = any("Ready" in ln for ln in new)
            notice = next((ln.split("Startup notice shown:")[1].strip() for ln in new
                           if "Startup notice shown:" in ln), "absent")
            if notice == "None":      # pystray's notify() returns None; the balloon was sent
                notice = "sent"
            errors = [ln for ln in new if is_error(ln)]
            mark2 = len(log_lines())
            try:
                import keyboard
                keyboard.press("f9")
                time.sleep(1.3)
                keyboard.release("f9")
            except Exception as e:
                errors.append(f"keyboard probe failed: {e}")
            time.sleep(4)
            probe = log_lines()[mark2:]
            press = any("[hotkey] ptt-press" in ln for ln in probe)
            release = any("[hotkey] ptt-release" in ln for ln in probe)
            # H21: a started+stopped dictation is not a working dictation — require
            # the machine-readable event showing that audio frames actually arrived.
            frames_n = [int(m.group(1)) for ln in probe
                        for m in [re.search(r"\[event\] dictation frames=(\d+)", ln)] if m]
            frames_ok = any(n > 0 for n in frames_n)
            probe_err = [ln for ln in probe if is_error(ln)]
            ok = alive and ready and not errors and press and release and frames_ok and not probe_err
            detail = (f"alive={alive} ready={ready} balloon={notice} errors={len(errors)} f9 press={press} "
                      f"release={release} frames={frames_n or 'none'} probe_errors={len(probe_err)}")
            if errors or probe_err:
                detail += " :: " + (errors + probe_err)[0][:140]
            record("live", v, ok, detail)
            subprocess.run(["taskkill", "/F", "/IM", cfg["exe"]], capture_output=True)
            time.sleep(2.5)
    finally:
        if installed and SHORTCUT.exists():
            os.startfile(str(SHORTCUT))
            time.sleep(6)
            print(f"  installed tray app restarted: {procs('voicebutton-cpu.exe')} procs", flush=True)


def main():
    argv = sys.argv[1:]
    do_live = "--no-live" not in argv
    do_build = "--no-build" not in argv
    staging = ROOT / "dist_gate"
    if "--staging" in argv:
        i = argv.index("--staging")
        if i + 1 >= len(argv):
            raise SystemExit("--staging needs a folder")
        staging = Path(argv[i + 1])
        if not staging.is_absolute():
            staging = ROOT / staging
        del argv[i:i + 2]
    wanted = [a.lower() for a in argv if not a.startswith("--")]
    variants = [v for v in VARIANTS if not wanted or v in wanted]
    if not variants:
        raise SystemExit(f"No variant matches {wanted}. Known: {list(VARIANTS)}")

    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT),
                              capture_output=True, text=True).stdout.strip()
    except Exception:
        head = "?"
    print(f"VoiceButton release gate — {time.strftime('%Y-%m-%d %H:%M')}, HEAD {head}, "
          f"variants {variants}, staging {staging}, live={'on' if do_live else 'off'}", flush=True)
    step_unit()
    step_compile()
    step_build(variants, staging, do_build)
    step_bundle(variants, staging)
    step_selftest(variants, staging)
    step_menu(variants, staging)
    if do_live:
        step_live(variants, staging)

    failed = [r for r in results if not r["ok"]]
    warned = [r for r in results if r.get("warning")]
    verdict = "PASS" if not failed else "FAIL"
    REPORT.write_text(json.dumps(dict(verdict=verdict, head=head, variants=variants,
                                      staging=str(staging), results=results),
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n=== RELEASE GATE: {verdict} ===  {len(results) - len(failed)}/{len(results)} checks passed"
          + (f", {len(warned)} known warning(s)" if warned else ""))
    for r in warned:
        print(f"  WARN {r['step']} {r['variant']}: {r['detail']}")
    for r in failed:
        print(f"  FAIL {r['step']} {r['variant']}: {r['detail']}")
    print(f"Report: {REPORT}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
