# AGENTS.md — VoiceButton

## Project
Push-to-talk voice transcription for Windows. Hold F9, speak, release → text pasted into active window at cursor position. F10 toggles continuous mode. Runs as system tray icon. Clipboard is preserved. CPU-only: the GigaAM-v4 model runs on any processor. The Whisper/faster-whisper engine, the CUDA runtime and the second (GPU) release build were removed on 20.12.2026 (owner's decision).

## Architecture
Single-file app: `voicebutton.py`

Flow: keyboard hook → on F9 press the best mic endpoint is opened (`ensure_stream()`: preferred mic across all its host-API endpoints, ranked WDM-KS → WASAPI → DirectSound → MME; system default found through each host API's `default_input_device`; native sample rate when the device refuses 16 kHz) → the start beep fires only after the first audio block arrives (`_arm_start_cue()`) → on release the mic is released (or held `KEEP_OPEN_S` seconds when `[audio] keep_open` is set) and `_transcribe_worker()` transcribes OFF the hook thread → text to clipboard with CF_LOCALE + CF_HTML (`clipboard_set_rich()` / `clipboard_set_text()`, falls back to pyperclip) → `paste_text()` sends Ctrl+V from a worker thread → clipboard restored. F11 = `on_file_hotkey()` → `file_recording_worker()` writes recognised segments into `transcribations\transc_HHMMSS_DDMMYYYY.tsc` until stopped.

Engine: `GigaAMEngine` (onnx-asr / onnxruntime on CPU, ru+en, punctuation built in) — the only one since 20.12.2026. `transcribe(audio)`: Silero VAD gate (`speech_spans()`, own onnxruntime session on `assets/silero_vad_v6.onnx`) → `model_ts.recognize()` per span → `punctuate_pauses()` → `apply_term_fixes()`. No engine/model picker: the tray has Microphone, Beeps, History.

## Docs
- `SETUP_GUIDE.md` (RU) / `SETUP_GUIDE_EN.md` (EN) — step-by-step setup for users: first run, troubleshooting; no GPU/driver steps (single CPU build). Linked from the README header. Keep wording neutral (no "beginners/newbies" framing), formal "вы"/"you" address.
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
- `docs/releases/` — release notes as published; a new release starts from the previous file (`release_notes_v160.md` = the v1.6.0 body, RU+EN)
- `docs/agents-notes-pending.md` — the same text as this file, kept for sessions that cannot write the protected `AGENTS.md`: a change drafted there is applied from a session where the approval prompt is visible

## Key Decisions
- **Hotkey: F9** — Right Shift caused Windows Sticky Keys popup; Right Alt = AltGr on RU (not detectable); Scroll Lock = OS-handled; F9 is unused and clean
- **F10 = continuous mode** — dedicated key (was double-click F9 with a 0.35s wait on EVERY dictation; now release transcribes immediately)
- **F8 = paste from history** — last 10 dictations kept in memory; each further F8 press goes one step back, new dictation resets position. Tray "History" submenu lists them too
- **Hotkey remapping (tray → Hotkeys…)** — `show_hotkey_dialog()` (tkinter, bundled) lets the user click a field and press a key or a combo (`ctrl+shift+f6` → `ctrl+shift+f6`); the picker returns `{ptt, continuous, history, file}`, `_choose_hotkeys()` writes them to `[hotkeys]` via `_save_ini_setting()` and calls `register_hotkeys()` (unhook_all → `keyboard.on_press_key` for a single key, `bind_combo_hotkey()` for a combo with its own hold tracking because keyboard's `add_hotkey(trigger_on_release=True)` never fires on release). Hooks are unhooked while the dialog is open so pressing a key in it does not start a recording. No restart: the model stays loaded. A modifier alone is not a key (`_keysym_to_name("Shift_L") is None`); duplicates are rejected in the dialog
- **Beep routing in Bluetooth call mode** — while a hands-free capture stream is open the headset sits in call mode and mutes its A2DP (music) endpoint: `winsound.Beep` on the default output became inaudible the moment the Baseus hands-free mic was selected (loopback still showed the samples at rms 0.3 — the endpoint accepts them, the device ignores them). `_hf_render_device()` finds the output device with the same raw WDM-KS name as the open hands-free mic (e.g. #30 «Головной телефон … Baseus Bowie H1s», 16 kHz) and `play_beep()` plays the tone there with a callback `sd.OutputStream` (`_play_tone()`, 0.35 amplitude sine — WDM-KS has no blocking write); without such a device it falls back to `winsound.Beep`. All four beeps (start cold/warm, stop, F11) go through `play_beep()`
- **F11 = file transcription** — `FILE_HOTKEY` (ini `[hotkeys] file`); `start_file_recording()` opens the mic like F9, `file_recording_worker()` drains `recording["frames"]` every 0.2 s, flushes a segment on a 0.45 s quiet tail or at 18 s (`_flush_segment()` skips silence, writes one line per segment, flushes the file), and `stop_file_recording()` flushes the tail and closes the mic. Output `transcribations\transc_HHMMSS_DDMMYYYY.tsc` next to the exe. Overlay switches to file mode: ▶/‖ = `toggle_file_pause()`, ■ = stop; pause drops chunks but keeps the file
- **CF_LOCALE + CF_HTML on paste** — Office takes the proofing language from CF_LOCALE: without it Russian dictation pasted as English (red squiggles everywhere). `clipboard_set_rich()` sets CF_UNICODETEXT + CF_LOCALE (LCID from `PASTE_LOCALE`, default = from `LANGUAGE`: ru → 0x0419) + an `HTML Format` fragment (`_html_payload()`: `lang="ru-RU"`, `letter-spacing:0.0pt`, no font-family so the destination font wins). `paste_text()` verifies the clipboard really holds our text before Ctrl+V and falls back to pyperclip when the locale/HTML path fails. ini `[paste] locale` / `format`
- **keep_open** — `KEEP_OPEN_S` (ini `[audio] keep_open`, default 0 = upstream behaviour). >0 keeps the input stream open after a dictation (`_schedule_idle_close()` with a generation token; `ensure_stream()` cancels a pending close). For Bluetooth headsets: every open/close switches A2DP↔HFP (music cuts, hiss, first samples 0.7–2.5 s late). Trade-off: while open the mic is held, exclusive WDM-KS endpoints block other apps
- **Start beep: now on a warm stream, after first audio on a cold one** — opening a Bluetooth hands-free endpoint blocks 0.7–0.9 s before the first sample arrives (measured: WDM-KS Baseus 0.72 s open / 0.90 s to first audio; WASAPI warm 0.006 s / 0.09 s). `_stream_warm()` (stream open + `mic_state["ok"]` + `active`) decides: warm (stream kept by `[audio] keep_open`) → `play_beep(880, 0.10, "start")` right at the key press; cold → `_arm_start_cue(beep=True)` waits on `recording["first"]` (set in `audio_callback`, up to 3 s) and beeps when audio really flows, logging the delay when >0.25 s. A stop before audio cancels the cue (`recording["gen"]`). Playing the beep at the press on a COLD stream loses the first word (the user starts talking at the beep); the old always-after-first-block cue felt like "no beep" because it came ~0.9 s late, masked by the speaker's own voice
- **Mic menu: single-line pretty names, model-string matching** — WDM-KS hands-free endpoints carry a driver path and CRLF inside the name (`Головной телефон (@System32\drivers\bthhfenum.sys,…;(Baseus Bowie H1s))`): the menu used to show `@System32\drivers\bthhfenum.sy` and saving that name to the ini wrote a multiline value (broken ini). `_pretty_mic_name()` collapses whitespace and shows `Hands-Free (Baseus Bowie H1s)`; `_mic_model()` extracts the model string and `ensure_stream()` matches the ini preference by it too, so every endpoint of that mic (WDM-KS included) is still found. `_save_ini_setting()` now collapses any value to one line
- **Portable single-file exe (owner's decision 20.12.2026)** — `dist\voicebutton.exe` is the only artifact: PyInstaller onefile, no installer, no shortcuts, no registry entries; the model is downloaded on first run into `~/.cache/voicebutton`. The bootloader unpacks the ~128 MB bundle (1144 files) into `%TEMP%\_MEIxxxxxx` at start and removes it on exit: `--selftest` measured 3.6–3.8 s warm and 6.7 s for a fresh exe (antivirus scan); no `_MEI` folder is left after a normal exit (a killed process leaves one). An onedir bundle (exe + `_internal\`) started in ~1.4 s but is 1144 files — the owner rejected both onedir and an Inno Setup installer (`installer/` removed) as "not minimalistic". Settings (`voicebutton.ini`) and `transcribations\` live next to the exe, i.e. next to wherever the single file was put
- **Mic level overlay + beeps** — tkinter topmost bar (bottom-right) fed by RMS in the portaudio callback; green = voice, red = clipping. `SOUND_FEEDBACK` is the master switch, `BEEP_START` / `BEEP_STOP` switch the 880 Hz start and 440 Hz stop beeps separately (ini [feedback] beep_start / beep_stop, default = master)
- **CPU-only: Whisper/CUDA removed (owner's decision 20.12.2026)** — the owner dropped multilingual support and the GPU build: `WhisperEngine`, `detect_device()`, `resolve_engine()`, `get_vram_mb()`, `recommend_model()`, the model chooser, `load_model_with_ui()`, the Engine/Model tray submenus, the CUDA blocks of the spec, the `medium` release and the nvidia wheels in requirements are gone. Bundle 276 → 128 MB (zip 108 → 53 MB), module import −0.18 s (no faster-whisper.vad), faster-whisper/ctranslate2/av/tokenizers/hf_xet excluded in the spec. `LANGUAGE` now only sets the paste locale (CF_LOCALE / CF_HTML)
- **Per-machine config: voicebutton.ini** — optional INI next to script/exe overrides code defaults (gitignored; see voicebutton.ini.example)
- **The engine: GigaAM-v4 (onnx-asr, onnxruntime)** — Whisper small made ~4x the word errors of medium (16% vs 9.5% WER on Russian benchmarks), while medium on a laptop CPU takes 10–20 s per phrase. GigaAM-v4 e2e RNN-T (Сбер, MIT, ru+en, 238M params, ~255 MB int8, punctuation built in) matched Whisper medium on the bench files at 0.12–0.5 s vs 4.2–6.8 s on the same CPU, and was faster than medium even on a GTX 1660 SUPER (0.48 s vs 1.68 s for 14.5 s of speech, same texts). int8 gives the same text as fp32. Owner's decision 15.12.2026: GigaAM-v4 is the working engine everywhere, home and work; 20.12.2026: the only one (Whisper/CUDA removed). It needs three things Whisper did not: (1) Silero VAD gating in `speech_spans()` — the model invents words on pure silence (7 s of room noise → "Спасибо."); the VAD runs in our own onnxruntime session on `assets/silero_vad_v6.onnx` (no faster-whisper dependency); (2) `apply_term_fixes()` — no prompt to hint domain terms, rare abbreviations come out mangled ("СКВ"→САКВ, "ТФЛС"→ТФВС): canonical-case restore + known-mishear map, NO fuzzy matching (word forms are not misspellings); (3) `punctuate_pauses()` — it writes one flowing line across pauses; token timestamps + a ≥1 s gap become ". "
- **Domain vocabulary** — VOCABULARY restores canonical spelling after transcription; TERM_FIXES holds known mishearings (baked: скв, сакаве, тфлс, тфс, метроникс, посаг, эксел, пиф), extended via ini `[prompt] fix = wrong=Right, ...`
- **Model warmup at startup** — dummy transcribe on 1s of zeros right after load (onnx sessions and lazy buffers are initialized before the first real dictation)
- **First-run download with a progress window** — GigaAM files come straight over HTTPS with resume and a stall timeout (`download_gigaam_with_ui()`), into `~/.cache/voicebutton/gigaam-v4-e2e-rnnt` (or `MODEL_CACHE_DIR`); a cached model is loaded behind the indeterminate loading window
- **System tray** — no console window; green/red mic icon shows status. Exit via tray menu. Logs go to `%TEMP%\voicebutton.log`. A tray-less crash shows a MessageBox with the error and the log path (pythonw has no console)
- **LANGUAGE is the paste language now** — GigaAM is ru+en and takes no language hint; `LANGUAGE` (ini `[model] language`) feeds `PASTE_LOCALE` / the CF_HTML `lang` tag only
- **Russian punctuation** — GigaAM's built-in head + `punctuate_pauses()`
- **Cursor-position paste via Ctrl+V, off the hook thread** — the hook callback used to transcribe and then send Ctrl+V from its own thread; the keyboard library dispatches the hook there, so the synthetic paste was dropped intermittently and a blocked hook froze the whole keyboard. Now `stop_and_transcribe()` only stops the stream and starts `_transcribe_worker()`; `paste_text()` logs the foreground window, sends Ctrl+V with small delays from a worker thread and restores the clipboard after 0.7 s
- **Mic: ranked endpoints, released between dictations** — every endpoint of the preferred mic is tried, ranked WDM-KS > WASAPI > DirectSound > MME (on some machines only WDM-KS capture opens; MME gives error 11). With no ini preference the default input of EACH host API is tried — their device names differ for the same physical mic, so name matching missed the working endpoint. Virtual cables and remap endpoints are skipped. The stream is opened on press and closed after stop: WDM-KS capture is exclusive, and holding it while idle blocked other apps from the headset. A missing preferred mic falls back; no mic at all keeps the app alive with the tooltip "No microphone found". The tray Microphone menu shows one entry per physical mic (endpoints grouped by model string)
- **Native-rate capture** — built-in HD Audio mics may refuse 16 kHz in every host API; the stream then opens at the device's native rate and `resample_to()` band-limits to 16 kHz (FFT; plain interpolation for huge buffers). `open_input_stream()` is a simpler opener used only by the diagnostic scripts
- **Frozen restart hygiene** — a restarted one-file exe must not inherit the parent's `_MEI*` environment (it would reuse the parent's extraction dir and PIL/_imaging crashes) and must start with the real cwd; `_restart_app()` strips those variables and relaunches the script or the exe itself
- **`--selftest` flag** — `voicebutton.exe --selftest [wav...]`: loads the engine like startup without tray/hotkeys/single-instance lock, transcribes, writes `%TEMP%\voicebutton-selftest.json`, exit code 0/1. This is how a frozen build is verified
- **No administrator rights (owner's decision 16.12.2026)** — everyday use runs as a standard user: the hook and the paste work in ordinary windows; Windows blocks a plain program only from windows that run elevated, and that case is out of scope. Until backlog item B7 lands the shortcut still carries the run-as-admin flag and the docs still say «Run as Administrator» — never reintroduce the requirement
- **Heavy features live on the branch `features/longform`** — file transcription (F1), online-meeting capture (F2), in-person meeting recording (F3). `main` is the working product: never merge the branch without the owner's word, build releases from `main` only
- **VAD model** — `assets/silero_vad_v6.onnx` (1.2 MB, Silero v6, MIT) is committed to the repo and bundled via spec `datas` (onefile: `sys._MEIPASS/assets/`, onedir: `_internal/assets/`); `speech_spans()` runs it in its own onnxruntime session

## Build
```
pyinstaller voicebutton.spec
```
Output: `dist\voicebutton.exe` — the portable single-file exe

- Build the release: `python build_releases.py` → `dist\voicebutton.exe` (onefile, ~53 MB). One build, CPU-only — nothing is patched in voicebutton.py; `--distpath dist_staging` builds elsewhere while the tray app runs
- Verify what got packed: `.venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton.exe` (green build log proves nothing; the script reads the CArchive TOC — a onedir folder is still accepted — and asserts the Whisper/CUDA stack is absent)
- Then run the frozen build itself: `dist\voicebutton.exe --selftest` (exit code + `%TEMP%\voicebutton-selftest.json`)
- Unit tests (no device needed): `.venv\Scripts\python.exe tests\test_units.py`; benchmarks: `scripts\bench_quality.py record|run`; mic check: `scripts\mic_probe.py` (the old Whisper comparison scripts need faster-whisper, which is no longer a dependency)
- Commits and pushes go through `git.exe` (the repo is Windows-native, autocrlf=true): WSL git shows every file as modified (phantom EOL diffs). Releases go through `scripts/release_publish.py` (WSL python3, REST API; `gh` is not logged in): tag on the commit the bundle was built from → draft → upload with the token from `git.exe credential fill` at runtime (never stored) → asset sizes verified against the local files → publish

## Gotchas
- No administrator rights needed for everyday use (owner's decision 16.12.2026): the hook and the paste work in ordinary windows; only elevated target windows are out of scope. B7 (flip the shortcut flag, the docs and the log line) is still pending in the backlog
- If "Audio is SILENT" — wrong mic endpoint: pick the mic in the tray, or name it in the ini
- On a PC with VB-Cable / Virtual Desktop installed the system default input is a virtual cable and the MME/DirectSound "default" endpoints are `CABLE Output` / `Первичный драйвер записи звука` — a fresh copy with no ini used to open the primary driver and record silence. `ensure_stream()` skips `первичный драйвер`, `primary sound`, `vdvad` too, the `sd.default.device[0]` fallback is skip-checked, and the candidate order is pref → host-API defaults → other real endpoints (WDM-KS → WASAPI → DirectSound → MME) → bare "System default" last
- `speech_spans()` needs `assets/silero_vad_v6.onnx` — bundled via spec `datas` (onefile: `sys._MEIPASS/assets/`); without it the first dictation raises FileNotFoundError
- pystray `Menu(*items)` does NOT accept a title string — a bare "str" among items crashes `_create_menu` AFTER the "Ready" log line. Submenus: `MenuItem("Title", Menu(*items))`. Always verify a new build by checking the process stays alive 30+s, not just by the log
- "Ready" in the log is printed BEFORE the tray menu is built — it is NOT proof the app started
- onnxruntime loads `onnxruntime_providers_shared.dll` at session creation, onnx-asr keeps its feature extractors in `.onnx` data files and reads its own version through `importlib.metadata` at import. A build without them passes the DLL check and dies with `PackageNotFoundError: onnx-asr`. The spec collects all three (`collect_dynamic_libs`, `collect_data_files`, `copy_metadata`) and verify_bundle.py lists them — plus the `excludes` that keep faster_whisper/ctranslate2/av/tokenizers/hf_xet out
- An uncaught exception inside a keyboard-hook callback KILLS the hook thread silently: the tray icon stays alive but ALL hotkeys go dead until restart. Keep every callback fully wrapped in try/except (log.exception + tray status)
- Do not send synthetic keys or run the model on the hook thread (see "paste off the hook thread" above)
- GigaAM must never see pure silence or be cut at short pauses: on silence it invents a word, and with VAD splitting at 1 s a breath at a chunk edge came out as "Okay.". `speech_spans()` splits only at pauses ≥ 3 s (2.5 s inside one utterance is handled cleanly)
- Never add fuzzy matching to term repair: "артикула" is a valid word form, not a misspelled "артикул". New mishearings go into TERM_FIXES / ini `[prompt] fix` as explicit pairs
- `bench_real_1..3.wav` labels in bench_speed.py are shifted by one file (file 1 is 7 s of silence, file 2 holds phrase 1, file 3 the tail of phrase 2 + phrase 3). Fixed-length recording windows let speech slide out of them; `scripts\bench_quality.py record` starts on speech and stops after 1.3 s of silence — use it for new benchmarks
- Two lines of development existed in December 2026 (`main` and `local`); they were merged on 15.12.2026 with voicebutton.py taken from `local`. Check `git log --graph` before assuming a fix is missing — it may live on the other line

## Config (code defaults, overridden by voicebutton.ini)
| Setting | Default | Notes |
|---------|---------|-------|
| GIGAAM_MODEL | "gigaam-v4-e2e-rnnt" | onnx-asr model: ru+en, punctuation built in, ~255 MB int8 |
| GIGAAM_QUANT | int8 | quantization of the GigaAM model |
| SAMPLE_RATE | 16000 | other device rates are resampled to it |
| MIC_DEVICE | None | None = system default input; or substring e.g. "Jabra"; matched across host-API endpoints (also by model string), missing device falls back to default |
| LANGUAGE | "ru" | language of the pasted text: CF_LOCALE / CF_HTML `lang`; "auto" = no locale tag |
| HOTKEY | f9 | push-to-talk key (hold) |
| CONTINUOUS_HOTKEY | f10 | continuous mode toggle |
| HISTORY_KEY | f8 | paste from history (repeated presses go further back) |
| HISTORY_SIZE | 10 | dictations kept in memory |
| FILE_HOTKEY | f11 | record a long dictation into transcribations\transc_*.tsc |
| KEEP_OPEN_S | 0.0 | seconds to keep the mic stream open after a dictation (0 = close at once) |
| PASTE_LOCALE | "auto" | CF_LOCALE of the pasted text: auto = from LANGUAGE, off, or a language / LCID |
| PASTE_FORMAT | "auto" | auto = CF_HTML + text (Word/Outlook proofing language), text = plain |
| SOUND_FEEDBACK | True | master switch for beeps; BEEP_START / BEEP_STOP switch them separately |
| OVERLAY_ENABLED | True | mic level bar bottom-right while recording |
| VOCABULARY | ["Метраникс", ...] | domain terms: canonical spelling restored after transcription |
| TERM_FIXES | {"скв": "САКВ", ...} | known mishearings repaired after transcription; ini [prompt] fix adds pairs |
| LOG_FILE | %TEMP%\voicebutton.log | log file path |
| LOG_MAX_BYTES | 1048576 | 1 MB — log rotation threshold |
| LOG_BACKUP_COUNT | 3 | number of rotated backup files |
| MODEL_CACHE_DIR | None | None = ~/.cache/voicebutton (ini [model] cache_dir) |

## Releases

One pre-built bundle is distributed via GitHub Releases:

| Build | Engine | Needs | Target machine |
|-------|--------|-------|----------------|
| voicebutton.exe (one portable file, ~53 MB) | GigaAM-v4 | no GPU | every Windows x64 PC — the only download |

Build via `python build_releases.py` (PyInstaller + zip, nothing patched). History: v1.5.0 (15.12.2026) shipped three exes including `voicebutton-large.exe`; v1.6.0 (16.12.2026, tag on eb81375) merged cpu + medium; v1.7.x added file transcription (F11), CF_LOCALE/CF_HTML paste, onedir bundles, keep_open; 20.12.2026 the owner dropped multilingual support and the GPU build — Whisper/CUDA removed, CPU-only GigaAM-v4, asset `voicebutton.zip`.
