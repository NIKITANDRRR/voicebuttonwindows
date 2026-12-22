"""Audit harness (15.12.2026). The real mic-selection code of voicebutton.py - the nested
functions of main() - is cut out of the file with ast and run against SIMULATED sound
device worlds. Nothing in the repository is modified. What is proven here: the app's
decision logic never breaks and picks what it should for each modelled device world.
What is NOT proven: that Windows behaves exactly like each model - that part rests on the
real-hardware probes (endpoint_matrix_home.json) and the field logs."""
import ast
import sys
import time
import traceback
from pathlib import Path

import numpy as np

REPO = Path(r"D:\PycharmProjects\voicebutton")
sys.path.insert(0, str(REPO))
import voicebutton as vb  # noqa: E402  (resample_to is a top-level function)

KS, WA, DS, MM = "Windows WDM-KS", "Windows WASAPI", "Windows DirectSound", "MME"
API_ORDER = [MM, DS, WA, KS]  # the order PortAudio lists them on Windows


class PortAudioError(Exception):
    pass


class Endpoint:
    def __init__(self, name, api, max_in, native, ok_rates=None, busy=False):
        self.name, self.api, self.max_in, self.native = name, api, max_in, native
        self.ok_rates, self.busy, self.gone = ok_rates, busy, False


class FakeStream:
    def __init__(self, sd, ep, rate):
        self.sd, self.ep, self.active, self.closed = sd, ep, False, False
        self.samplerate, self.channels, self.dtype = rate, 1, "float32"

    def start(self):
        self.active = True
        self.ep.streams += 1

    def stop(self):
        self.active = False

    def close(self):
        self.active = False
        if not self.closed:
            self.closed = True
            self.ep.streams -= 1


class FakeSD:
    PortAudioError = PortAudioError

    def __init__(self, endpoints, default_pair):
        """endpoints: list of Endpoint in device-index order (outputs included, max_in=0).
        default_pair: what sd.default.device returns, e.g. [idx, out_idx] or [-1, -1]."""
        self.eps, self.default_pair = endpoints, default_pair
        self.default = type("D", (), {})()
        self.default.device = list(default_pair)
        self.attempts, self.InputStream = [], self._open
        self.fail_enumeration = False
        for e in self.eps:
            e.streams = 0

    def _dev(self, i):
        if not 0 <= i < len(self.eps):
            raise PortAudioError(f"Error querying device {i}: Invalid device [PaErrorCode -9996]")
        return {"name": self.eps[i].name, "max_input_channels": self.eps[i].max_in,
                "hostapi": API_ORDER.index(self.eps[i].api), "default_samplerate": float(self.eps[i].native)}

    def query_devices(self, idx=None, kind=None):
        if self.fail_enumeration:
            raise PortAudioError("Error querying device -1: Unanticipated host error [PaErrorCode -9999]")
        if idx is None:
            return [self._dev(i) for i in range(len(self.eps))]
        return self._dev(idx)

    def query_hostapis(self, idx=None):
        if self.fail_enumeration:
            raise PortAudioError("Unanticipated host error [PaErrorCode -9999]")
        out = []
        for a, api in enumerate(API_ORDER):
            mine = [i for i, e in enumerate(self.eps) if e.api == api]
            dflt = next((i for i in mine if getattr(self.eps[i], "is_default", False)), -1)
            out.append({"name": api, "default_input_device": getattr(self, "stale_default", dflt) if a == 0 else dflt,
                        "devices": mine})
        return out if idx is None else out[idx]

    def _open(self, samplerate=None, channels=None, dtype=None, callback=None, blocksize=None, device=None, **_):
        if device is None:
            device = self.default.device[0]
            if device is None or device < 0:
                self.attempts.append((None, samplerate, "no default"))
                raise PortAudioError("Error opening InputStream: No default input device [PaErrorCode -9996]")
        if self.fail_enumeration:  # a broken audio stack opens nothing either
            self.attempts.append((device, samplerate, "host error"))
            raise PortAudioError("Error opening InputStream: Unanticipated host error [PaErrorCode -9999]")
        self.attempts.append((device, samplerate, "?"))
        try:
            d = self._dev(device)
        except PortAudioError as e:
            self.attempts[-1] = (device, samplerate, "invalid device")
            raise e
        ep = self.eps[device]
        if ep.max_in <= 0 or ep.gone:
            self.attempts[-1] = (device, samplerate, "invalid device")
            raise PortAudioError("Error opening InputStream: Invalid device [PaErrorCode -9996]")
        if ep.busy:
            self.attempts[-1] = (device, samplerate, "unavailable")
            raise PortAudioError("Error opening InputStream: Device unavailable [PaErrorCode -9985]")
        if channels > ep.max_in or (channels == 1 and getattr(ep, "stereo_only", False)):
            self.attempts[-1] = (device, samplerate, "channel count")
            raise PortAudioError("Error opening InputStream: Invalid number of channels [PaErrorCode -9998]")
        if ep.ok_rates is not None and samplerate not in ep.ok_rates:
            self.attempts[-1] = (device, samplerate, "sample rate")
            raise PortAudioError("Error opening InputStream: Invalid sample rate [PaErrorCode -9997]")
        self.attempts[-1] = (device, samplerate, "ok")
        return FakeStream(self, ep, samplerate)


