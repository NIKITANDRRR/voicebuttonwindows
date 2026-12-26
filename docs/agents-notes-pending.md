# AGENTS.md — proposed update

This is the full text of `AGENTS.md`. The file is protected: writing to
it needs an approval that chat sessions cannot give (the prompts time out), so changes drafted
there go here first. Applied over `../AGENTS.md` on 16.12.2026 twice (the evening run included the
release procedure, the v1.6.0 history and the owner's decisions of that day); the two files are in
sync — keep them so. On 21.12.2026 `AGENTS.md` was edited directly (F2 + tray basics, the beta 3 build facts, the Help
window) and this mirror refreshed the same day. This copy adds the 21.12 RU/EN interface work:
a `UI_LANGUAGE` row in the config table, a «RU/EN interface + fully Russian menu» decision bullet,
and in the Releases history `109 147 424 B` -> `109 161 912 B` and `(17/17)` -> `(21/21)`.
Apply it from a session where the prompt is visible ("обнови AGENTS.md").
To propose a change: edit the text below, say so here, apply it from a session
where the prompt is visible ("обнови AGENTS.md"). Everything below the line is the text of `AGENTS.md`.

---
# AGENTS.md — VoiceButton

## Project
Push-to-talk voice transcription for Windows. Hold F9, speak, release → text pasted into active window at cursor position. F10 toggles continuous mode. Runs as system tray icon. Clipboard is preserved. The main build runs the GigaAM-v4 model on any processor; a second build runs Whisper on NVIDIA GPUs.

## Architecture
Single-file app: `voicebutton.py`

Flow: keyboard hook → on F9 press the best mic endpoint is opened (`ensure_stream()`: preferred mic across all its host-API endpoints, ranked WDM-KS → WASAPI → DirectSound → MME; system default found through each host API's `default_input_device`; native sample rate when the device refuses 16 kHz) → on release the mic is released and `_transcribe_worker()` transcribes OFF the hook thread → text to clipboard → `paste_text()` sends Ctrl+V from a worker thread → clipboard restored.

Engines (`WhisperEngine` / `GigaAMEngine`, same `transcribe(audio) -> str`): GigaAM-v4 via onnx-asr/onnxruntime (CPU, ru+en, punctuation built in) and Whisper via faster-whisper (CUDA int8_float16 or CPU int8, any language). `resolve_engine()`: ENGINE "auto" → GigaAM on CPU, Whisper on CUDA; an explicit value wins.

Long-form (branch `features/longform`): F1 file transcription (tray «Распознать файл» / `--transcribe` → `transcribe_long()`), F2 online-meeting capture (system sound + own mic → «Они / Я» dialogue), F3 in-person meeting recording. All three transcribe off the UI thread behind `_run_with_progress()`.

## Docs
- `SETUP_GUIDE.md` (RU) / `SETUP_GUIDE_EN.md` (EN) — step-by-step setup for users: picking the build, first run, troubleshooting; GPU and driver checks only for the Whisper build. Linked from the README header. Keep wording neutral (no "beginners/newbies" framing), formal "вы"/"you" address.
- `docs/specs/cpu-dictation-quality.md` — why the GigaAM engine exists: bench numbers, sources, decisions.
- `docs/research/README.md` — pointer only: the research «why the model is this good at 237M params» (`2026-12-15-SUMMARY-pochemu-250mb-i-kak-povtorit.md`
  + four axis reports: Zapformer 4+11+4, dynamic int8 on MatMul only, teacher-distilled pretraining) left this repo on
  16.12.2026 for a separate project; the README gives the path. The stdlib ONNX inspectors (`onnx_inspect.py`,
  `onnx_stacks.py`) live in Hermes skill `small-model-training` (`scripts/`)
- README section "Our tests" — the owner's own measurements; keep it in sync with new benchmarks.
- `docs/backlog/BACKLOG.md` — the single priority table (IDs A1–G; origin, evidence, size S/M/L and status per item) with the owner's decisions of 16.12.2026 on top; read it before proposing work.
- `docs/plans/2026-12-16-plan.md` — the implementation plan for the backlog (track 1: `main` → v1.7.0; track 2: `features/longform`); it needs the owner's go before any code change
- `council-framing-2026-12-15.md` is the neutral question put to the council; `council-2026-12-15-architecture.md` holds its verdict and raw answers; `voice-commands-assistant.md` explores command mode (no code)
- `docs/reports/2026-12-15-audio-devices-audit.md` — can the app start on most computers: endpoint matrix of the home PC, a harness that runs the real `ensure_stream()` against 21 simulated device worlds, ranked risks (mic selection runs inside the keyboard-hook callback; WDM-KS capture is exclusive during a dictation)
- `docs/habr/fact-pack.md` + `docs/backlog/habr-article.md` — facts, numbers and the plan for the Habr article; the owner writes the text himself by dictation, the agent does not write or edit the prose
- `docs/releases/` — release notes as published; a new release starts from the previous file (`release_notes_v160.md` = the v1.6.0 body, RU+EN; `release_notes_v170b2.md`, `release_notes_v170b3.md` = the betas)
- `docs/agents-notes-pending.md` — the same text as this file, kept for sessions that cannot write the protected `AGENTS.md`: a change drafted there is applied from a session where the approval prompt is visible

## Key Decisions
- **Hotkey: F9** — Right Shift caused Windows Sticky Keys popup; Right Alt = AltGr on RU (not detectable); Scroll Lock = OS-handled; F9 is unused and clean
- **F10 = continuous mode** — dedicated key (was double-click F9 with a 0.35s wait on EVERY dictation; now release transcribes immediately)
- **F8 = paste from history** — last 10 dictations kept in memory; each further F8 press goes one step back, new dictation resets position. Tray "History" submenu lists them too
- **Mic level overlay + beeps** — tkinter topmost bar (bottom-right) fed by RMS in the portaudio callback; green = voice, red = clipping. `SOUND_FEEDBACK` is the master switch, `BEEP_START` / `BEEP_STOP` switch the 880 Hz start and 440 Hz stop beeps separately (ini [feedback] beep_start / beep_stop, default = master)
- **Model picker in tray (GPU-aware advice)** — "Model" submenu: recommend_model() maps VRAM (nvidia-smi) → tiny/base/small/medium/large-v3, marks ★; models over available VRAM disabled. Choosing saves size to voicebutton.ini and restarts the app. Whisper engine only; with GigaAM the submenu is hidden and "Engine" is shown instead (switch GigaAM ↔ Whisper, saved to ini, restart)
- **Per-machine config: voicebutton.ini** — optional INI next to script/exe overrides code defaults (gitignored; see voicebutton.ini.example)
- **Second engine, now the main one: GigaAM-v4 (onnx-asr, onnxruntime)** — on CPU, Whisper small made ~4x the word errors of medium (16% vs 9.5% WER on Russian benchmarks), while medium on a laptop CPU takes 10–20 s per phrase. GigaAM-v4 e2e RNN-T (Сбер, MIT, ru+en, 238M params, ~255 MB int8, punctuation built in) matched Whisper medium on the bench files at 0.12–0.5 s vs 4.2–6.8 s on the same CPU, and was faster than medium even on a GTX 1660 SUPER (0.48 s vs 1.68 s for 14.5 s of speech, same texts). int8 gives the same text as fp32. Owner's decision 15.12.2026: GigaAM-v4 is the working engine everywhere, home and work; `voicebutton-cpu.exe` is THE build. It needs three things Whisper did not: (1) Silero VAD gating in `speech_spans()` — the model invents words on pure silence (7 s of room noise → "Спасибо."); (2) `apply_term_fixes()` — no prompt to hint domain terms, rare abbreviations come out mangled ("СКВ"→САКВ, "ТФЛС"→ТФВС): canonical-case restore + known-mishear map, NO fuzzy matching (word forms are not misspellings); (3) `punctuate_pauses()` — it writes one flowing line across pauses; token timestamps + a ≥1 s gap become ". "
- **Auto CPU fallback** — ENGINE "auto": no NVIDIA → GigaAM (tray tooltip "GigaAM-v4 (CPU)"), CUDA → Whisper. With engine=whisper on a CPU the tooltip still says "CPU mode (no GPU)"
- **Domain vocabulary** — VOCABULARY terms appended to Whisper's initial_prompt; the same list restores canonical spelling after GigaAM transcription; TERM_FIXES holds known mishearings (baked: скв, сакаве, тфлс, тфс, метроникс, посаг, эксел, пиф), extended via ini `[prompt] fix = wrong=Right, ...`
- **Model warmup at startup** — dummy transcribe on 1s of zeros right after load. For Whisper the generator MUST be iterated (`for _ in segments`) — faster-whisper is lazy, `model.transcribe()` alone warms nothing
- **First-run download with a progress window** — GigaAM files come straight over HTTPS with resume and a stall timeout (`download_gigaam_with_ui()`), into `<HF cache>/gigaam-v4-e2e-rnnt`; the Whisper path keeps the indeterminate loading window
- **System tray** — no console window; green/red mic icon shows status. Exit via tray menu. Logs go to `%TEMP%\voicebutton.log`. A tray-less crash shows a MessageBox with the error and the log path (pythonw has no console)
- **Russian forced by default** — LANGUAGE="ru"; "auto" caused English background audio to leak into dictation
- **Russian punctuation** — Whisper: initial_prompt with sample punctuated text; GigaAM: built-in head + `punctuate_pauses()`
- **Cursor-position paste via Ctrl+V, off the hook thread** — the hook callback used to transcribe and then send Ctrl+V from its own thread; the keyboard library dispatches the hook there, so the synthetic paste was dropped intermittently and a blocked hook froze the whole keyboard. Now `stop_and_transcribe()` only stops the stream and starts `_transcribe_worker()`; `paste_text()` logs the foreground window, sends Ctrl+V with small delays from a worker thread and restores the clipboard after 0.7 s
- **Mic: ranked endpoints, released between dictations** — every endpoint of the preferred mic is tried, ranked WASAPI > WDM-KS > DirectSound > MME (22.12, R8: WASAPI SHARED first so other apps keep the mic while F9 is held; WDM-KS stays the fallback for machines where only it opens; MME gives error 11). With no ini preference the default input of EACH host API is tried — their device names differ for the same physical mic, so name matching missed the working endpoint. Virtual cables and remap endpoints are skipped. The stream is opened on press and closed after stop: WDM-KS capture is exclusive, and holding it while idle blocked other apps from the headset. A missing preferred mic falls back; no mic at all keeps the app alive with the tooltip "No microphone found". The tray Microphone menu shows one entry per physical mic (endpoints grouped by model string)
- **Native-rate capture** — built-in HD Audio mics may refuse 16 kHz in every host API; the stream then opens at the device's native rate and `resample_to()` band-limits to 16 kHz (FFT; plain interpolation for huge buffers). `open_input_stream()` is a simpler opener used only by the diagnostic scripts
- **Frozen restart hygiene** — a restarted one-file exe must not inherit the parent's `_MEI*` environment (it would reuse the parent's extraction dir and PIL/_imaging crashes) and must start with the real cwd; `_restart_app()` strips those variables and relaunches the script or the exe itself
- **`--selftest` flag** — `voicebutton.exe --selftest [wav...] [--engine gigaam|whisper] [--device cpu|cuda]`: loads the engine like startup without tray/hotkeys/single-instance lock, transcribes, writes `%TEMP%\voicebutton-selftest.json`, exit code 0/1. This is how a frozen build is verified. `--loopback` additionally opens the F2 pair (WASAPI loopback of the default output + default mic, shared) for ~1.5 s while a soft 440 Hz tone plays and reports the frames each delivered — the proof that PyAudioWPatch's `.pyd` works INSIDE the bundle (beta 3, 21.12.2026)
- **`--menu-dump` flag** — `voicebutton[-…].exe --menu-dump` loads config + engine, builds the REAL tray menu (`build_menu()`), writes its tree (text / enabled / checked / submenu) to `%TEMP%\voicebutton-menu.json` and exits — no tray, no hooks, no single-instance lock. This is how the release gate proves what IS and IS NOT in the tray of a frozen build (Lite vs full contract; the beep master checkbox drives the two toggles). Unit test `test_tray_menu_contract_lite_vs_full` runs the same path in-process with `LITE` toggled (28 tests total since 22.12)
- **«Общий сигнал» is a real tray checkbox** — it used to be a dead label «Общий сигнал (ini sound): выкл»; with `[feedback] sound = false` (the owner's ini) the two toggles below stayed greyed with no way back on except editing the ini (owner's screenshot 22.12.2026). Now `_toggle_sound` flips `SOUND_FEEDBACK`, saves `[feedback] sound` and rebuilds the menu; the sub-toggles are `enabled=lambda item: SOUND_FEEDBACK`
- **Release process (owner's rule 22.12.2026: no more published betas)** — a version ships only after `scripts/release_gate.py` is green (`docs/releases/RELEASE_PROCESS.md`): gate → `APP_VERSION = "X.Y.Z"` → commit → tag on that commit → `release_publish.py publish` WITHOUT `--prerelease` (becomes Latest) for the full build (cpu + medium) and for Lite (`vX.Y.Z-lite`, its own release) → delete the superseded betas (release + tag). Lineup = previous stable + new stable + Lite
- **Production hardening 22.12.2026 (v1.7.1, owner «Делай всё» after the readiness audit)** — R2: a startup balloon via `icon.run(setup=_startup_notice)` (Win11 hides tray icons); R3: devices listed but every open refused → tray «Нет доступа к микрофону — проверьте разрешения Windows» (not «не найден»); R4: `load_model_with_ui` returns `(model, device_used)` — VRAM shortage or a CUDA load failure falls back to CPU int8 with `show_info_dialog`, never `sys.exit`; `_build_engine` (CLI) has the same retry; R5: `_meeting_dir()` probes a real write and falls back to `%LOCALAPPDATA%\VoiceButton\Meetings` when Windows blocks Documents (Controlled Folder Access), cached in `MEETING_DIR_FALLBACK`; R6: `resolve_ui_language` → Russian only on a Russian Windows (`_system_ui_is_russian`, langid 0x19), English otherwise; R7: Help + README + ini.example warn that IDEs take F9/F10/F8; R8: mic ranking WASAPI-first (above). Harness re-run: 21/21 worlds (`harness_run.txt` updated; expectations flipped to WA where both APIs open, A3 «only WDM-KS opens» still passes). 31 unit tests. Pilot kit: `docs/releases/PILOT.md`. NOT done: code signing (money decision), the pilot itself (owner recruits 5–10 people), G13
- **Author's channel funnel 22.12.2026 (v1.7.2, owner «добавляй гармонично, без лишней рекламы»)** — `CHANNEL_URL = "https://t.me/shtuki_delaem"` («Мы там штуки делаем», verified live via tg_probe raw); tray item «Канал автора» / «Author's channel» (`on_channel` → webbrowser.open) in BOTH full (next to «О программе…») and Lite (next to «Открыть настройки»); README RU/EN got a one-line «Сообщество»/«Community» section before the license. No monetization. Menu contract test + gate MUST_HAVE lists updated; 31 tests. v1.7.2 + v1.7.2-lite published, v1.7.1 pair deleted (0 downloads), README/guides re-synced to main
- **Tray icon regression fix 23.12.2026 (v1.7.3 — the CURRENT state; the v1.7.2 lineup above is history)** — v1.7.1's `icon.run(setup=_startup_notice)` hid the icon everywhere: pystray shows it only in its DEFAULT setup (`_start_setup`: `if setup: setup(self) else: self.visible = True` — read in `.venv/Lib/site-packages/pystray/_base.py`), a custom setup must set `visible` itself. Found on the work laptop; fix `39b3bd4` (branch `fix/tray-icon-visible` off v1.7.2) = `icon.visible = True` as the first line of `_startup_notice`. Home session found its test appended BELOW the `__main__` runner (it iterates `globals()` and then `sys.exit`s) — it never ran; moved above it, the predicate verified to FAIL on the v1.7.2 source, the gate now demands `passed >= 32`. RULE: a test in `tests/test_units.py` goes above `if __name__ == "__main__"`. **Gate on 14cc4fd: 13/16 RED — all three live checks `alive=True ready=True balloon=sent errors=0 f9 press=False release=False`; cause = the LOCKED home screen** (input desktop not openable, Win32 error 5; foreground window 0; last real input 13.5 h earlier; a fresh LL hook in a probe process did not see its own synthetic F15 either). Hotkey code is untouched vs v1.7.2. Owner's exception («публикуй, я проверю на рабочей машине; если нет — откатись»): published WITHOUT the live step; the release notes say so («Не проверено автоматически: живое нажатие F9…»), RELEASE_PROCESS now requires an unlocked screen. Owner's «все ок» 23.12 (icon + live F9 verified by hand on the work laptop): **v1.7.2 + v1.7.2-lite DELETED** (release + tag + the local tags; 4/3 and 3 downloads) — **lineup = v1.6.0 + v1.7.3 + v1.7.3-lite, Latest = v1.7.3.** Published v1.7.3 (cpu 112 755 253 B + medium 836 167 921 B) and v1.7.3-lite (59 810 275 B), tags on 45b5ca7 (the EXEs were built from 14cc4fd; product sources are identical between the two). `fix/tray-icon-visible` fast-forwarded into `features/longform` (45b5ca7), README re-synced to main (6cce7ed). **LATEST-BADGE PITFALL:** GitHub hands the Latest badge to the most recently CREATED non-prerelease release, so the Lite release (published after the full one) grabs it — after every publish PATCH the Lite release `{"make_latest": "false"}` and the full one `{"make_latest": "true"}` (the anonymous `/releases/latest` answer lags a minute). **`git add -A` TRAP:** the gate's temp `dist_gate/*.ini` got committed (4306053) and untracked in the next commit; `dist_gate/` is in .gitignore now. Home PC runs v1.7.3 (`dist\voicebutton-cpu.exe` 112 755 253 B; backup `build\voicebutton-cpu-2026-12-23-v172.exe`). A rollback to v1.7.2 is now possible only from the exe backup `build\voicebutton-cpu-2026-12-23-v172.exe` (its release pair is gone). Open: teach the gate to report «desktop locked» instead of «f9 press=False», and to SEE the tray icon (a `NotifyIconSettings`/UIA check was planned, not done).
- **No administrator rights (owner's decision 16.12.2026)** — everyday use runs as a standard user: the hook and the paste work in ordinary windows; Windows blocks a plain program only from windows that run elevated, and that case is out of scope. Until backlog item B7 lands the shortcut still carries the run-as-admin flag and the docs still say «Run as Administrator» — never reintroduce the requirement
- **Heavy features live on the branch `features/longform`** — file transcription (F1), online-meeting capture (F2), in-person meeting recording (F3). `main` is the working product: never merge the branch without the owner's word, build releases from `main` only
- **VAD model** — `silero_vad_v6.onnx` must be included in PyInstaller datas (spec file); used by Whisper's vad_filter AND by GigaAM's speech_spans()
- **Online-meeting capture (F2) + tray basics (21.12.2026)** — F2: tray «Записать онлайн-встречу» records system sound (WASAPI loopback via `pyaudiowpatch`, imported lazily) and the own mic (WASAPI SHARED, so the meeting app keeps its microphone) as two tracks `online-…-system.wav` / `-mic.wav`, then `interleave_tracks()` + `format_dialogue()` write a timecoded «Они / Я» dialogue into `Documents\VoiceButton\Meetings`. Each track is written by a PortAudio callback and padded to wall time (`_writer`, threshold `rate//4`): the loopback stops delivering when nothing renders and comes back stepped by the pause length — the pad restores the timeline (measured 21.12: fixed ~52 ms latency does not pad; render-resume steps ~2.6 s do). The first F2 start is the first time sounddevice's and pyaudiowpatch's PortAudios run in one process — proven by probe, by a live run of the real `main()` (tracks aligned within 0.07 s across a real idle gap) and in the frozen exe (`--selftest --loopback`, beta 3). Tray basics added the same day: «О программе» (shows `APP_VERSION` — the version used to live only in the log), «Справка» (the help window: module-level `show_text_window()` with `## header` / `• bullet` markup, the text built from the LIVE config by `_help_text()` — hotkeys, features, folders, troubleshooting, ini sections; `[hotkeys] help` is optional), «Открыть папку с расшифровками», «Открыть настройки (voicebutton.ini)», «Перезапустить», «Запускать с Windows» (HKCU `…\Run`, no admin; `launch_command()` / `autostart_enabled()` / `set_autostart()`), and a completion balloon when a meeting/online transcription finishes
- **RU/EN interface + fully Russian menu (21.12.2026)** — Russian is the source of truth for UI
  strings: `_EN` holds the English translations and `T(s)` returns the one for the active language
  (`_UI`). `[ui] language = auto|ru|en` (default `auto` = the Windows display language); the tray
  «Язык / Language» submenu switches live — saves to ini and rebuilds the menu via
  `update_history_menu()`, no restart. Everything is localized: the tray menu, tooltips, balloons,
  the About/Help/F1 windows, the first-run chooser/download/loading windows and the
  single-instance/fatal dialogs; the «Они / Я» meeting dialogue becomes «They / Me» in English.

## Build
```
pyinstaller voicebutton.spec
```
Output: `dist/voicebutton.exe`

- Build all three releases: `python build_releases.py` → `dist/voicebutton-cpu.exe` (THE full build: `ENGINE = "gigaam"` default, `VOICEBUTTON_VARIANT=cpu` → no CUDA DLLs inside, 108 MB), `dist/voicebutton-medium.exe` (`ENGINE = "auto"`, Whisper medium on CUDA, CUDA runtime bundled, ~800 MB) and `dist/voicebutton-lite.exe` (VoiceButton Lite — just the button: `LITE = True` + `ENGINE = "gigaam"`, `VOICEBUTTON_VARIANT=lite` → faster-whisper, ctranslate2, PyAV and pyaudiowpatch excluded, the Silero VAD model packed alone into `assets/`; 57 MB). `python build_releases.py cpu|lite` builds a subset. The script patches `MODEL_SIZE`/`ENGINE`/`LITE` (and `APP_VERSION` → `<ver>-lite`) in voicebutton.py, runs PyInstaller, restores them — do NOT edit or commit voicebutton.py while a build runs
- Workpath is per variant (`build/pyi-cpu`, `build/pyi-gpu`): PyInstaller's incremental cache does not see the env var, so the two analyses must never share a folder
- A running exe locks only its own file: the CPU build goes through while the tray app runs; for the medium build close the tray app or use `--distpath dist_staging`
- Requires `.venv` with `nvidia-cublas-cu12==12.4.5.8` + `nvidia-cuda-runtime-cu12==12.4.127` for the medium build (spec raises a clear error otherwise)
- The home `.venv` is on the pins since 21.12.2026 (onnxruntime 1.32.0, numpy 2.5.5, pyaudiowpatch 0.2.12.9), so CPU builds can be made at home again; after changing the venv, build with a FRESH workpath (`build/pyi-cpu` of 14.12 was renamed `pyi-cpu.pre-beta3`), never on the stale incremental cache. `--distpath dist_beta3` keeps `dist\` (v1.6.0, the shortcut's target) untouched while the tray app runs
- Verify what got packed: `.venv\Scripts\python.exe scripts/verify_bundle.py dist\voicebutton-cpu.exe dist\voicebutton-medium.exe` (green build log proves nothing). The variant is read from the file name — `*-cpu.exe` must NOT contain CUDA DLLs. Since 21.12.2026 the list also includes `_portaudiowpatch.*.pyd`; names are not versions — after an environment change read the version strings out of the packed `onnxruntime.dll` (beta 1 shipped ORT 1.26 from a stale cache)
- Then run the frozen build itself: `dist\voicebutton-cpu.exe --selftest --loopback` (exit code + `%TEMP%\voicebutton-selftest.json`; `--loopback` = the F2 pair). Whisper medium on CUDA next to the running tray app fits in 6 GB VRAM (2.7 GB live + 2.7 GB test)
- Release gate: `scripts/release_gate.py` (Windows venv) — unit → compile → build all three into `dist_gate` (source restored, asserted) → `verify_bundle` → frozen `--selftest bench_real_3.wav` (known words, engine/device per variant, loopback on cpu) → `--menu-dump` tree vs. the Lite/full contract → a 35 s live start of each exe with a real F9 press/release (stops and restores the installed tray app). Every step runs; report `%TEMP%\voicebutton-gate.json`; exit 1 on any FAIL. **Nothing is published without a green gate** (owner 22.12.2026) — `docs/releases/RELEASE_PROCESS.md`
- Unit tests (no device needed): `.venv\Scripts\python.exe tests\test_units.py`; benchmarks: `scripts\bench_quality.py record|run`, `scripts\bench_compare.py`; mic check: `scripts\mic_probe.py`
- Commits and pushes go through `git.exe` (the repo is Windows-native, autocrlf=true): WSL git shows every file as modified (phantom EOL diffs). Releases go through `scripts/release_publish.py` (WSL python3, REST API; `gh` is not logged in): tag on the commit the EXEs were built from → draft → upload with the token from `git.exe credential fill` at runtime (never stored; a 790 MB asset takes ~3 min, 408 → retry) → asset sizes verified against the local files → publish

## Gotchas
- No administrator rights needed for everyday use (owner's decision 16.12.2026): the hook and the paste work in ordinary windows; only elevated target windows are out of scope. B7 (flip the shortcut flag, the docs and the log line) is still pending in the backlog
- If "Audio is SILENT" — wrong mic endpoint: pick the mic in the tray, or name it in the ini
- `vad_filter=True` requires silero_vad onnx in assets — bundled via spec `datas`
- PyInstaller one-file mode: all DLLs packed into single exe, first run slower (extraction)
- pystray `Menu(*items)` does NOT accept a title string — a bare "str" among items crashes `_create_menu` AFTER the "Ready" log line. Submenus: `MenuItem("Title", Menu(*items))`. Always verify a new build by checking the process stays alive 30+s, not just by the log
- "Ready" in the log is printed BEFORE the tray menu is built — it is NOT proof the app started
- CUDA Toolkit is NOT required for the ready EXE — the NVIDIA driver alone is enough. cuBLAS/cuDART are bundled from the pip packages `nvidia-cublas-cu12==12.4.5.8` + `nvidia-cuda-runtime-cu12==12.4.127`. cuDNN is NOT needed. The medium exe is ~790 MB — that is the price of cuBLAS, don't "fix" it by dropping DLLs
- ctranslate2 loads cuBLAS LAZILY (LoadLibrary at the FIRST transcribe): PyInstaller's dependency scanner never sees it; a build without an explicit `binaries` entry starts with a green tray and crashes on the first F9. Any runtime-LoadLibrary'd DLL needs a manual spec entry
- Same trap one layer down, for the CPU engine: onnxruntime loads `onnxruntime_providers_shared.dll` at session creation, onnx-asr keeps its feature extractors in `.onnx` data files and reads its own version through `importlib.metadata` at import. The first CPU build passed the DLL check and died with `PackageNotFoundError: onnx-asr`. The spec collects all three (`collect_dynamic_libs`, `collect_data_files`, `copy_metadata`) and verify_bundle.py lists them
- An uncaught exception inside a keyboard-hook callback KILLS the hook thread silently: the tray icon stays alive but ALL hotkeys go dead until restart. Keep every callback fully wrapped in try/except (log.exception + tray status)
- Do not send synthetic keys or run the model on the hook thread (see "paste off the hook thread" above)
- GigaAM must never see pure silence or be cut at short pauses: on silence it invents a word, and with VAD splitting at 1 s a breath at a chunk edge came out as "Okay.". `speech_spans()` splits only at pauses ≥ 3 s (2.5 s inside one utterance is handled cleanly)
- Never add fuzzy matching to term repair: "артикула" is a valid word form, not a misspelled "артикул". New mishearings go into TERM_FIXES / ini `[prompt] fix` as explicit pairs
- `pyaudiowpatch` is imported LAZILY inside `start_online()` — the app must start and run without it (it is only needed for the online-meeting capture). Its static PortAudio lives in `_portaudiowpatch.cp312-win_amd64.pyd` next to sounddevice's `libportaudio64bit.dll` (no name clash). requirements pins `pyaudiowpatch==0.2.12.9`; the spec `hiddenimports` adds `'pyaudiowpatch'`; verify_bundle.py must list the `.pyd` (the onnxruntime trap: dynamic loads PyInstaller does not see)
- `bench_real_1..3.wav` labels in bench_speed.py are shifted by one file (file 1 is 7 s of silence, file 2 holds phrase 1, file 3 the tail of phrase 2 + phrase 3). Fixed-length recording windows let speech slide out of them; `scripts\bench_quality.py record` starts on speech and stops after 1.3 s of silence — use it for new benchmarks
- Two lines of development existed in December 2026 (`main` and `local`); they were merged on 15.12.2026 with voicebutton.py taken from `local`. Check `git log --graph` before assuming a fix is missing — it may live on the other line

## Config (code defaults, overridden by voicebutton.ini)
| Setting | Default | Notes |
|---------|---------|-------|
| ENGINE | auto | auto = GigaAM on CPU, Whisper on CUDA; "gigaam"/"whisper" force one. The cpu build patches the default to "gigaam" |
| GIGAAM_MODEL | "gigaam-v4-e2e-rnnt" | onnx-asr model for the GigaAM engine: ru+en, punctuation built in, ~255 MB int8 |
| MODEL_SIZE | medium | tiny/base/small/medium/large-v2/large-v3 (Whisper engine) |
| DEVICE | auto | auto=detect GPU, "cuda"/"cpu" to force; the cpu build never picks CUDA |
| COMPUTE_TYPE | auto | auto → int8_float16 on GPU, int8 on CPU |
| SAMPLE_RATE | 16000 | other device rates are resampled to it |
| MIC_DEVICE | None | None = system default input; or substring e.g. "Jabra"; matched across host-API endpoints, missing device falls back to default |
| LANGUAGE | "ru" | "auto" = detect (Whisper; GigaAM is ru + en) |
| BEAM_SIZE | 5 | beam search width (1 = fastest) |
| HOTKEY | f9 | push-to-talk key (hold) |
| CONTINUOUS_HOTKEY | f10 | continuous mode toggle |
| HISTORY_KEY | f8 | paste from history (repeated presses go further back) |
| HISTORY_SIZE | 10 | dictations kept in memory |
| MEETING_HOTKEY | (empty) | in-person meeting record toggle key; empty = tray only |
| ONLINE_HOTKEY | (empty) | online-meeting (system sound + mic) toggle key; empty = tray only |
| HELP_HOTKEY | (empty) | open the Help window; empty = tray only |
| UI_LANGUAGE | auto | interface language: auto (follows Windows) / ru / en; switched live from the tray «Язык» |
| SOUND_FEEDBACK | True | master switch for beeps; BEEP_START / BEEP_STOP switch them separately |
| OVERLAY_ENABLED | True | mic level bar bottom-right while recording |
| INITIAL_PROMPT | "Привет, как..." | Russian text hint for punctuation (Whisper) |
| VOCABULARY | ["Метраникс", ...] | domain terms: appended to initial_prompt (Whisper), canonical spelling restored after transcription (GigaAM) |
| TERM_FIXES | {"скв": "САКВ", ...} | known mishearings repaired after transcription (GigaAM); ini [prompt] fix adds pairs |
| LOG_FILE | %TEMP%\voicebutton.log | log file path |
| LOG_MAX_BYTES | 1048576 | 1 MB — log rotation threshold |
| LOG_BACKUP_COUNT | 3 | number of rotated backup files |
| VRAM_MIN_GB | {medium:5, large-v3:10, ...} | minimum VRAM per Whisper model (pre-load check via nvidia-smi) |
| MODEL_DOWNLOAD_GB | {medium:1.5, large-v3:3.0, "gigaam-v4-e2e-rnnt":0.26, ...} | approximate download size for first-run UI |
| MODEL_CACHE_DIR | None | None = HuggingFace default (~/.cache/huggingface/hub), shared by both engines |

## Releases

Three pre-built EXE variants are distributed via GitHub Releases:

| Build | Engine | Needs | Target machine |
|-------|--------|-------|----------------|
| voicebutton-lite.exe | GigaAM-v4 | no GPU | "just the button": F9 dictation + F10 continuous + mic choice only (57 MB; its own pre-release) |
| voicebutton-cpu.exe | GigaAM-v4 | no GPU | every Windows x64 PC — THE full build, recommended for all (108 MB) |
| voicebutton-medium.exe | Whisper medium | 6 GB+ VRAM | NVIDIA owners who prefer Whisper (~800 MB, CUDA runtime inside) |

**VoiceButton Lite (22.12.2026)** — `LITE = True` in voicebutton.py (patched by build_releases.py, restored after): the tray is Lite title / F9+F10 hint / Микрофон / Сигналы / ini / version / Exit; `register_hotkeys()` stops after F10; `resolve_engine()` → gigaam whatever the ini says; `load_audio()` reads .wav only (no PyAV inside); `--transcribe` / `--loopback` exit 2 with a message. The spec's lite variant excludes faster-whisper, ctranslate2, PyAV and pyaudiowpatch and packs `silero_vad_v6.onnx` alone into `assets/` (that is the `_MEIPASS/assets` candidate `_vad_model_path()` already checks). With `LITE = False` nothing changes for cpu/medium (26 tests). `scripts/verify_bundle.py` reads the variant from `*-lite.exe` and ASSERTS the Whisper/PyAV/loopback absence. Verified at home: verify_bundle OK, `--selftest` ok (GigaAM-v4, cpu), a live tray start of 38 s with real F9 presses and 0 errors in the log.

Build all three via `python build_releases.py` (patches MODEL_SIZE + ENGINE + LITE, runs PyInstaller per variant, renames output, restores the source). History: v1.5.0 (15.12.2026) shipped three files including `voicebutton-large.exe`; the owner dropped large the same day — GigaAM-v4 is the main engine everywhere. v1.6.0 (16.12.2026, tag on eb81375) is the merged tree: cpu + medium built from one source with `build_releases.py --distpath dist_staging`, checked by unit tests, `verify_bundle.py` and `--selftest` on both exes (the CUDA path with Whisper tiny via a temporary ini next to the exe); the large asset was removed from v1.5.0 and branch `local` deleted. Before v1.5.0 the released GPU exes were ~100 MB — built before the cuBLAS fix and crashing on the first F9 on machines without the CUDA Toolkit. v1.7.0 beta 3 (21.12.2026, branch `features/longform`): F2 + tray basics + Help window + RU/EN interface, built at home in the pinned env, checked by unit tests, `verify_bundle` and the frozen `--selftest --loopback`; published 21.12 as a prerelease. Beta 4 (22.12, 2cbee17, pushed from work, never published): transcribe-file window to the front + `av==16.1.0` pinned (mp3/m4a decoding broke on av>=17). Beta 5 (22.12, tag on 135e5c0, published as prerelease, cpu 112 751 446 B + medium 836 164 130 B): all five PR #2 pieces — CF_LOCALE/CF_HTML paste with a clipboard check before Ctrl+V, pretty mic names matched back by model string, relative/flat `cache_dir`, the hotkey-remapping dialog, our own ORT Silero VAD; beta 3's release and tag were deleted, so the repo carries v1.6.0 (Latest) + v1.7.0-beta.5. VoiceButton Lite (22.12, its own prerelease `v1.7.0-beta.5-lite`, 59 806 080 B) was added the same day from the same source — see above.

---

## Since 26.12.2026 — branch `fix/astra-reliability` (Astra code review, backlog section H)

Full review: `docs/reports/2026-12-25-astra-code-review.md`, findings H1–H32 in `docs/backlog/BACKLOG.md`.
Stage 0 + H2 done in the branch (commits: H4 356e291, H6 a126543, H7 b184636, H10+H14 6b0ed40,
H19 2c54cf7, H17+H23+H26 bf97608, H15 3925e1b, H2 f828a9f, H1+H16 5208cd0, H3 0b1d7c7, H13 1050601,
H5+H11+H12+H22 5d780aa; tests 52/52).
NOT merged into `features/longform`. Behaviour changes worth knowing:
- Capture controller (H5/H11/H12): `ctl = {"state": "IDLE", "shutting": False}` + `ctl_q` +
  `_ctl_worker` thread ("capture-controller"). Hotkey/tray handlers only `ctl_q.put(...)`
  ("ptt_down"/"ptt_up"/"cont_toggle"/"meeting_toggle"/"online_toggle"/"history");
  `_ctl_handle` applies them one by one: IDLE→OPENING→PTT/CONTINUOUS/MEETING/ONLINE→STOPPING→IDLE.
  A dictation can no longer start inside a meeting (`[ctl] ptt ignored in state MEETING`).
  `[hotkey] ptt-press` is logged by the controller (release gate greps it).
  `_ctl_recover()` is the rollback after an exception; `start_meeting` closes the stream on WAV failure;
  feedback (beep/tray) is wrapped and cannot break a transition; ctrl/v are released on Ctrl+V error.
- Exit (H22): `on_exit` sets `ctl["shutting"]=True`, drains `paste_q`/`_transcribe_q` (≤3 s)
  before unhook; `_restart_app` passes `VOICEBUTTON_PARENT_PID`, main waits in `_wait_for_parent_exit()`
  before `acquire_single_instance_lock()`.
- Stage 3: H20 `warm_engine_with_fallback()` (load+warmup; CUDA warmup failure → CPU retry; CPU build
  ignores device=cuda); H21 log lines are `%(asctime)s %(levelname)s %(message)s` and
  `stop_and_transcribe` writes `[event] dictation frames=N rate=R` — release_gate live step requires
  frames>0; H27 `voicebutton-manifest.json` (sizes + revision) in the GigaAM cache, download pinned to
  the repo sha (`/tree/{rev}`, `/resolve/{rev}/`), `is_model_cached` honours MODEL_CACHE_DIR,
  cache_display lists both ~/.cache/voicebutton and the HF hub; H28 `build_releases.py` writes the
  git-ignored `voicebutton_buildcfg.py` (voicebutton.py never patched; gate checks it is removed);
  H29 verify_bundle requires onnxruntime.dll + matches its version string, release_publish puts
  SHA-256 in the body and a SHA256SUMS.txt asset; H31 `match_terms` (whole words, no nesting),
  README terms 3/3; H32 requirements.lock.
- Clipboard (H1+H16): ONE serialized paste worker (`paste_q` / `_paste_worker` / `_do_paste`);
  full-format snapshot (`clipboard_snapshot` / `clipboard_restore_snapshot`) restored only while
  `clipboard_seq()` is still ours; owner HWND `_clipboard_owner_hwnd()` for OpenClipboard
  (was NULL); GlobalLock/SetClipboardData checked + GlobalFree for non-transferred HGLOBAL.
- Meeting/online WAV (H3): the PortAudio callback only enqueues (`meeting["q"]`, pyaudio `q_lb`/
  `q_mic`); writer threads (`_meeting_writer`, `_pump`) write the files; stop = sentinel None +
  join + close; write errors -> `meeting["error"]` / `online["error"]` + balloon; callback
  `status` is logged (throttled 30 s).
- Hotkeys (H13): single-key toggles (continuous/history/meeting/online/help) are wrapped
  `once=True` in `_bind` (auto-repeat cannot toggle); `bind_combo_hotkey` normalises
  "left ctrl"/"right shift"/"alt gr"; a single-key hotkey is skipped while a combo with the same
  main key is held; WAV names are unique via `_open_new_wav` ('xb') and the extra file handle is
  closed together with `wf` (`meeting["wav_fh"]`, `online["lb_fh"/"mic_fh"]`); the hotkeys dialog
  refuses while a recording is active.
- `paste_text(text, expect_hwnd=)`: the window focused at release (`paste_target["hwnd"]`) is
  checked before Ctrl+V; on mismatch the paste is skipped, the text stays in history (F8) and a
  balloon shows.
- GigaAM transcribe splits spans > 28 s (`_split_span`, same as transcribe_long) — F9/F10 too.
- `_transcribe_worker(frames, rate)` gets a detached recording; one FIFO pump thread
  (`_transcribe_pump`, `_transcribe_q`) so results paste in spoken order. `recording["lock"]`
  is also taken in `audio_callback` and `start_recording`.
- `_run_with_progress`: WM_DELETE_WINDOW → withdraw (the job keeps running, result still saved).
- `get_vram_mb()` caches for 10 min (+`recommend_model(vram)`); Lite does not keep/rebuild history.
- Config: `ConfigParser(interpolation=None)`, try/except around the parse, `max(1, …)` for
  beam/history_size, atomic `_save_ini_setting`, and `voicebutton.ini` is accepted as a fallback
  next to the exe (`<exe>.ini` wins). `[log] titles = true` re-enables the window title in the log.
- `_transcribe_window`/CLI `--transcribe` never overwrite: `_free_output_path` +
  `_write_text_atomic`; CLI `--out` is a folder when several files are given.
- Online-writer gap accounting uses `time.monotonic()` and resyncs (no 60+ s zero pad).

