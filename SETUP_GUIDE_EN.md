# VoiceButton — step-by-step setup

> This guide covers a clean setup: the first run and checking that everything works. Work through the steps in order.
>
> Русская версия: [SETUP_GUIDE.md](SETUP_GUIDE.md)

---

## What the program does

VoiceButton types what you say. Hold **F9**, speak, release **F9** — the text appears wherever the cursor is: Telegram, Word, a browser, an email.

One build, CPU-only: the GigaAM-v4 model runs on any processor — Russian and English with punctuation, almost no waiting. No graphics card, no NVIDIA driver, no CUDA.

## Why recognition is so fast

Decisions inside the program are responsible for the speed. Nothing to configure — they are always on.

**A model built for the processor.** GigaAM-v4 in a compact form (255 MB): on a desktop processor a 15-second phrase is recognized in half a second. It is faster than Whisper medium even when Whisper runs on a graphics card.

**Warmup at startup.** The very first request to a model is always slow, so at startup the app runs one second of silence through it once. Your first real dictation runs at full speed from the start.

---

## What you need

| Item | Why |
|---|---|
| Windows 10 or 11, 64-bit | the OS the app runs on |
| Microphone | you speak into it; any model works, the system default is used |

No graphics card is needed: the app never uses a GPU.

---

## Step 1. Download the app

The [Releases](https://github.com/NIKITANDRRR/voicebuttonwindows/releases) page has one file:

| File | What it is | Size and first download |
|---|---|---|
| **`voicebutton.exe`** | the whole app in one portable file — no installer, no shortcuts, no registry entries | ~53 MB + ~0.25 GB model |

Model: GigaAM-v4 (Russian, English). Any computer, no graphics card needed.

---

## Step 2. Run the app

1. Put `voicebutton.exe` in any folder you like (for example `C:\VoiceButton` or a USB stick).
2. Double-click it. If Windows SmartScreen asks whether to run: **More info** → **Run anyway**. That's a standard warning for apps outside the store. If your antivirus blocks the file, allow it — the app's source code is open and lives in this repository.
3. The app has no window: it lives in the tray. To remove it, exit from the tray and delete the file (and `~/.cache/voicebutton`, the model cache).

> On most systems the app works without administrator rights. If F9 does not react, right-click `voicebutton.exe` → **Run as administrator**.

---

## Step 3. First launch

The first launch downloads the recognition model — about **0.25 GB** (GigaAM-v4). This happens once; after that the model is stored locally in `C:\\Users\\<name>\\.cache\\voicebutton\\`.

A progress window shows the download — wait for it to finish. Then a microphone icon appears in the tray (next to the clock): green means ready, red means recording.

The app has no window; it works from the tray. To quit, right-click the mic icon → **Exit**.

---

## Step 4. Check that it works

1. Open any editor (Notepad, Word) or a chat.
2. Put the cursor where you want the text.
3. Hold **F9** and speak.
4. Release **F9** — the text lands at the cursor.

Three more things:

- **F10** starts continuous recording; press F10 again to stop it.
- **F8** pastes the previous dictation; each further press goes one step further back.
- **F11** records a long dictation straight into a text file `transcribations\\transc_HHMMSS_DDMMYYYY.tsc` next to the exe; press F11 again to stop (pause/finish buttons are on the level bar).
- Your clipboard is safe: the app saves it before pasting and restores it afterwards.

---

## Troubleshooting

### No text appears, log says "Audio is SILENT"

Recording goes to the wrong microphone. Check that the mic is connected and selected: **Settings → System → Sound → Input**. And that mic access is allowed: **Settings → Privacy & security → Microphone**. A separate case: the default input device is a virtual audio cable (VB-Cable) that is muted — unmute it or pick a real microphone.

Any microphone works: the app takes the system default input, finds a working way to open the device by itself (some built-in microphones deliver sound through one host API only), and releases the microphone between dictations so that other programs are not blocked. With several microphones, pick one in the tray: **Microphone**.

### Bluetooth headset: a 2–3 s pause before the start, and the beeps

A Bluetooth headset lives in the A2DP (music) profile, and its microphone works only in the hands-free (HFP) profile. Moving to it (SCO link) takes 2–3 s the first time — that is the pause before the start beep. While the stream is kept open (`[audio] keep_open` in `voicebutton.ini`; set **120** for a headset) every next dictation starts at once. While the stream is open the headset stays in call mode — its A2DP music is muted and the microphone is held by the app. Beeps are played into the headset's hands-free output while it records: that is the only output a headset plays in call mode.

### Reconnected a Bluetooth headset but the app still records silence

The app re-enumerates audio devices by itself: the next F9 press after the headset is back opens it. If it does not, restart the app (tray → Exit → run the exe again) — a headset that was disconnected when the app started was not in its device list.

### Windows or antivirus blocks the file

See step 2.

### Where are the logs

The log lives at `%TEMP%\\voicebutton.log` — paste that path into File Explorer to open the file. It also shows how long every dictation took.

---

## Running from source

You'll need Python 3.12; `pip install -r requirements.txt` is enough (the engine is onnxruntime on the CPU).

```bash
git clone https://github.com/NIKITANDRRR/voicebuttonwindows.git
cd voicebuttonwindows
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python voicebutton.py
```

Run as Administrator here too.

---

## License

MIT — see the [LICENSE](LICENSE) file.