class Log:
    def __init__(self):
        self.lines = []

    def _w(self, lvl, msg):
        self.lines.append(f"{lvl} {msg}")

    def info(self, m, *a, **k):
        self._w("INFO", m)

    def warning(self, m, *a, **k):
        self._w("WARN", m)

    def error(self, m, *a, **k):
        self._w("ERROR", m)

    def exception(self, m, *a, **k):
        self._w("EXC", m)

    def has(self, text):
        return any(text in ln for ln in self.lines)


class Tray:
    def __init__(self):
        self.text = None

    def __call__(self, recording, text):
        self.text = text


# ---- the real code, cut out of main() --------------------------------------
_src = (REPO / "voicebutton.py").read_text(encoding="utf-8")
_main = next(n for n in ast.parse(_src).body if isinstance(n, ast.FunctionDef) and n.name == "main")
WANTED = ["audio_callback", "_rates_for", "close_stream", "ensure_stream"]
_fns = [n for n in _main.body if isinstance(n, ast.FunctionDef) and n.name in WANTED]
assert [f.name for f in _fns] == WANTED, [f.name for f in _fns]
CODE = compile(ast.Module(body=_fns, type_ignores=[]), "voicebutton.py[main() closures]", "exec")


def app(sd, mic_pref=None):
    ns = {"sd": sd, "log": Log(), "np": np, "MIC_DEVICE": mic_pref, "SAMPLE_RATE": 16000,
          "stream_ref": {"stream": None}, "set_tray": Tray(),
          "mic_state": {"dev": None, "name": "System default", "ok": False, "is_default": True,
                        "from_pref": False, "rate": 16000},
          "recording": {"active": False, "frames": []}, "overlay": {"level": 0.0, "visible": False},
          # the closures now use these (i18n 21.12, mic-model matching 22.12)
          "T": lambda s: s, "_mic_model": vb._mic_model, "time": time,
          "update_history_menu": lambda: None}
    exec(CODE, ns)
    return ns


def machine(mics, outputs=2, default_pair=None):
    """mics: list of dicts(name, default, apis={API: dict(max_in, native, rates, busy, stereo_only)})"""
    eps, default_idx = [], None
    for _ in range(outputs):
        eps.append(Endpoint("Speakers (output)", MM, 0, 48000))
    for api in API_ORDER:
        for m in mics:
            if api in m["apis"]:
                spec = dict(m["apis"][api])
                ep = Endpoint(m["name"], api, spec.pop("max_in", 1), spec.pop("native", 48000),
                              spec.pop("rates", None), spec.pop("busy", False))
                for k, v in spec.items():
                    setattr(ep, k, v)
                ep.mic = m["name"]
                ep.is_default = m.get("default", False)
                if m.get("default", False) and default_idx is None and api == MM:
                    default_idx = len(eps)
                eps.append(ep)
    sd = FakeSD(eps, default_pair if default_pair is not None else [default_idx if default_idx is not None else -1, 0])
    return sd


def first_opened(sd):
    for dev, rate, res in sd.attempts:
        if res == "ok":
            return sd.eps[dev], rate
    return None, None


RESULTS = []


