# AGENTS.md — VoiceButton

## Project
Push-to-talk voice transcription for Windows. Hold F9, speak, release → text pasted into active window at cursor position. F10 toggles continuous mode. Runs as system tray icon. Clipboard is preserved.

## Architecture
Single-file app: `voicebutton.py`

Flow: keyboard hook → sd.InputStream capture → faster-whisper transcribe (with Russian punctuation prompt) → save clipboard → pyperclip+Ctrl+V via keyboard lib → restore clipboard

## Docs
- `SETUP_GUIDE.md` (RU) / `SETUP_GUIDE_EN.md` (EN) — step-by-step computer setup for users: GPU check, NVIDIA driver install, choosing medium vs large build, first run, troubleshooting. Linked from the README header. Keep wording neutral (no "beginners/newbies" framing), formal "вы"/"you" address.

## Key Decisions
- **Hotkey: F9** — Right Shift caused Windows Sticky Keys popup; Right Alt = AltGr on RU (not detectable); Scroll Lock = OS-handled; F9 is unused and clean
- **F10 = continuous mode** — dedicated key (was double-click F9 with a 0.35s wait on EVERY dictation; now release transcribes immediately)
- **F8 = paste from history** — last 10 dictations kept in memory; each further F8 press goes one step back, new dictation resets position. Tray "History" submenu lists them too. Covers the "focus moved, text landed nowhere" case
- **Mic level overlay + beeps** — tkinter topmost bar (bottom-right) fed by RMS in the portaudio callback; green = voice, red = clipping. winsound beep 880 Hz on record start, 440 Hz on stop. Muteable instantly via tray checkbox "Beeps (start/stop)" (also persists to ini [feedback] sound; no restart needed)
- **Model picker in tray (GPU-aware advice)** — "Model" submenu: recommend_model() maps VRAM (nvidia-smi) → tiny/base/small/medium/large-v3, marks ★; models over available VRAM disabled. Choosing saves size to voicebutton.ini (comments preserved) and restarts the app (spawn + exit; no hook race — new instance binds hotkeys only after model load)
- **Per-machine config: voicebutton.ini** — optional INI next to script/exe overrides code defaults (gitignored; see voicebutton.ini.example). Keeps repo and installed copies from diverging: work laptop = small/cpu, home PC = medium/cuda, same code
- **Domain vocabulary** — VOCABULARY terms (Метраникс, ТФВС, САКВ...) appended to initial_prompt; fixes "Metronics"-type errors. Overridable via ini `terms`
- **Model warmup at startup** — dummy transcribe on 1s of zeros right after load, so first real dictation isn't slow. The generator MUST be iterated (`for _ in segments`) — faster-whisper is lazy, `model.transcribe()` alone warms nothing
- **System tray** — no console window; green/red mic icon shows status (idle/recording). Exit via tray menu. Logs go to `%TEMP%\voicebutton.log`
- **Russian forced by default** — LANGUAGE="ru"; "auto" caused English background audio (YouTube) to leak into dictation
- **Russian punctuation** — initial_prompt with sample punctuated Russian text makes Whisper add commas/periods in dictation
- **Cursor-position paste via Ctrl+V** — uses keyboard library (not pyautogui) for key simulation. Clipboard saved before paste, restored 300ms after
- **Mic: dynamic resolution, any machine** — default = system input (works on every PC); ini [audio] mic (substring) is optional. ensure_stream() re-resolves before EVERY recording: preferred mic unplugged → falls back to system default (logged, no break); replugged → picked up again; no mic at all → app stays alive, tray tooltip "No microphone found". Jabra Speak 710 note: Realtek default records silence on the dev machine, hence the ini override there
- **Admin required** — `keyboard` hook needs elevated privileges on Windows
- **Auto CPU fallback** — if no NVIDIA driver/CUDA, программа сама переключается на CPU (int8). Пользователь видит в трее "CPU mode (no GPU)"
- **VAD model** — `silero_vad_v6.onnx` must be included in PyInstaller datas (spec file)

## Build
```
pyinstaller voicebutton.spec
```
Output: `dist/voicebutton.exe`

- Build both releases: `python build_releases.py` → `dist/voicebutton-medium.exe`, `dist/voicebutton-large.exe`
- Requires `.venv` with `nvidia-cublas-cu12==12.4.5.8` + `nvidia-cuda-runtime-cu12==12.4.127` installed (spec raises a clear error otherwise)
- Kill any running voicebutton.exe first — a live process locks `dist/` and PyInstaller dies with `PermissionError [WinError 5]`
- Verify DLLs actually got packed: `.venv\Scripts\python.exe scripts/verify_bundle.py dist\voicebutton-medium.exe` (green build log proves nothing)

