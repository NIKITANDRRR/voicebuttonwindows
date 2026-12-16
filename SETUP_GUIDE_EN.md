# VoiceButton — step-by-step setup

> This guide covers a clean setup: picking a build, the first run and checking that everything works. For the Whisper build (it needs an NVIDIA graphics card) it also covers the card and the driver. Work through the steps in order.
>
> Русская версия: [SETUP_GUIDE.md](SETUP_GUIDE.md)

---

## What the program does

VoiceButton types what you say. Hold **F9**, speak, release **F9** — the text appears wherever the cursor is: Telegram, Word, a browser, an email.

One program, two builds:

- **`voicebutton-cpu.exe` — the main one, for any computer.** It runs the GigaAM-v4 model: built for an ordinary processor, Russian and English with punctuation, almost no waiting. No graphics card needed.
- **`voicebutton-medium.exe` — for those who have an NVIDIA card and prefer the Whisper model.** It knows many languages; on Russian it is as accurate as the main build.

If in doubt, take the main one.

## Transcribing files and recording meetings (beta)

The tray menu has two new items: **"Transcribe file…"** (a window opens: pick a file → transcribe → save the text) and **"Record meeting"** (records a meeting from the microphone into a file, then transcribes it; while recording the item reads **"Stop recording"**). Record meetings only with the consent of the participants.

## Privacy

All audio is processed on this computer and is never sent anywhere. By default the log does **not** store your dictation texts — only service lines and numbers. To enable the texts in the log (for debugging), set `texts=true` in the `[log]` section of `voicebutton.ini`.

## Why recognition is so fast

Decisions inside the program are responsible for the speed. Nothing to configure — they are always on.

**A model built for the processor.** The main build carries GigaAM-v4 in a compact form (255 MB): on a desktop processor a 15-second phrase is recognized in half a second. It is faster than Whisper medium even when Whisper runs on a graphics card.

**A compressed model for the GPU (in the Whisper build).** The Whisper model is stored compressed (int8_float16): it takes less GPU memory and runs roughly 3x faster with no loss of text quality. Measured on a GTX 1660 SUPER with the medium model: an 18-second phrase in ~1.7 seconds (5.5 seconds before compression).

**Warmup at startup.** The very first request to a model is always slow, so at startup the app runs one second of silence through it once. Your first real dictation runs at full speed from the start.

---

## What you need

| Item | Why |
|---|---|
| Windows 10 or 11, 64-bit | the OS the app runs on |
| Microphone | you speak into it; any model works, the system default is used |
| NVIDIA graphics card with 6 GB of VRAM and a recent driver | only for `voicebutton-medium.exe` (Whisper) |

You do **not** need the full CUDA Toolkit (the multi-gigabyte developer package). For the Whisper build the regular NVIDIA driver is enough — that's what people usually mean when they say "CUDA driver". The main build needs neither.

---

## Step 1. Pick a build

- Taking **`voicebutton-cpu.exe`** (the main one) — skip to step 4.
- Want **`voicebutton-medium.exe`** (Whisper on the GPU) — check the card and the driver in steps 2–3.

---

## Step 2. Check for an NVIDIA graphics card

1. Press **Win + X** (or right-click the Start button).
2. Open **Device Manager**.
3. Expand the **Display adapters** section.
4. Two possibilities:
   - **"NVIDIA GeForce …"** is listed — you have the card, go to step 3.
   - Only **"Intel …"** or **"AMD …"** — no NVIDIA card. Take the main `voicebutton-cpu.exe` and skip to step 4.

---

## Step 3. Install and verify the NVIDIA driver

The driver is the software that lets Windows talk to your graphics card. You install it once.

### Option A — via the NVIDIA App (automatic)

1. Download the NVIDIA App (or GeForce Experience) from `https://www.nvidia.com/`.
2. Install and open it.
3. Go to the **Drivers** tab → **Check for updates** → **Install**.
4. Restart the computer after it finishes.

### Option B — manually from the NVIDIA site

1. Open the driver search page: `https://www.nvidia.com/download/index.aspx`.
2. Pick your card series and model (e.g. GeForce RTX 3060), your OS (Windows 10/11, 64-bit), and language.
3. Click **Search**, download the file it offers, and run it.
4. Restart the computer.

### Verify

1. Press **Win + R**, type `cmd`, press Enter.
2. In the black window type `nvidia-smi` and press Enter.
3. A table with your GPU name and driver version means everything is installed.
4. `'nvidia-smi' is not recognized…` means the driver isn't there — back to the start of this step.

---

## Step 4. Download the app

