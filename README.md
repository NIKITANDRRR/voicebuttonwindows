<div align="center">

# VoiceButton

**Push-to-talk voice dictation for Windows**

**English** | [Читать по-русски](README.ru.md)

Hold F9 → speak → release → text appears at your cursor.

GigaAM-v4 on any processor — Russian and English, no GPU needed. Runs as a system tray app.

[![Python](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows10%2F11-success.svg)](#)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Engine](https://img.shields.io/badge/engine-GigaAM--v4-orange.svg)](#engine-and-model)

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
- **Press F11** → long dictation straight into a file: `transcribations\transc_HHMMSS_DDMMYYYY.tsc` (press again to stop; pause/finish buttons on the overlay)
- **Clipboard preserved** — your existing clipboard content is saved and restored after paste

## Features

- **Fast on any machine** — runs the [GigaAM-v4](https://github.com/salute-developers/GigaAM) model on the processor: Russian and English with built-in punctuation, Whisper-medium accuracy at a fraction of the wait (see [our tests](#our-tests))
- **CPU only** — no NVIDIA driver, no CUDA, no GPU build to choose: one bundle for every Windows x64 PC
- **Works with every microphone** — the system default input out of the box; endpoints are ranked per host API (WDM-KS → WASAPI → DirectSound → MME), the native rate is used when a device refuses 16 kHz, the mic is released between dictations, so an idle VoiceButton never blocks other apps, hot-plug handled
- **Beeps on Bluetooth headsets too** — while a hands-free mic is recording the headset mutes its A2DP (music) output; VoiceButton plays its 880/440 Hz beeps into the headset's own hands-free render pin (opened after the capture stream and verified to be flowing), so the beep is heard in call mode as well
- **Paste that lands** — transcription and Ctrl+V run off the keyboard-hook thread, so the text reaches the target window even while the model is busy
- **Russian punctuation** — the engine adds commas, periods, and question marks; domain terms (Метраникс, ТФВС, САКВ…) are kept in canonical spelling
- **System tray app** — no console window; green/red mic icon shows status; microphone, beeps and history live in the tray, and a tray item (**Освободить микрофон**) releases the held mic at once instead of waiting for `keep_open`
- **Configurable** — hotkeys (tray → **Hotkeys…**: any key or combo like `ctrl+shift+f9`, saved to the ini and rebound live), mic, beeps, paste locale, domain terms (tray menus or `voicebutton.ini`)

## Download

**`voicebutton.exe`** — one portable file (~53 MB). No installer, no shortcuts, no registry entries: put it in any folder and run it. To remove the app, delete the file (and `~/.cache/voicebutton`, the model cache).

**Self-contained folder (offline).** To hand the app to another user together with the model, put a `model` folder with the five model files next to `voicebutton.exe` (`config.json`, `v4_rnnt_encoder.int8.onnx`, `v4_rnnt_e2e_decoder.int8.onnx`, `v4_rnnt_e2e_joint.int8.onnx`, `v4_rnnt_e2e_vocab.txt` — they are in the cache `%USERPROFILE%\.cache\huggingface\hub\models--istupakov--gigaam-v4-onnx\snapshots\<hash>\`) and add to `voicebutton.ini`:

```ini
[model]
cache_dir = model
```

A relative path is resolved against the ini/exe folder, so the folder can be renamed or moved. 7 files in total: the exe, the ini and the five model files; no internet needed on first run.

### VoiceButton — CPU only

For **every** Windows PC or laptop, with or without a graphics card.

- Engine: **GigaAM-v4** (Russian + English, punctuation built in) through [onnxruntime](https://github.com/istupakov/onnx-asr); 255 MB model downloaded on first run
- Accuracy on Russian: on par with Whisper-medium — and faster than it even on a GPU
- Size: ~53 MB, one file
- Works on any x64 processor; no NVIDIA driver, no CUDA, nothing to configure

1. Go to [Releases](../../releases)
2. Download `voicebutton.exe` and run it (put it in a folder of your choice first).
3. **Right-click → Run as Administrator** (required for the keyboard hook)
4. Hold F9 and speak

### From source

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
- Any x64 processor; no GPU, no CUDA, no NVIDIA driver needed
- Python 3.12 (if running from source)
- Microphone — any; the system default input is used unless you pick another one in the tray

## Configuration

Code defaults live at the top of `voicebutton.py`. For per-machine overrides,
copy `voicebutton.ini.example` to `voicebutton.ini` next to the script (or exe)
and uncomment what you need — the ini wins over code defaults.

| Setting | Default | Description |
|---------|---------|-------------|
| `GIGAAM_MODEL` | `"gigaam-v4-e2e-rnnt"` | onnx-asr model (Russian + English, punctuation built in, ~255 MB); there is no other engine |
| `MIC_DEVICE` | `None` | System default input; or a name substring, e.g. `Jabra` — pickable in the tray "Microphone" menu. A missing preferred mic falls back to the default and is picked up again when it returns |
| `LANGUAGE` | `"ru"` | Language of the pasted text (CF_LOCALE / CF_HTML `lang`): `ru`, `en`, …; `auto` = no locale tag |
| `HOTKEY` | `"f9"` | Push-to-talk key (hold) |
| `CONTINUOUS_HOTKEY` | `"f10"` | Continuous mode toggle |
| `HISTORY_KEY` | `"f8"` | Paste from history (repeated presses go further back) |
| `FILE_HOTKEY` | `"f11"` | Record a long dictation into `transcribations\transc_*.tsc` (press again to stop) |
| `KEEP_OPEN_S` | `0.0` | Seconds to keep the mic stream open after a dictation (0 = close at once). For a Bluetooth hands-free headset set **120**: a cold start takes 2–3 s while the SCO link comes up, so after the timeout every press would wait again; while the stream is open the headset stays in call mode (its A2DP music is muted) and the mic is held; the tray item **Освободить микрофон** closes the stream at once |
| `PASTE_LOCALE` | `"auto"` | CF_LOCALE of the pasted text: `auto` = from `LANGUAGE`, `off`, or a language code / numeric LCID |
| `PASTE_FORMAT` | `"auto"` | `auto` = CF_HTML + text (Word/Outlook proofing language, zero letter-spacing), `text` = plain text |
| `SOUND_FEEDBACK` | `true` | Master switch for beeps; `beep_start` / `beep_stop` switch them separately |
| `OVERLAY_ENABLED` | `true` | Mic level bar bottom-right while recording |
| `VOCABULARY` | `["Метраникс", ...]` | Domain terms: canonical spelling restored after transcription |
| `TERM_FIXES` | `{"скв": "САКВ", ...}` | Known mishearings repaired after transcription (GigaAM); extend via ini `[prompt] fix = wrong=Right, ...` |

## Engine and model

One engine, one model: **GigaAM-v4** via onnx-asr / onnxruntime on the CPU —
Russian + English, punctuation built in, ~255 MB int8 model. On first run the
app downloads it with a progress window and starts. There is no engine or model
picker any more: the Whisper/CUDA build was removed (20.12.2026) — the tray has
Microphone, Beeps and History instead.

## Our tests

Everything below was measured on the owner's own voice and microphone with the
app's real code paths (same VAD, prompt and term repair), not with lab wrappers.

### Same audio, four engines — 15.12.2026, home PC (Ryzen 5 8400F, GTX 1660 SUPER, Jabra mic)

Two live phrases, 35 words, with the domain terms САКВ, ТЭО, ТФВС. The Whisper
rows are history: the GPU/Whisper engine was removed on 20.12.2026, GigaAM-v4 on
CPU stayed.

| Engine | Word errors | Domain terms | Short phrase (4 s of speech) | Long phrase (14.5 s of speech) |
|--------|-------------|--------------|------------------------------|--------------------------------|
| **GigaAM-v4, CPU** | 1 of 35 | 4/4 | 0.15 s | 0.48 s |
| Whisper medium, GPU | 1 of 35 | 4/4 | 1.07 s | 1.68 s |
| Whisper small, CPU | 2 of 35 | 4/4 | 1.56 s | 2.53 s |
| Whisper large-v3, CPU | 3 of 35 | 4/4 | 8.35 s | 11.76 s |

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
- **Microphones** — `scripts\mic_probe.py` opens every input device and prints which
  ones deliver sound (from source, with the project venv).
- **Log** — `%TEMP%\voicebutton.log` holds every recognised phrase with its timing.

## Build from source

```bash
pip install pyinstaller
pyinstaller voicebutton.spec
```

Output: `dist/voicebutton.exe` — the portable single-file exe

### Building the releases

```bash
.venv\Scripts\python.exe build_releases.py          # dist\voicebutton.exe
```

One build, CPU-only: `dist\voicebutton.exe` — the portable single-file exe (PyInstaller
onefile; the bootloader unpacks the ~128 MB bundle into `%TEMP%\_MEIxxxxxx` at start and
removes it on exit). That file is the GitHub Release asset.

A green build log proves nothing about runtime DLLs, so check the artifact and run it:

```bash
.venv\Scripts\python.exe scripts\verify_bundle.py dist\voicebutton.exe
dist\voicebutton.exe --selftest   # exit code 0 + %TEMP%\voicebutton-selftest.json
.venv\Scripts\python.exe tests\test_units.py      # 17 unit tests, no device needed
```

## How it works

```
F9 held → the best available mic endpoint is opened (any host API; native rate if 16 kHz is refused)
          → start beep (880 Hz) as soon as audio really flows; with a Bluetooth hands-free mic the
            beep goes into the headset's hands-free output after its SCO link is up (cold start 2-3 s,
            instant while keep_open holds the stream)
F9 released → mic released; a worker thread transcribes
            (Silero VAD gate → GigaAM → punctuation at pauses → domain-term repair)
            → text copied to clipboard (CF_LOCALE + CF_HTML: Word/Outlook keep the language)
            → Ctrl+V pasted at cursor from a worker thread
            → original clipboard restored
```

## Where are models stored?

On first launch, VoiceButton downloads its recognition model: GigaAM-v4 (~255 MB)
and caches it for subsequent runs. The model files are looked up in this order:

1. `[model] cache_dir` from `voicebutton.ini` — the folder itself (`config.json` +
   `v4_rnnt_*.onnx` directly in it) or its `<model-name>` subfolder. A relative path
   is resolved against the ini/exe folder, so `cache_dir = model` makes the whole
   folder self-contained (exe + ini + `model\` — 7 files, no internet needed);
2. `C:\Users\<your-user>\.cache\voicebutton\gigaam-v4-e2e-rnnt\`;
3. the HuggingFace hub cache: `C:\Users\<your-user>\.cache\huggingface\hub\models--istupakov--gigaam-v4-onnx\snapshots\<hash>\`.

To free disk space, delete the model folder — it will be downloaded again on the next run.

## Setup guide

For the full walkthrough — first launch, troubleshooting — see:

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