## Gotchas
- Run as Administrator — otherwise keyboard hook silently fails
- If "Audio is SILENT" — wrong mic device, change MIC_DEVICE in config
- `vad_filter=True` requires silero_vad onnx in assets — bundled via spec `datas`
- PyInstaller one-file mode: all DLLs packed into single exe, first run slower (extraction)
- pystray `Menu(*items)` does NOT accept a title string — a bare "str" among items crashes `_create_menu` with `'str' object has no attribute 'visible'` AFTER the "Ready" log line (app dies before the tray icon shows). Submenus: `MenuItem("Title", Menu(*items))`. Always verify a new build by checking the process stays alive 30+s, not just by the log
- "Ready" in the log is printed BEFORE the tray menu is built — it is NOT proof the app started; a crash can happen seconds later in `icon.run()`
- CUDA Toolkit is NOT required for the ready EXE — the NVIDIA driver alone is enough. cuBLAS/cuDART are bundled from pip packages `nvidia-cublas-cu12==12.4.5.8` + `nvidia-cuda-runtime-cu12==12.4.127` (spec pulls DLLs from `.venv/Lib/site-packages/nvidia/*/bin` — a build machine must have them pip-installed; from source they must be installed separately, see faster-whisper GPU docs). cuDNN is NOT needed (verified on RTX 4070, large-v3). Exe size balloons to ~600 MB — that's the price of cuBLAS (cublasLt64_12.dll alone is ~450 MB), don't "fix" it by dropping DLLs
- ctranslate2 loads cuBLAS LAZILY (LoadLibrary at the FIRST transcribe, not at import): PyInstaller's dependency scanner never sees it, so a build without an explicit `binaries=[(cublas...)]` entry starts with a green tray and crashes on the first F9. Any runtime-LoadLibrary'd DLL needs a manual spec entry
- An uncaught exception inside a keyboard-hook callback KILLS the hook thread silently: the tray icon stays alive but ALL hotkeys go dead until restart (first seen in the wild: missing cuBLAS on a clean machine). `stop_and_transcribe()` is fully wrapped in try/except (log.exception + tray "Error (see log)") — keep it that way for every callback

## Config (code defaults, overridden by voicebutton.ini)
| Setting | Default | Notes |
|---------|---------|-------|
| MODEL_SIZE | medium | tiny/base/small/medium/large-v2/large-v3 |
| DEVICE | auto | auto=detect GPU, "cuda"/"cpu" to force |
| COMPUTE_TYPE | auto | auto → int8_float16 on GPU (3.4x faster, same quality), int8 on CPU |
| SAMPLE_RATE | 16000 | whisper expects 16kHz |
| MIC_DEVICE | None | None = system default input (any PC); or substring e.g. "Jabra"; re-resolved before each recording, missing device falls back to default |
| LANGUAGE | "ru" | "auto" = detect |
| BEAM_SIZE | 5 | beam search width (1 = fastest) |
| HOTKEY | f9 | push-to-talk key (hold) |
| CONTINUOUS_HOTKEY | f10 | continuous mode toggle |
| HISTORY_KEY | f8 | paste from history (repeated presses go further back) |
| HISTORY_SIZE | 10 | dictations kept in memory |
| SOUND_FEEDBACK | True | beep on record start (880 Hz) / stop (440 Hz); tray checkbox toggles it live |
| OVERLAY_ENABLED | True | mic level bar bottom-right while recording |
| INITIAL_PROMPT | "Привет, как..." | Russian text hint for punctuation |
| VOCABULARY | ["Метраникс", ...] | domain terms appended to initial_prompt |
| LOG_FILE | %TEMP%\voicebutton.log | log file path |
| LOG_MAX_BYTES | 1048576 | 1 MB — log rotation threshold |
| LOG_BACKUP_COUNT | 3 | number of rotated backup files |
| VRAM_MIN_GB | {medium:5, large-v3:10, ...} | minimum VRAM per model (pre-load check via nvidia-smi) |
| MODEL_DOWNLOAD_GB | {medium:1.5, large-v3:3.0, ...} | approximate download size for first-run UI |
| MODEL_CACHE_DIR | None | None = HuggingFace default (~/.cache/huggingface/hub) |

## Releases

Two pre-built EXE variants are distributed via GitHub Releases:

| Build | MODEL_SIZE | VRAM | Target GPU |
|-------|-----------|------|------------|
| voicebutton-medium.exe | medium | 6 GB+ | RTX 2060/3060/4060 |
| voicebutton-large.exe | large-v3 | 10 GB+ | RTX 3080/4070/4080 |

Build both via `python build_releases.py` (patches MODEL_SIZE, runs PyInstaller, renames output, restores original).