The [Releases](https://github.com/NIKITANDRRR/voicebuttonwindows/releases) page has two ready-made files:

| File | For which computer | Model | File size and first download |
|---|---|---|---|
| **`voicebutton-cpu.exe`** — the main one | any computer, no graphics card needed | GigaAM-v4 (Russian, English) | 100 MB + ~0.25 GB model |
| `voicebutton-medium.exe` | with an NVIDIA card (6 GB+ VRAM), if you prefer Whisper | Whisper medium (any language) | 790 MB + ~1.5 GB model |

Both builds carry both engines: the main one can be switched to Whisper at any time and back — right-click the tray icon → **Engine**.

---

## Step 5. Run the app

> No administrator rights are needed — the app runs as a standard user. Pasting fails only into windows that are themselves running as administrator (a rare case, out of scope).

1. Find the downloaded `.exe` file.
2. Double-click the file — the app starts and appears in the tray.
3. If Windows SmartScreen asks whether to run: **More info** → **Run anyway**. That's a standard warning for apps outside the store.
4. If your antivirus blocks the file, allow it — the app's source code is open and lives in this repository.

---

## Step 6. First launch

The first launch downloads the recognition model: about **0.25 GB** for the main build (GigaAM) or **1.5 GB** for the Whisper build. This happens once; after that the model is stored locally in `C:\\Users\\<name>\\.cache\\huggingface\\hub\\`.

A progress window shows the download — wait for it to finish. Then a microphone icon appears in the tray (next to the clock): green means ready, red means recording.

The app has no window; it works from the tray. To quit, right-click the mic icon → **Exit**.

---

## Step 7. Check that it works

1. Open any editor (Notepad, Word) or a chat.
2. Put the cursor where you want the text.
3. Hold **F9** and speak.
4. Release **F9** — the text lands at the cursor.

Three more things:

- **F10** starts continuous recording; press F10 again to stop it.
- **F8** pastes the previous dictation; each further press goes one step further back.
- Your clipboard is safe: the app saves it before pasting and restores it afterwards.

---

## Troubleshooting

### The tray says "GigaAM-v4 (CPU)"

The normal state of the main build — it always runs on the processor, even when the computer has a graphics card.

### The tray says "CPU mode (no GPU)"

You started the Whisper build on a machine where it found no NVIDIA card, so Whisper runs on the processor — slowly. Download the main `voicebutton-cpu.exe`, or switch the engine: right-click the tray icon → **Engine** → **GigaAM** (the app restarts). If you do have a card, check step 3: the driver is probably missing or outdated.

### No text appears, log says "Audio is SILENT"

Recording goes to the wrong microphone. Check that the mic is connected and selected: **Settings → System → Sound → Input**. And that mic access is allowed: **Settings → Privacy & security → Microphone**. A separate case: the default input device is a virtual audio cable (VB-Cable) that is muted — unmute it or pick a real microphone. The app also shows a hint: "Looks like the wrong microphone — pick one in Microphone".

Any microphone works: the app takes the system default input, finds a working way to open the device by itself (some built-in microphones deliver sound through one host API only), and releases the microphone between dictations so that other programs are not blocked. With several microphones, pick one in the tray: **Microphone**.

### F9 stops responding after the first dictation

Old builds (before December 2026) shipped without the cuBLAS libraries for the GPU: the app started fine, but the very first dictation crashed and the hotkeys went silent until restart. Download the latest build from the Releases page — all libraries are bundled, nothing extra to install. Temporary workaround on an old build: put `cublas64_12.dll`, `cublasLt64_12.dll`, `cudart64_12.dll` next to the exe (these files ship with Ollama, folder `lib\\ollama\\cuda_v12`).

### Windows or antivirus blocks the file

See step 5.

### Where are the logs

The log lives at `%TEMP%\\voicebutton.log` — paste that path into File Explorer to open the file. It also shows how long every dictation took. You can also open the log folder from the tray: **"Open log folder"**.

### Where to send the log

Found a bug or need help? Open an issue in the repository and attach `voicebutton.log`.

### Three steps if it won't start

1. Tray → **Microphone**: check which device is selected (the real name is shown next to "System default").
2. Tray → **"Open log folder"** — find the line with an error.
3. Open an issue in the repository and attach the log.

---

## Running from source

You'll need Python 3.12. For the Whisper build also the NVIDIA driver and the CUDA 12 + cuDNN 9 libraries. Installation is covered in the [faster-whisper GPU section](https://github.com/SYSTRAN/faster-whisper#gpu). For the main build (the GigaAM engine) `pip install -r requirements.txt` is enough.

```bash
git clone https://github.com/NIKITANDRRR/voicebuttonwindows.git
cd voicebuttonwindows
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python voicebutton.py
```

No administrator rights needed here either.

---

## License

MIT — see the [LICENSE](LICENSE) file.
