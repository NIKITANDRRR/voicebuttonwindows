# -*- coding: utf-8 -*-
"""Probe: can system audio (what plays out of the speakers) be captured without admin?

Run elevated:  "<python> <this script> <out.json>"
Run non-elevated:  runas.exe /trustlevel:0x20000 "<python> <this script> <out.json>"

Writes a JSON protocol to argv[1] (default %TEMP%\probe_f2_loopback.json) and a
progress log to %TEMP%\probe_f2_loopback.log.

Method:
* lists speakers via `soundcard` (WASAPI via comtypes — no PortAudio);
* finds the default WASAPI output + its loopback device via `pyaudiowpatch`
  (its own bundled PortAudio);
* starts a quiet 440 Hz sine (amplitude ~0.1, 4 s, WAV) playing to the default
  output via winsound, then opens the loopback stream (int16, native rate) and
  reads up to ~6 s of frames NON-BLOCKING (get_read_available + deadline) and
  computes RMS (>0 means the capture works);
* opens the default WASAPI microphone in SHARED mode, reads ~2 s, keeps only
  the RMS number (audio is never stored).

No real speech is recorded; only RMS numbers and device metadata are written.
"""
import sys, os, time, json, platform, ctypes, wave, threading

def reconfigure_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            if s is not None and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

reconfigure_stdout()

OUT = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\user\AppData\Local\Temp\probe_f2_loopback.json"
TMPDIR = r"C:\Users\user\AppData\Local\Temp"
PLOG = os.path.join(TMPDIR, "probe_f2_loopback.log")

def plog(m):
    try:
        with open(PLOG, "a", encoding="utf-8") as f:
            f.write(f"{time.time():.2f} {m}\n")
    except Exception:
        pass
    print(m, flush=True)

try:
    open(PLOG, "w").close()
except Exception:
    pass

result = {
    "admin": None,
    "platform": platform.platform(),
    "python": platform.python_version(),
    "has_soundcard": False,
    "has_pyaudiowpatch": False,
    "speakers_soundcard": [],
    "default_speaker_soundcard": None,
    "wasapi_default_output": None,
    "loopback_device": None,
    "loopback_rate": None,
    "loopback_channels": None,
    "loopback_frames_read": 0,
    "rms_loopback": None,
    "mic_device": None,
    "mic_rate": None,
    "mic_channels": None,
    "rms_mic": None,
    "errors": [],
}

def note_error(tag, e):
    result["errors"].append(f"{tag}: {type(e).__name__}: {e}")
    plog(f"ERROR {tag}: {type(e).__name__}: {e}")

plog("start")