def run(sid, description, ns, expect_ok, expect_api=None, expect_rate=None, expect_mic=None, log_has=None,
        expect_tray=None):
    sd, tray = ns["sd"], ns["set_tray"]
    start = len(sd.attempts)  # only this press counts
    try:
        ok = ns["ensure_stream"]()
        err = ""
    except Exception:
        ok, err = None, traceback.format_exc().splitlines()[-1]
    ep, rate = next(((sd.eps[d], r) for d, r, res in sd.attempts[start:] if res == "ok"), (None, None))
    if ep is None and ns["stream_ref"]["stream"] is not None:  # reuse: the held stream is the answer
        ep, rate = ns["stream_ref"]["stream"].ep, ns["stream_ref"]["stream"].samplerate
    got_api = ep.api if ep else None
    got_mic = getattr(ep, "mic", None) if ep else None
    checks = [ok is expect_ok]
    if expect_ok:
        if expect_api:
            checks.append(got_api == expect_api)
        if expect_rate:
            checks.append(rate == expect_rate)
        if expect_mic:
            checks.append(got_mic == expect_mic)
        checks.append(ns["stream_ref"]["stream"] is not None)
    else:
        # R3 (22.12): devices listed but every open refused -> the access hint, not "not found"
        want_tray = expect_tray or "Микрофон не найден"
        checks.append(tray.text == want_tray)
    if log_has:
        checks.append(all(ns["log"].has(t) for t in log_has))
    verdict = "PASS" if all(checks) else "FAIL"
    RESULTS.append(verdict)
    print(f"{verdict}  {sid:4} {description}")
    print(f"        -> ok={ok}  opened={got_api or '-'} @ {rate or '-'}  mic={got_mic or '-'}  "
          f"attempts={len(sd.attempts)}  tray='{tray.text}'" + (f"  EXCEPTION: {err}" if err else ""))
    if verdict == "FAIL":
        for ln in ns["log"].lines:
            print("           log:", ln)


# Contract since 22.12.2026 (R8, owner): WASAPI SHARED first, WDM-KS second — an exclusive
# WDM-KS capture blocks other apps (Zoom/Teams) from the mic while F9 is held. A3 proves the
# fallback still opens machines where only WDM-KS works. Expectations below updated to WA.
FULL = {KS: dict(native=16000, rates={16000}), WA: dict(native=48000, rates={48000}),
        DS: dict(native=44100, rates={16000, 44100}), MM: dict(native=44100, rates={16000, 44100})}

# A1 home PC: USB speakerphone default. R8: WASAPI shared first (model: 48 kHz only -> native + resample);
# on the real Jabra WASAPI also takes 16 kHz. WDM-KS @16k remains the fallback.
ns = app(machine([dict(name="Микрофон телефона (Jabra Speak 710)", default=True, apis=FULL),
                  dict(name="Микрофон (Realtek High Definition Audio)",
                       apis={MM: dict(max_in=2, native=44100), DS: dict(max_in=2, native=44100),
                             WA: dict(max_in=2, native=48000, rates={48000}),
                             KS: dict(max_in=2, native=44100, rates={44100})}),
                  dict(name="CABLE Output (VB-Audio Virtual Cable)", apis={MM: dict(native=44100), KS: dict(native=44100)})]))
run("A1", "home PC: USB speakerphone default, WASAPI shared first (R8) + onboard + virtual cable", ns, True, WA, 48000,
    "Микрофон телефона (Jabra Speak 710)")

# A2 USB soundbar: 44.1 kHz device, refuses 16 kHz on WASAPI and WDM-KS (measured: Dell AC511)
ns = app(machine([dict(name="Микрофон (2- Dell AC511 USB SoundBar)", default=True,
                       apis={MM: dict(native=44100, rates={16000, 44100}), DS: dict(native=44100, rates={16000, 44100}),
                             WA: dict(max_in=2, native=44100, rates={44100}), KS: dict(max_in=2, native=44100, rates={44100})})]))
run("A2", "USB soundbar 44.1k only (16k refused on WASAPI/WDM-KS)", ns, True, WA, 44100)

# A3 work laptop: only WDM-KS opens at all
ns = app(machine([dict(name="Microphone (Intel Smart Sound Technology)", default=True,
                       apis={MM: dict(busy=True), DS: dict(busy=True), WA: dict(busy=True), KS: dict(native=16000, rates={16000})})]))
run("A3", "built-in mic: only WDM-KS endpoint opens", ns, True, KS, 16000)

# A4 Bluetooth headset: no WDM-KS; HFP narrowband 8 kHz
ns = app(machine([dict(name="Headset (Jabra Elite 65t Hands-Free)", default=True,
                       apis={MM: dict(native=8000, rates={8000}), DS: dict(native=8000, rates={8000}),
                             WA: dict(native=8000, rates={8000})})], outputs=1))
