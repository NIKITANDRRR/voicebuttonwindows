<div align="center">

# VoiceButton

**Push-to-talk voice dictation for Windows**

**English** | [Читать по-русски](README.ru.md)

Hold F9 → speak → release → text appears at your cursor.

GigaAM-v4 on any processor, or Whisper on an NVIDIA GPU. Runs as a system tray app.

[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows10%2F11-success.svg)](#)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Engine](https://img.shields.io/badge/engine-GigaAM--v4%20%C2%B7%20faster--whisper-orange.svg)](#engines-and-models)
[![GPU](https://img.shields.io/badge/GPU-optional-yellow.svg)](#download)

</div>

---

> **Нужна помощь с настройкой компьютера?** Есть подробная пошаговая инструкция:
>
> - 🇷🇺 Русский: [Пошаговая настройка](SETUP_GUIDE.md)
> - 🇬🇧 English: [Setup guide](SETUP_GUIDE_EN.md)

## What it does

VoiceButton sits in your system tray and lets you dictate text into **any** application — Telegram, browser, editor, email, anywhere your cursor is.

- **Hold F9** → records from your mic
- **Release F9** → transcribes and pastes the text at the cursor position
- **Press F10** → continuous mode (for long dictation), press F10 again to stop
- **Press F8** → paste an earlier dictation (each press goes one step back)
- **Clipboard preserved** — your existing clipboard content is saved and restored after paste

## Features

- **Fast on any machine** — the main build runs the [GigaAM-v4](https://github.com/salute-developers/GigaAM) model on the processor: Russian and English with built-in punctuation, Whisper-medium accuracy at a fraction of the wait (see [our tests](#our-tests))
- **Whisper for NVIDIA GPUs** — the second build runs [faster-whisper](https://github.com/SYSTRAN/faster-whisper) medium on CUDA: any language
- **Works with every microphone** — the system default input out of the box; endpoints are ranked per host API (WDM-KS → WASAPI → DirectSound → MME), the native rate is used when a device refuses 16 kHz, the mic is released between dictations, so an idle VoiceButton never blocks other apps, hot-plug handled
- **Paste that lands** — transcription and Ctrl+V run off the keyboard-hook thread, so the text reaches the target window even while the model is busy
- **Russian punctuation** — both engines add commas, periods, and question marks; domain terms (Метраникс, ТФВС, САКВ…) are kept in canonical spelling
- **System tray app** — no console window; green/red mic icon shows status; engine and model switchable from the tray
- **Configurable** — engine, model, language, hotkeys, mic, beeps (tray menus, no file editing)

## Three versions

- **Lightweight — "just the button" (VoiceButton Lite, v1.7.4-lite)** — dictation only: F9 → speak → text pastes, F10 = continuous mode. 57 MB, same engine and accuracy, nothing extra in the menu or the bundle. Safe to give to anyone.
- **Full (v1.7.4)** — everything: file transcription, meeting and online-meeting capture, hotkey remapping, paste into Word/Outlook without squiggles, model/engine/mic choice, history, help, RU/EN interface. Released only after a green release gate (`docs/releases/RELEASE_PROCESS.md`).
- **Previous stable (v1.6.0)** — no conversation recording; for those who want the most conservative build.

All on the [releases page](https://github.com/NIKITANDRRR/voicebuttonwindows/releases).

### Recording conversations — full version only

The full version adds tray items:

- **"Transcribe file…"** — a window opens: pick a file → transcribe → save the text.
- **"Record meeting"** — records a meeting from the microphone into a file, then transcribes it. While recording, the item reads **"Stop recording"**.
- **"Record online meeting"** — records the others (system sound) and you (microphone) as two tracks; on stop, a timecoded «They / Me» dialogue.

> **⚠️ Legal.** Recording conversations and meetings is regulated by law. Before you record, you must:
>
> - get the **consent of all participants** (in Russia, this includes Federal Law No. 152-FZ «On Personal Data»: a person's voice is personal data);
> - follow the **meeting platform's rules** (Zoom, Teams and others may forbid external recording).
>
> The app never records silently: recording starts only on your explicit action (a button or hotkey) and a «● REC» indicator shows on your screen. Other participants do not see that indicator, so warning them and getting consent is on you. Recordings stay on your computer and are never sent anywhere. The user is responsible for complying with the law.

## Download

Two builds, one per engine. Both are single EXEs — no installer.

### VoiceButton — `voicebutton-cpu.exe` — recommended

The main build, for **every** Windows PC or laptop, with or without a graphics card.

- Engine: **GigaAM-v4** (Russian + English, punctuation built in) through [onnxruntime](https://github.com/istupakov/onnx-asr); 255 MB model downloaded on first run
- Accuracy on Russian: on par with the Whisper-medium build — and faster than it even when Whisper runs on a GPU
- Size: 100 MB download
- Works on any x64 processor; no NVIDIA driver, no CUDA, nothing to configure

### `voicebutton-medium.exe` — for NVIDIA owners who prefer Whisper

- Engine: **Whisper medium** on CUDA, any language, 1.5 GB model on first run
- Needs an NVIDIA GPU with 6 GB+ VRAM and a recent driver
- Size: 790 MB download (it carries the CUDA runtime)
- GigaAM is on board too: switch with tray → **Engine**

1. Go to [Releases](../../releases)
2. Download the build. Not sure? Take `voicebutton-cpu.exe`. Just the button, nothing else? `voicebutton-lite.exe` (the Lite release).
3. If Windows SmartScreen says "Windows protected your PC" — **More info → Run anyway**: the app is not signed with a paid certificate, the source is open.
4. **No administrator rights needed** — just double-click the file. Paste won't work only into windows that are themselves running as administrator (a rare case, out of scope).
5. The microphone icon lives in the notification area; on Windows 11 it may be under the "^" overflow (hidden icons). The app shows a notice on startup.
6. Hold F9 and speak. If a key is taken by another app (VS Code: F9 = breakpoint), remap it: tray → Hotkeys… (in Lite — `voicebutton.ini`, `[hotkeys]`).

### From source

```bash
git clone https://github.com/NIKITANDRRR/voicebuttonwindows.git
cd voicebuttonwindows
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python voicebutton.py
```

Run as a standard user — no administrator rights needed.

## Requirements

- Windows 10/11 x64
- `voicebutton-cpu.exe`: any x64 processor. `voicebutton-medium.exe`: NVIDIA GPU with a recent driver
- Python 3.12 (if running from source)
- Microphone — any; the system default input is used unless you pick another one in the tray

## Configuration

Code defaults live at the top of `voicebutton.py`. For per-machine overrides,
copy `voicebutton.ini.example` to `voicebutton.ini` next to the script (or exe)
and uncomment what you need — the ini wins over code defaults.

| Setting | Default | Description |
|---------|---------|-------------|
| `ENGINE` | `"auto"` | `auto` = GigaAM without NVIDIA, Whisper on CUDA; `gigaam` / `whisper` force one. The `cpu` build defaults to `gigaam` |
| `GIGAAM_MODEL` | `"gigaam-v4-e2e-rnnt"` | onnx-asr model for the GigaAM engine: Russian + English, punctuation built in, ~255 MB |
| `MODEL_SIZE` | `"medium"` | Whisper model: tiny/base/small/medium/large-v2/large-v3 |
| `DEVICE` | `"auto"` | `auto` (detect GPU), `"cuda"` or `"cpu"`; the `cpu` build never picks CUDA |
| `COMPUTE_TYPE` | `"auto"` | `auto` = int8_float16 on GPU (3.4x faster) / int8 on CPU |
| `MIC_DEVICE` | `None` | System default input; or a name substring, e.g. `Jabra` — pickable in the tray "Microphone" menu. A missing preferred mic falls back to the default and is picked up again when it returns |
| `LANGUAGE` | `"ru"` | `"ru"` = force Russian, `"auto"` = detect (Whisper; GigaAM is ru + en) |
| `HOTKEY` | `"f9"` | Push-to-talk key (hold) |
| `CONTINUOUS_HOTKEY` | `"f10"` | Continuous mode toggle |
| `HISTORY_KEY` | `"f8"` | Paste from history (repeated presses go further back) |
| `SOUND_FEEDBACK` | `true` | Master switch for beeps; `beep_start` / `beep_stop` switch them separately |
| `OVERLAY_ENABLED` | `true` | Mic level bar bottom-right while recording |
| `VOCABULARY` | `["Метраникс", ...]` | Domain terms: appended to the initial prompt (Whisper), canonical spelling restored after transcription (GigaAM) |
| `TERM_FIXES` | `{"скв": "САКВ", ...}` | Known mishearings repaired after transcription (GigaAM); extend via ini `[prompt] fix = wrong=Right, ...` |

A few more settings are ini-only (add the section to `voicebutton.ini`):

| Section | Key | Default | Description |
|---------|-----|---------|-------------|
| `[log]` | `texts` | `false` | `false` keeps dictation texts out of the log (only service lines and numbers); `true` writes them |
| `[meetings]` | `dir` | *(empty)* | Folder for meeting recordings; empty = `Documents\VoiceButton\Meetings` |
| `[hotkeys]` | `meeting` | *(empty)* | Key to start/stop meeting recording; empty = tray menu only |

## Engines and models

**First run**: the GigaAM engine has a single model — the app downloads it (~255 MB)
with a progress window and starts. The Whisper engine shows a model picker before
downloading anything — hardware check, ★ on the recommended size, models over your
VRAM disabled; the choice is saved to `voicebutton.ini`.

Any time later: right-click the tray icon → **Engine** to switch between GigaAM and
Whisper, → **Model** for the Whisper size. A choice is saved to `voicebutton.ini`
and restarts the app.

| Machine | Recommended |
|---------|-------------|
| any PC or laptop, with or without NVIDIA | GigaAM-v4 (`voicebutton-cpu.exe`) |
| NVIDIA, prefer Whisper, 10 GB+ VRAM | large-v3 |
| NVIDIA, prefer Whisper, 5–10 GB VRAM | medium |
| NVIDIA, prefer Whisper, 2.5–5 GB VRAM | small |

## Our tests

Everything below was measured on the owner's own voice and microphone with the
app's real code paths (same VAD, prompt and term repair), not with lab wrappers.

### Same audio, four engines — 15.12.2026, home PC (Ryzen 5 8400F, GTX 1660 SUPER, Jabra mic)

Two live phrases, 35 words, with the domain terms САКВ, ТЭО, ТФВС:

| Engine | Word errors | Domain terms | Short phrase (4 s of speech) | Long phrase (14.5 s of speech) |
|--------|-------------|--------------|------------------------------|--------------------------------|
| **GigaAM-v4, CPU** | 1 of 35 | 3/3 | 0.15 s | 0.48 s |
| Whisper medium, GPU | 1 of 35 | 3/3 | 1.07 s | 1.68 s |
| Whisper small, CPU | 2 of 35 | 3/3 | 1.56 s | 2.53 s |
| Whisper large-v3, CPU | 3 of 35 | 3/3 | 8.35 s | 11.76 s |

Domain terms are counted as whole words: the reference has three distinct terms — САКВ, ТЭО, ТФВС. The first version of the table said «4/4» because «САК» was counted inside «САКВ» (fixed in the scoring script, 26.12.2026).

The one "error" of both leaders is the same word — "в локалки" where the reference
says "в локалке" — most likely the speaker's own wording. On Whisper the processor
matters a lot: medium took 4.2–6.8 s per phrase on this desktop CPU (14.12.2026),
which is 10–20 s on a laptop. GigaAM-v4 does not care: 0.1–0.5 s.

A 7-second file of pure silence comes back empty from GigaAM — only because the
recording is gated by a voice-activity detector first; without that gate the model
invented "Спасибо." on room noise.

### What public benchmarks say (different test sets — the direction is reliable, exact ratios are not)

- Whisper, Russian, share of wrong words: large-v3 5.3 %, large-v3-turbo 6.0 %, medium 9.5 %, small 16.2 % (whisper.cpp / typewhisper set)
- GigaAM-v4 RNN-T: Golos Crowd 4.56 %, Golos Farfield 3.62 %, Russian LibriSpeech 3.69 %, Common Voice 2.29 % (Salute developers, model card)

### Field result

The owner's work laptop has no graphics card. It used to fall back to Whisper small;
since 15.12.2026 it runs GigaAM-v4 — "very fast, the quality is just great" (his words).

### How to repeat on your machine

```bash
.venv\Scripts\python.exe scripts\bench_quality.py record   # read 20 phrases, ~5 minutes
.venv\Scripts\python.exe scripts\bench_quality.py run      # CPU candidates: errors, terms, time
.venv\Scripts\python.exe scripts\bench_compare.py          # GigaAM vs Whisper (GPU and CPU) on the home bench phrases
```

Recordings and results stay in `scripts\bench_wavs\<computer>\` (not committed).

## Checking an installation

- **Selftest of a build** — `voicebutton.exe --selftest` loads the engine exactly like
  startup (no tray, no hotkeys, so it works while the app is running), transcribes a
  second of silence or the WAV files you pass, and writes
  `%TEMP%\voicebutton-selftest.json`; the exit code is 0 on success.
  `--engine gigaam|whisper --device cpu|cuda` checks a specific path.
- **Microphones** — `scripts\mic_probe.py` opens every input device and prints which
  ones deliver sound (from source, with the project venv).
- **Log** — `%TEMP%\voicebutton.log` holds every recognised phrase with its timing.

## Build from source

```bash
pip install pyinstaller
pyinstaller voicebutton.spec
```

Output: `dist/voicebutton.exe`

### Building the releases

```bash
.venv\Scripts\python.exe build_releases.py          # both builds
.venv\Scripts\python.exe build_releases.py cpu      # one of them
```

One source, two EXEs. The script patches two defaults in `voicebutton.py` before
each PyInstaller run and restores them afterwards: `MODEL_SIZE` and `ENGINE` —
`gigaam` for `voicebutton-cpu.exe`, `auto` for `voicebutton-medium.exe`. The CPU
build also sets `VOICEBUTTON_VARIANT=cpu` for the spec, which leaves the CUDA runtime
out of the bundle (100 MB instead of ~790 MB).

A green build log proves nothing about runtime DLLs, so check the artifact and run it:

```bash
.venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton-cpu.exe dist\voicebutton-medium.exe
dist\voicebutton-cpu.exe --selftest            # exit code 0 + %TEMP%\voicebutton-selftest.json
.venv\Scripts\python.exe tests\test_units.py   # 12 unit tests, no device needed
```

## How it works

```
F9 held → the best available mic endpoint is opened (any host API; native rate if 16 kHz is refused)
F9 released → mic released; a worker thread transcribes
            (GigaAM: VAD gate → domain-term repair → punctuation at pauses
            | Whisper: VAD + Russian punctuation hint)
            → text copied to clipboard
            → Ctrl+V pasted at cursor from a worker thread
            → original clipboard restored
```

## Where are models stored?

On first launch, VoiceButton downloads its recognition model: GigaAM-v4 (~255 MB)
for the `cpu` build, Whisper medium (~1.5 GB) for the `medium` build. Models are
cached for subsequent runs.

**Default cache location (Windows):**
```
C:\Users\<your-user>\.cache\huggingface\hub\
```

You can change this by setting `MODEL_CACHE_DIR` at the top of `voicebutton.py`.

To free disk space, simply delete the `faster-whisper-*` folder (or
`models--istupakov--gigaam-v4-onnx` for GigaAM) — the model will re-download on next run.

## Setup guide

For the full walkthrough — choosing a build, first launch, troubleshooting — see:

- 🇷🇺 [Пошаговая настройка](SETUP_GUIDE.md) (Russian)
- 🇬🇧 [Setup guide](SETUP_GUIDE_EN.md) (English)

## Three steps if it won't start

1. Tray → **Microphone**: check which device is selected (the real name is shown next to "System default").
2. Tray → **"Open log folder"** — find the line with an error.
3. Open an issue in the repository and attach the log.

## Privacy

All audio is processed on this computer and is never sent anywhere. By default the log does **not** store your dictation texts — only service lines and numbers. To enable the texts in the log (for debugging), set `texts=true` in the `[log]` section of `voicebutton.ini`.

## Logs

When running as tray app, logs are written to:
```
%TEMP%\voicebutton.log
```

Logs auto-rotate: max 1 MB per file, 3 backup files kept (4 MB total).

### Where to send the log

Found a bug or need help? Open an issue in the repository and attach `voicebutton.log`. The tray menu **"Open log folder"** opens the folder with it.

## Liability

The authors and distributors bear NO responsibility whatsoever — for anything, under any
circumstances — for the use of the software and its consequences, including conversation
recordings. The software is provided "as is", without warranty of any kind.

Use it however you like, at your own risk. Before the law, the conversation participants and
third parties, only the person who uses the software answers. The authors are not involved.

## Community

The author's channel — «Мы там штуки делаем» (@shtuki_delaem): how AI things work under the hood and what the tokens cost.
https://t.me/shtuki_delaem

## License

MIT
