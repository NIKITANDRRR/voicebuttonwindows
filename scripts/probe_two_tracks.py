# -*- coding: utf-8 -*-
"""Probe: capture system sound (WASAPI loopback) and the mic SIMULTANEOUSLY.

Proves the F2 "two tracks at once" path for the online-meeting capture:
  - the default output's loopback (the remote side / what plays from the
    speakers) and
  - the default input mic in WASAPI SHARED mode (the local speaker),
both open at the same time and read concurrently.

Plays a short REAL-speech segment to the default output (not a tone), so the
loopback captures actual speech; both tracks are saved as mono 16-bit WAV next
to the JSON protocol for a later `--transcribe` check.

Run with the probe venv (has pyaudiowpatch + soundcard + numpy):

  C:\\Users\\user\\AppData\\Local\\Temp\\vb_f2probe\\Scripts\\python.exe \
      scripts\\probe_two_tracks.py [out.json] [--seconds 20] \
      [--speech C:\\...\\clean16k.wav] [--no-play]

Writes <out>.json, <out>.loopback.wav, <out>.mic.wav.
"""
import argparse
import ctypes
import json
import os
import sys
import threading
import time
import wave

import numpy as np


def reconfigure_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            if s is not None and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


reconfigure_stdout()

TMPDIR = r"C:\Users\user\AppData\Local\Temp"
DEFAULT_OUT = os.path.join(TMPDIR, "vb_f2", "probe_two_tracks.json")


def _resample(x, sr_in, sr_out):
    if sr_in == sr_out:
        return x
    n = int(round(len(x) * sr_out / sr_in))
    idx = np.linspace(0.0, len(x) - 1, n)
    lo = np.floor(idx).astype(np.int64)
    hi = np.minimum(lo + 1, len(x) - 1)
    frac = idx - lo
    return x[lo] * (1.0 - frac) + x[hi] * frac


