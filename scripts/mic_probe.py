"""Microphone probe: open every input device the way VoiceButton does and report
what works. No device is "added" anywhere — the app uses the system default and
lists whatever Windows exposes; this script shows, on a given machine, which of
them actually deliver sound.

    .venv\\Scripts\\python.exe scripts\\mic_probe.py            # all input devices
    .venv\\Scripts\\python.exe scripts\\mic_probe.py Jabra      # only names containing "Jabra"

For each device: the default open (16 kHz mono float32) or, if that fails, the
fallbacks from voicebutton.open_input_stream (stereo-only / int16 / native
rate); 1.5 s of recording; peak and RMS.
    OK       sound present
    SILENT   opens but hears nothing — privacy switch, wrong physical device,
             Windows Settings -> Privacy -> Microphone, or simply silence
    FAILED   no format combination opened
Say something while it runs (about 2 s per device).
"""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import voicebutton as vb  # noqa: E402  (config + open_input_stream, same as the app)
import sounddevice as sd  # noqa: E402

SECONDS = 1.5
SPEAKING_RMS = 0.004  # below this the device is considered silent for the probe


def probe(dev):
    frames = []

    def _cb(indata, n, time_info, status):
        frames.append(indata.copy())

    stream, sr = vb.open_input_stream(dev, _cb)
    try:
        time.sleep(SECONDS)
    finally:
        stream.stop()
        stream.close()
    audio = np.concatenate(frames) if frames else np.zeros((1, 1), dtype=np.float32)
    peak = float(np.abs(audio).max())
    rms = float(np.sqrt(np.mean(audio.astype(np.float32) ** 2)))
    return stream, sr, peak, rms, audio


def main():
    default_in = sd.default.device[0]
    flt = [a.lower() for a in sys.argv[1:]]
    print(f"Default input: #{default_in} {sd.query_devices(kind='input')['name']}")
    print("Speak while the probe runs. One line per input device:\n")
    print(f"{'#':>3}  {'verdict':8} {'peak':>6} {'rms':>7}  {'format':22} name")
    rows, worst = [], 0
    for i, d in enumerate(sd.query_devices()):
        name = d["name"]
        if d["max_input_channels"] <= 0 or (flt and not any(f in name.lower() for f in flt)):
            continue
        mark = "*" if i == default_in else " "
        try:
            stream, sr, peak, rms, _ = probe(i)
        except Exception as e:  # noqa: BLE001
            verdict, fmt = "FAILED", "-"
            peak = rms = 0.0
            err = str(e).splitlines()[0][:70] if str(e) else repr(e)
        else:
            fmt = f"{sr} Hz {stream.channels} ch {stream.dtype}"
            verdict = "OK" if rms >= SPEAKING_RMS else "SILENT"
            err = ""
            if sr != vb.SAMPLE_RATE or stream.channels != 1:
                fmt += " (fallback)"  # the plain 16 kHz mono open was refused
        rows.append((verdict, fmt))
        worst = max(worst, 1 if verdict != "OK" else 0)
        print(f"{mark}{i:>2}  {verdict:8} {peak:6.3f} {rms:7.4f}  {fmt:22} {name[:60]}"
              + (f"   <- {err}" if err else ""))

    print("\nWhat the app will do:")
    print("  - system default input (marked *) unless a microphone is chosen in the tray")
    print("  - a device that FAILED is skipped; a missing chosen mic falls back to the default")
    print("  - non-16 kHz / multi-channel devices are resampled / mixed down automatically")
    if worst:
        print("\nCheck the SILENT/FAILED lines above: Windows sound settings, privacy switch,")
        print("or pick another device in the tray (Microphone).")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