# 1) admin check
try:
    result["admin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    plog(f"admin={result['admin']}")
except Exception as e:
    note_error("admin", e)

# 2) soundcard — speakers
try:
    import soundcard as sc
    result["has_soundcard"] = True
    try:
        result["speakers_soundcard"] = [s.name for s in sc.all_speakers()]
    except Exception as e:
        note_error("soundcard.all_speakers", e)
    try:
        result["default_speaker_soundcard"] = sc.default_speaker().name
    except Exception as e:
        note_error("soundcard.default_speaker", e)
    plog(f"soundcard speakers: {result['speakers_soundcard']}")
except Exception as e:
    note_error("soundcard_import", e)

# 3) pyaudiowpatch — loopback
try:
    import pyaudiowpatch as pyaudio
    import numpy as np
    result["has_pyaudiowpatch"] = True
    p = pyaudio.PyAudio()

    wasapi = None
    for i in range(p.get_host_api_count()):
        info = p.get_host_api_info_by_index(i)
        if info.get("type") == pyaudio.paWASAPI:
            wasapi = info
            break
    if wasapi is None:
        note_error("wasapi", "no WASAPI host API")
    else:
        default_out = None
        try:
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            result["wasapi_default_output"] = default_out["name"]
            plog(f"wasapi default output: {default_out['name']}")
        except Exception as e:
            note_error("wasapi_default_output", e)

        loopback = None
        try:
            for lb in p.get_loopback_device_info_generator():
                if default_out is not None and (default_out["name"] in lb["name"] or lb["name"] in default_out["name"]):
                    loopback = lb
                    break
            if loopback is None:
                loopback = next(p.get_loopback_device_info_generator())
        except Exception as e:
            note_error("loopback_gen", e)

        if loopback is not None:
            result["loopback_device"] = loopback["name"]
            rate = int(loopback["defaultSampleRate"])
            channels = int(loopback["maxInputChannels"])
            result["loopback_rate"] = rate
            result["loopback_channels"] = channels
            chunk = int(rate * 0.1)
            plog(f"loopback: {loopback['name']} rate={rate} ch={channels}")

            # 440 Hz sine, amplitude 0.1, 4 s, mono 44.1 kHz WAV
            sine_path = os.path.join(TMPDIR, "vb_f2_sine.wav")
            sr = 44100
            dur = 4.0
            n = int(sr * dur)
            t = np.arange(n) / sr
            sig = (0.1 * 32767 * np.sin(2 * np.pi * 440.0 * t)).astype(np.int16)
            with wave.open(sine_path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(sig.tobytes())
            plog("sine wav written, starting winsound playback")

            import winsound
            threading.Thread(
                target=lambda: winsound.PlaySound(sine_path, winsound.SND_FILENAME | winsound.SND_ASYNC),
                daemon=True,
            ).start()
            time.sleep(0.5)  # let the playback + engine start

            try:
                stream = p.open(format=pyaudio.paInt16,
                                channels=channels,
                                rate=rate,
                                input=True,
                                input_device_index=loopback["index"],
                                frames_per_buffer=chunk)
                plog("loopback stream open")

                buf = []
                t0 = time.time()
                deadline = t0 + 6.0
                while time.time() < deadline:
                    avail = stream.get_read_available()
                    if avail > 0:
                        want = min(avail, chunk)
                        data = stream.read(want, exception_on_overflow=False)
                        buf.append(np.frombuffer(data, dtype=np.int16).astype(np.float32))
                    else:
                        time.sleep(0.05)
                result["loopback_frames_read"] = int(sum(len(x) for x in buf))
                if buf:
                    all_samples = np.concatenate(buf)
                    result["rms_loopback"] = float(np.sqrt(np.mean(all_samples ** 2)))
                else:
                    result["rms_loopback"] = 0.0
                plog(f"loopback frames={result['loopback_frames_read']} rms={result['rms_loopback']}")
                stream.stop_stream()
                stream.close()
            except Exception as e:
                note_error("loopback_stream", e)
            try:
                os.remove(sine_path)
            except Exception:
                pass
        else:
            note_error("loopback", "no loopback device found")

    # 4) microphone — default WASAPI input, SHARED mode, RMS only
    try:
        mic_idx = wasapi["defaultInputDevice"] if wasapi else None
        if mic_idx is not None:
            mic_info = p.get_device_info_by_index(mic_idx)
            result["mic_device"] = mic_info["name"]
            mrate = int(mic_info["defaultSampleRate"])
            mch = int(mic_info["maxInputChannels"])
            result["mic_rate"] = mrate
            result["mic_channels"] = mch
            plog(f"mic: {mic_info['name']} rate={mrate} ch={mch}")
            mchunk = int(mrate * 0.1)
            mstream = p.open(format=pyaudio.paInt16,
                             channels=min(mch, 2),
                             rate=mrate,
                             input=True,
                             input_device_index=mic_idx,
                             frames_per_buffer=mchunk)
            mbuf = []
            t0 = time.time()
            deadline = t0 + 2.0
            while time.time() < deadline:
                avail = mstream.get_read_available()
                if avail > 0:
                    data = mstream.read(min(avail, mchunk), exception_on_overflow=False)
                    mbuf.append(np.frombuffer(data, dtype=np.int16).astype(np.float32))
                else:
                    time.sleep(0.05)
            if mbuf:
                mall = np.concatenate(mbuf)
                result["rms_mic"] = float(np.sqrt(np.mean(mall ** 2)))
            else:
                result["rms_mic"] = 0.0
            plog(f"mic rms={result['rms_mic']}")
            mstream.stop_stream()
            mstream.close()
    except Exception as e:
        note_error("mic", e)

    p.terminate()
except Exception as e:
    note_error("pyaudiowpatch_import", e)

# 5) write JSON
try:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
except Exception as e:
    note_error("write", e)

plog("done")
try:
    print(json.dumps(result, ensure_ascii=False, indent=2))
except Exception:
    pass

sys.exit(0)