run("A4", "Bluetooth headset, 8 kHz hands-free only", ns, True, WA, 8000)
print("        mic_state rate:", ns["mic_state"]["rate"], "(-> resampled to 16 kHz by resample_to)")

# A5 Bluetooth wideband 16 kHz
ns = app(machine([dict(name="Headset (WH-1000XM4 Hands-Free)", default=True,
                       apis={MM: dict(native=16000, rates={16000}), DS: dict(native=16000, rates={16000}),
                             WA: dict(native=16000, rates={16000})})], outputs=1))
run("A5", "Bluetooth headset, 16 kHz hands-free", ns, True, WA, 16000)

# A6 no microphone at all
ns = app(machine([], outputs=3))
run("A6", "desktop without any microphone", ns, False)

# A7 audio stack broken: enumeration raises
sd = machine([dict(name="Microphone (Realtek Audio)", default=True, apis=FULL)])
sd.fail_enumeration = True
run("A7", "PortAudio cannot enumerate devices (raises on every query)", ns := app(sd), False)

# A8 privacy: devices are listed but every open is refused
ns = app(machine([dict(name="Microphone (Realtek Audio)", default=True,
                       apis={a: dict(busy=True) for a in (MM, DS, WA, KS)})]))
run("A8", "microphone access denied: devices listed, every open refused", ns, False,
    expect_tray="Нет доступа к микрофону — проверьте разрешения Windows")

# A9 no default device set, a webcam exists
ns = app(machine([dict(name="Microphone (HD Pro Webcam C920)",
                       apis={MM: dict(native=44100, rates={16000, 44100}), DS: dict(native=44100, rates={16000, 44100}),
                             WA: dict(max_in=2, native=48e3, rates={48000}), KS: dict(max_in=2, native=44100, rates={44100})})],
                 outputs=2, default_pair=[-1, 0]))
run("A9", "no default input set; webcam available", ns, True, WA, 48000, log_has=["unavailable — using fallback"])

# A10 preferred mic (ini): its WDM-KS endpoint is held by another app -> WASAPI endpoint of the same mic
ns = app(machine([dict(name="Микрофон (Jabra Evolve 65)", default=False,
                       apis={MM: dict(native=16000, rates={16000}), DS: dict(native=16000, rates={16000}),
                             WA: dict(native=48000, rates={48000}), KS: dict(busy=True)}),
                  dict(name="Microphone (Realtek Audio)", default=True, apis=FULL)]), mic_pref="jabra evolve")
run("A10", "preferred mic busy on WDM-KS -> same mic via WASAPI", ns, True, WA, 48000, "Микрофон (Jabra Evolve 65)")

# A11 preferred mic not plugged in
ns = app(machine([dict(name="Microphone (Realtek Audio)", default=True, apis=FULL)]), mic_pref="jabra evolve")
run("A11", "preferred mic unplugged -> system default", ns, True, WA, 48000, "Microphone (Realtek Audio)",
    log_has=["not found"])

# A12 default is a virtual cable the user chose himself (e.g. SteelSeries/NVIDIA processing)
ns = app(machine([dict(name="VB-Cable (VB-Audio Virtual Cable)", default=True, apis={MM: dict(native=44100), KS: dict(native=44100)}),
                  dict(name="Microphone (Realtek Audio)", default=False, apis=FULL)]))
run("A12", "user's default IS a virtual cable", ns, True, MM, 16000, "VB-Cable (VB-Audio Virtual Cable)")

# A13 default disappears between listing and open (Bluetooth off), another mic present
ns = app(machine([dict(name="Headset (BT Hands-Free)", default=True, apis={MM: dict(native=8000), DS: dict(native=8000), WA: dict(native=8000)}),
                  dict(name="Microphone (Realtek Audio)", default=False, apis=FULL)]))
for e in ns["sd"].eps:
    if getattr(e, "mic", "") == "Headset (BT Hands-Free)":
        e.gone = True
run("A13", "default mic vanishes before the open; onboard mic present", ns, True, WA, 48000, "Microphone (Realtek Audio)",
    log_has=["using fallback"])

# A14 reuse: stream already alive (continuous mode), default unchanged -> no new open attempts
sd = machine([dict(name="Microphone (Realtek Audio)", default=True, apis=FULL)])
ns = app(sd)
assert ns["ensure_stream"]() is True
held = ns["stream_ref"]["stream"]
n_before = len(sd.attempts)
run("A14", "reuse: stream held (continuous mode), default unchanged", ns, True, WA, 48000)
print("        same stream object kept:", ns["stream_ref"]["stream"] is held, " new attempts:", len(sd.attempts) - n_before)