def _read_mono_wav(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return sr, x


def _write_wav(path, x, rate):
    x = np.clip(x, -32768, 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=DEFAULT_OUT)
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--speech", default=os.path.join(TMPDIR, "vb_f2", "clean16k.wav"))
    ap.add_argument("--no-play", action="store_true")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    base = os.path.dirname(out)
    stem = os.path.splitext(os.path.basename(out))[0]
    wav_lb = os.path.join(base, stem + ".loopback.wav")
    wav_mic = os.path.join(base, stem + ".mic.wav")

    result = {
        "admin": None,
        "platform": None,
        "python": None,
        "seconds": args.seconds,
        "played_speech": not args.no_play,
        "speech_file": args.speech,
        "wasapi_default_output": None,
        "loopback_device": None,
        "loopback_rate": None,
        "loopback_channels": None,
        "loopback_frames_read": 0,
        "loopback_seconds": 0.0,
        "rms_loopback": 0.0,
        "mic_device": None,
        "mic_rate": None,
        "mic_channels": None,
        "mic_frames_read": 0,
        "mic_seconds": 0.0,
        "rms_mic": 0.0,
        "loopback_wav": wav_lb,
        "mic_wav": wav_mic,
        "errors": [],
    }

    def note(tag, e):
        result["errors"].append(f"{tag}: {type(e).__name__}: {e}")
        print(f"ERROR {tag}: {type(e).__name__}: {e}", flush=True)

    import platform

    result["platform"] = platform.platform()
    result["python"] = platform.python_version()
    try:
        result["admin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception as e:
        note("admin", e)
    print(f"admin={result['admin']} python={result['python']}", flush=True)

    p = None
    try:
        import pyaudiowpatch as pyaudio

        p = pyaudio.PyAudio()
        wasapi = None
        for i in range(p.get_host_api_count()):
            info = p.get_host_api_info_by_index(i)
            if info.get("type") == pyaudio.paWASAPI:
                wasapi = info
                break
        if wasapi is None:
            note("wasapi", "no WASAPI host API")
            return

        default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
        result["wasapi_default_output"] = default_out["name"]
        print(f"default output: {default_out['name']}", flush=True)

        loopback = None
        try:
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"] or lb["name"] in default_out["name"]:
                    loopback = lb
                    break
            if loopback is None:
                loopback = next(p.get_loopback_device_info_generator())
        except Exception as e:
            note("loopback_gen", e)
        if loopback is None:
            note("loopback", "no loopback device found")
            return

        lb_rate = int(loopback["defaultSampleRate"])
        lb_ch = int(loopback["maxInputChannels"])
        result["loopback_device"] = loopback["name"]
        result["loopback_rate"] = lb_rate
        result["loopback_channels"] = lb_ch
        print(f"loopback: {loopback['name']} rate={lb_rate} ch={lb_ch}", flush=True)

        mic_info = p.get_device_info_by_index(wasapi["defaultInputDevice"])
        mic_rate = int(mic_info["defaultSampleRate"])
        mic_ch = int(mic_info["maxInputChannels"])
        result["mic_device"] = mic_info["name"]
        result["mic_rate"] = mic_rate
        result["mic_channels"] = mic_ch
        print(f"mic (shared): {mic_info['name']} rate={mic_rate} ch={mic_ch}", flush=True)

        # Play a real-speech segment to the default output via winsound
        # (the proven 16.12 path) so the loopback captures speech, not a tone.
        tmp_play = None
        if not args.no_play and os.path.exists(args.speech):
            sr_in, seg = _read_mono_wav(args.speech)
            seg = seg[: int(sr_in * args.seconds)]
            y = _resample(seg, sr_in, 48000)
            y = 0.4 * y
            tmp_play = os.path.join(base, stem + ".play.wav")
            _write_wav(tmp_play, y, 48000)
            import winsound

            threading.Thread(
                target=lambda: winsound.PlaySound(
                    tmp_play, winsound.SND_FILENAME | winsound.SND_ASYNC
                ),
                daemon=True,
            ).start()
            time.sleep(0.5)
            print(f"playing {args.seconds}s of speech to the default output", flush=True)

        chunk = int(48000 * 0.1)
        lb_stream = p.open(
            format=pyaudio.paInt16,
            channels=lb_ch,
            rate=lb_rate,
            input=True,
            input_device_index=loopback["index"],
            frames_per_buffer=chunk,
        )
        mic_stream = p.open(
            format=pyaudio.paInt16,
            channels=mic_ch,
            rate=mic_rate,
            input=True,
            input_device_index=mic_info["index"],
            frames_per_buffer=chunk,
        )
        print("both streams open, capturing...", flush=True)

        lb_buf, mic_buf = [], []
        t0 = time.time()
        deadline = t0 + args.seconds
        while time.time() < deadline:
            for st, buf in ((lb_stream, lb_buf), (mic_stream, mic_buf)):
                try:
                    avail = st.get_read_available()
                    if avail > 0:
                        want = min(avail, chunk)
                        d = st.read(want, exception_on_overflow=False)
                        buf.append(np.frombuffer(d, dtype=np.int16).astype(np.float32))
                except Exception as e:
                    note("read", e)
            time.sleep(0.01)

        lb_stream.stop_stream(); lb_stream.close()
        mic_stream.stop_stream(); mic_stream.close()

        def finish(buf, channels, path, prefix):
            if buf:
                x = np.concatenate(buf)
                if channels > 1:
                    x = x.reshape(-1, channels).mean(axis=1)
                _write_wav(path, x, 48000)
                result[prefix + "_frames_read"] = len(x)
                result[prefix + "_seconds"] = round(len(x) / 48000, 3)
                result["rms_" + prefix] = float(np.sqrt(np.mean(x ** 2)))
            else:
                result[prefix + "_frames_read"] = 0
                result["rms_" + prefix] = 0.0
            print(
                f"{prefix}: frames={result[prefix + '_frames_read']} "
                f"sec={result[prefix + '_seconds']} rms={result['rms_' + prefix]}",
                flush=True,
            )

        finish(lb_buf, lb_ch, wav_lb, "loopback")
        finish(mic_buf, mic_ch, wav_mic, "mic")

    except Exception as e:
        note("main", e)
    finally:
        if p is not None:
            try:
                p.terminate()
            except Exception:
                pass
        if tmp_play and os.path.exists(tmp_play):
            try:
                os.remove(tmp_play)
            except Exception:
                pass

    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    except Exception as e:
        note("write", e)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"done -> {out}")


if __name__ == "__main__":
    main()
