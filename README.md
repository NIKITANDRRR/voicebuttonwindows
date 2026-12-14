<div align="center">

# VoiceButton

**Push-to-talk voice dictation for Windows**

Hold F9 → speak → release → text appears at your cursor.

Powered by faster-whisper (NVIDIA CUDA) or GigaAM (CPU), runs as a system tray app.

[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows10%2F11-success.svg)](#)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Whisper](https://img.shields.io/badge/engine-faster--whisper-orange.svg)](https://github.com/SYSTRAN/faster-whisper)
[![CUDA](https://img.shields.io/badge/GPU-CUDA-yellow.svg)](#)

</div>

---

> **Нужна помощь с настройкой компьютера?** Есть подробная пошаговая инструкция:
>
> - 🇷🇺 Русский: [Пошаговая настройка](SETUP_GUIDE.md)
> - 🇬🇧 English: [Setup guide](SETUP_GUIDE_EN.md)

## What it does

VoiceButton sits in your system tray and lets you dictate text into **any** application — Telegram, browser, editor, email, anywhere your cursor is.

- **Hold F9** → records from your mic
- **Release F9** → transcribes via Whisper and pastes the text at cursor position
- **Press F10** → continuous mode (for long dictation), press F10 again to stop
- **Clipboard preserved** — your existing clipboard content is saved and restored after paste

## Features

- **GPU builds** — CUDA-accelerated transcription via [faster-whisper](https://github.com/SYSTRAN/faster-whisper): ~1 second for 5 seconds of speech on the medium model
- **CPU build** (`voicebutton-cpu.exe`) — [GigaAM-v4](https://github.com/salute-developers/GigaAM) through [onnxruntime](https://github.com/istupakov/onnx-asr): Russian and English on any x64 processor, Whisper-medium accuracy at a fraction of the wait (~20x faster than Whisper medium on the same CPU)
- **VAD filter** — silence is automatically trimmed
- **Russian punctuation** — both engines add commas, periods, and question marks automatically
- **System tray app** — no console window, green/red mic icon shows status
- **Clipboard-safe** — saves and restores your clipboard around paste
- **Any microphone** — the system default input works out of the box; unusual devices (stereo-only, 48 kHz-only, Bluetooth headsets) are handled automatically, hot-plug included
- **Configurable** — engine, model, language, hotkeys, mic (tray menus, no file editing)

## Download

### Option 1: Ready-to-use EXE (recommended)

Three builds, one per machine type:

| Build | Engine | Needs | Accuracy (Russian) | Speed | Best for |
|-------|-------|---------------|----------|-------|----------|
| **voicebutton-medium.exe** | Whisper medium | NVIDIA GPU, **6 GB+** VRAM | Good | ~1s / 5s speech | RTX 2060, 3060, 4060 and similar |
| **voicebutton-large.exe** | Whisper large-v3 | NVIDIA GPU, **10 GB+** VRAM | Best | ~3s / 5s speech | RTX 3080, 4070, 4080 and similar |
| **voicebutton-cpu.exe** | GigaAM-v4 | **no GPU** — any Windows x64 PC | ≈ Whisper medium | ~0.3s / 5s speech (desktop CPU) | laptops and office PCs without NVIDIA |

1. Go to [Releases](../../releases)
2. Download the EXE matching your machine. **No NVIDIA card? Take `voicebutton-cpu.exe`** — it is also 6x smaller (100 MB), because it does not carry the CUDA runtime
3. **Right-click → Run as Administrator** (required for keyboard hook)
4. Hold F9 and speak

> **Which one to choose?** If unsure, start with `voicebutton-medium.exe`. It runs on most modern GPUs and accuracy is already very good for Russian and English. Without an NVIDIA card, `voicebutton-cpu.exe` is both faster and noticeably more accurate on Russian than the old CPU fallback (Whisper small).

### Option 2: From source

```bash
git clone https://github.com/NIKITANDRRR/voicebuttonwindows.git
cd voicebuttonwindows
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python voicebutton.py
```

Run as **Administrator** (required for keyboard hook).

## Requirements

- Windows 10/11 x64
- GPU builds: NVIDIA GPU with a recent driver. CPU build: any x64 processor, no GPU needed
- Python 3.12 (if running from source)
- Microphone — any; the system default input is used unless you pick another one in the tray

## Configuration

Code defaults live at the top of `voicebutton.py`. For per-machine overrides,
copy `voicebutton.ini.example` to `voicebutton.ini` next to the script (or exe)
and uncomment what you need — the ini wins over code defaults.

| Setting | Default | Description |
|---------|---------|-------------|
| `MODEL_SIZE` | `"medium"` | Whisper model: tiny/base/small/medium/large-v2/large-v3 |
| `ENGINE` | `"auto"` | `auto` = GigaAM without NVIDIA, Whisper on CUDA; `gigaam` / `whisper` force one. The CPU build defaults to `gigaam` |
| `GIGAAM_MODEL` | `"gigaam-v4-e2e-rnnt"` | onnx-asr model for the GigaAM engine: Russian + English, punctuation built in, ~255 MB |
| `DEVICE` | `"auto"` | `auto` (detect GPU), `"cuda"` or `"cpu"` |
| `COMPUTE_TYPE` | `"auto"` | `auto` = int8_float16 on GPU (3.4x faster) / int8 on CPU |
| `MIC_DEVICE` | `None` | System default input (any PC); or name substring, e.g. `Jabra` — pickable in the tray "Microphone" menu. If the named mic goes missing (unplugged/disconnected), the app automatically falls back to the system default and picks it up again when it returns |
| `LANGUAGE` | `"ru"` | `"ru"` = force Russian, `"auto"` = detect |
| `HOTKEY` | `"f9"` | Push-to-talk key (hold) |
| `CONTINUOUS_HOTKEY` | `"f10"` | Continuous mode toggle |
| `HISTORY_KEY` | `"f8"` | Paste from history (repeated presses go further back) |
| `SOUND_FEEDBACK` | `true` | Beep on record start (880 Hz) / stop (440 Hz) |
| `OVERLAY_ENABLED` | `true` | Mic level bar overlay bottom-right while recording |
| `VOCABULARY` | `["Метраникс", ...]` | Domain terms: appended to the initial prompt (Whisper), spelling restored after transcription (GigaAM) |
| `TERM_FIXES` | `{"скв": "САКВ", ...}` | Known mishearings repaired after transcription (GigaAM); extend via ini `[prompt] fix = wrong=Right, ...` |

## Model selection

**First run** (fresh machine, no model downloaded, nothing chosen yet): with the
Whisper engine the app shows a model picker BEFORE downloading anything — hardware
check, ★ on the recommended size, models over your VRAM disabled. The choice is
saved to `voicebutton.ini`. The GigaAM engine has a single model and simply loads it
(~255 MB).

Any time later: right-click the tray icon → **Engine** to switch between GigaAM and
Whisper, → **Model** for the Whisper size — same advice, same picker; a choice is
saved to `voicebutton.ini` and restarts the app.

| Hardware | Recommended |
|----------|-------------|
| NVIDIA, 10 GB+ VRAM | large-v3 |
| NVIDIA, 5-10 GB VRAM | medium |
| NVIDIA, 2.5-5 GB VRAM | small |
| no NVIDIA GPU | GigaAM-v4 (`voicebutton-cpu.exe`); Whisper small only if you switch the engine to Whisper |

## Build from source

```bash
pip install pyinstaller
pyinstaller voicebutton.spec
```

Output: `dist/voicebutton.exe`

### Building the releases (medium + large + cpu)

```bash
.venv\Scripts\python.exe build_releases.py          # all three
.venv\Scripts\python.exe build_releases.py cpu      # one of them
```

One source, three EXEs. The script patches two defaults in `voicebutton.py` before
each PyInstaller run and restores them afterwards: `MODEL_SIZE` (medium / large-v3)
and `ENGINE` — `auto` for the GPU builds, `gigaam` for `voicebutton-cpu.exe`. The CPU
build also sets `VOICEBUTTON_VARIANT=cpu` for the spec, which leaves the CUDA runtime
out of the bundle (100 MB instead of ~600 MB).

A green build log proves nothing about runtime DLLs, so check the artifact and run it:

```bash
.venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton-cpu.exe dist\voicebutton-medium.exe
dist\voicebutton-cpu.exe --selftest            # exit code 0 + %TEMP%\voicebutton-selftest.json
```

## How it works

```
F9 held → sounddevice captures audio (16 kHz mono; other formats converted)
F9 released → engine transcribes (Whisper: VAD + Russian punctuation hint
            |  GigaAM: VAD + domain-term repair + punctuation at pauses)
            → text copied to clipboard
            → Ctrl+V pasted at cursor via keyboard lib
            → original clipboard restored after 300ms
```

## Where are models stored?

On first launch, VoiceButton downloads its recognition model: the CPU build pulls
GigaAM-v4 (~255 MB), the GPU builds the Whisper model (~1.5 GB for medium, ~3 GB for
large). Models are cached for subsequent runs.

**Default cache location (Windows):**
```
C:\Users\<your-user>\.cache\huggingface\hub\
```

You can change this by setting `MODEL_CACHE_DIR` at the top of `voicebutton.py`.

To free disk space, simply delete the `faster-whisper-*` folder (or
`models--istupakov--gigaam-v4-onnx` for GigaAM) — the model will re-download on next run.

## Checking an installation

- **Selftest of a build** — `voicebutton.exe --selftest` loads the engine exactly like
  startup (no tray, no hotkeys, so it works while the app is running), transcribes a
  second of silence or the WAV files you pass, and writes
  `%TEMP%\voicebutton-selftest.json`; the exit code is 0 on success.
  `--engine gigaam|whisper --device cpu|cuda` checks a specific path.
- **Microphones** — `scripts\mic_probe.py` opens every input device the way the app
  does and prints which ones deliver sound (from source, with the project venv).
- **Recognition quality on your voice** — `scripts\bench_quality.py record` then
  `run`: 20 phrases through every CPU candidate, with word error rate, domain-term
  hits and time per phrase.

## Setup guide

For the full walkthrough — GPU check, NVIDIA driver, picking a build, first launch — see:

- 🇷🇺 [Пошаговая настройка](SETUP_GUIDE.md) (Russian)
- 🇬🇧 [Setup guide](SETUP_GUIDE_EN.md) (English)

## Logs

When running as tray app, logs are written to:
```
%TEMP%\voicebutton.log
```

Logs auto-rotate: max 1 MB per file, 3 backup files kept (4 MB total).

## License

MIT