# A15 reuse: stream held, but Windows default switched to a new device (headset plugged in)
sd = ns["sd"]
new_ep = Endpoint("Headset (USB Hands-Free)", WA, 1, 48000, {16000, 48000})
new_ep.mic, new_ep.is_default, new_ep.streams = "Headset (USB Hands-Free)", True, 0
sd.eps.append(new_ep)
for e in sd.eps:
    if getattr(e, "mic", "") == "Microphone (Realtek Audio)":
        e.is_default = False
sd.default.device[0] = None  # the default pair now points nowhere; host APIs know the headset
ns["close_stream"]()  # what stop_and_transcribe does after every dictation
run("A15", "between dictations: Windows default switched to a newly plugged headset", ns, True, WA, 16000,
    "Headset (USB Hands-Free)")

# A16 stale default index reported by a host API (device list changed since)
sd = machine([dict(name="Microphone (Realtek Audio)", default=True, apis=FULL)])
sd.stale_default = 10 ** 6
run("A16", "host API reports a stale default index", ns := app(sd), True, WA, 48000)

# A17 every default endpoint busy (another app in exclusive mode), junk inputs around
ns = app(machine([dict(name="Microphone (Realtek Audio)", default=True, apis={a: dict(busy=True) for a in (MM, DS, WA, KS)}),
                  dict(name="Линия (Realtek HD Audio Line input)",
                       apis={MM: dict(native=44100), DS: dict(native=44100), KS: dict(max_in=2, native=44100)}),
                  dict(name="NVIDIA Broadcast Virtual Audio Device", apis={MM: dict(native=48000), KS: dict(native=48000)})]))
run("A17", "default busy everywhere; line-in and a virtual device remain", ns, True, KS, 16000,
    "Линия (Realtek HD Audio Line input)", log_has=["unavailable — using fallback"])

# A18 device with a zero sample rate and a 96 kHz interface
ns = app(machine([dict(name="Microphone (USB Audio CODEC)", default=True, apis={MM: dict(native=0, rates={0, 16000, 48000}), KS: dict(native=0, rates={16000, 48000})})], outputs=1))
run("A18", "device reporting 0 Hz as its native rate", ns, True, KS, 16000)
ns = app(machine([dict(name="Microphone (Scarlett Solo USB)", default=True,
                       apis={MM: dict(native=96000, rates={96000}), DS: dict(native=96000, rates={96000}),
                             WA: dict(native=96000, rates={96000}), KS: dict(native=96000, rates={96000})})], outputs=1))
run("A19", "96 kHz audio interface (16k refused everywhere)", ns, True, WA, 96000)

# A20 stereo-only endpoint (channels=1 refused) on WASAPI/WDM-KS, MME converts
ns = app(machine([dict(name="Stereo Mix (Realtek HD Audio)", default=True,
                       apis={MM: dict(max_in=2, native=44100, rates={16000, 44100}), DS: dict(max_in=2, native=44100, rates={16000, 44100}),
                             WA: dict(max_in=2, native=48000, rates={48000}, stereo_only=True),
                             KS: dict(max_in=2, native=48000, rates={48000}, stereo_only=True)})]))
run("A20", "stereo-only capture on WASAPI/WDM-KS; MME and DirectSound convert", ns, True, DS, 16000)

# A21 everything stereo-only except nothing converts
ns = app(machine([dict(name="Digital In (S/PDIF)", default=True,
                       apis={a: dict(max_in=2, native=48000, rates={48000}, stereo_only=True) for a in (MM, DS, WA, KS)})], outputs=1))
run("A21", "stereo-only device, no converting API at all", ns, False,
    expect_tray="Нет доступа к микрофону — проверьте разрешения Windows")

print(f"\n{RESULTS.count('PASS')} passed, {RESULTS.count('FAIL')} failed of {len(RESULTS)} scenarios")

# ---- resampler on real code: rate in -> 16 kHz, tone and level preserved? ----
print("\nresample_to (real code): 440 Hz tone, 1.0 s")
for src in (8000, 11025, 22050, 32000, 44100, 48000, 96000):
    t = np.arange(src) / src
    x = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    y = vb.resample_to(x, src, 16000)
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    f0 = np.argmax(spec) * 16000 / len(y)
    print(f"  {src:>5} -> 16000: out {len(y) / 16000:.3f} s, peak {np.abs(y).max():.3f}, tone {f0:6.1f} Hz")
