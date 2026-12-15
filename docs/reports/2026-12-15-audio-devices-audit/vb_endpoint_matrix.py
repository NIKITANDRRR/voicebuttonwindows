"""Read-only endpoint matrix (audit 15.12.2026): for EVERY input endpoint on this machine
repeat the app's own attempt order (voicebutton.ensure_stream: mono float32,
rates 16000 -> native -> 48000 -> 44100 -> 32000) and report what opens first and how long
the failures take. Streams are stopped right after a successful start; nothing is recorded."""
import json
import sys
import time

import sounddevice as sd

PRIO = {"Windows WDM-KS": 0, "Windows WASAPI": 1, "Windows DirectSound": 2, "MME": 3}
SKIP = ("переназнач", "remap", "vb-audio", "cable", "virtual", "steam")
out = {"hostapis": [], "default_pair": list(sd.default.device), "rows": []}

for h in sd.query_hostapis():
    di = h.get("default_input_device")
    out["hostapis"].append({
        "name": h["name"], "default_input_device": di,
        "default_input_name": sd.query_devices(di)["name"] if di is not None and di >= 0 else None,
        "devices": len(h["devices"]),
    })

devs = sd.query_devices()
print(f"default pair: {sd.default.device}   inputs: {sum(1 for d in devs if d['max_input_channels'] > 0)}"
      f"   host APIs: {', '.join(h['name'] for h in sd.query_hostapis())}")
for h in out["hostapis"]:
    print(f"  {h['name']:22} default input #{h['default_input_device']}: {h['default_input_name']}")
print()
print(f"{'#':>3} {'api':12} {'ch':>2} {'native':>6}  {'opens@':>7} {'fail_ms':>7}  name")

for i, d in enumerate(devs):
    if d["max_input_channels"] <= 0:
        continue
    api = sd.query_hostapis(d["hostapi"])["name"]
    native = int(round(d["default_samplerate"]))
    rates = [16000] + [r for r in (native, 48000, 44100, 32000) if r and r != 16000]
    row = {"idx": i, "api": api, "name": d["name"], "max_in": d["max_input_channels"], "native": native,
           "skip": any(b in d["name"].lower() for b in SKIP), "opens_at": None, "fail_ms": 0.0,
           "errors": []}
    t_fail = 0.0
    for rate in rates:
        t0 = time.perf_counter()
        try:
            s = sd.InputStream(samplerate=rate, channels=1, dtype="float32", callback=lambda *a: None,
                               blocksize=int(rate * 0.1), device=i)
            s.start()
            s.stop()
            s.close()
            row["opens_at"] = rate
            break
        except Exception as e:
            t_fail += (time.perf_counter() - t0) * 1000
            row["errors"].append(f"{rate}: {str(e).splitlines()[0][:60]}")
    row["fail_ms"] = round(t_fail)
    # can this endpoint also deliver the fallbacks the diagnostic opener uses?
    extra = {}
    for label, kw in (("16k/2ch", dict(samplerate=16000, channels=min(2, d["max_input_channels"]))),
                      ("16k/int16", dict(samplerate=16000, channels=1, dtype="int16"))):
        kw.setdefault("dtype", "float32")
        try:
            s = sd.InputStream(callback=lambda *a: None, blocksize=1600, device=i, **kw)
            s.start()
            s.stop()
            s.close()
            extra[label] = "yes"
        except Exception as e:
            extra[label] = "no: " + str(e).splitlines()[0][:40]
    row["extra_formats"] = extra
    out["rows"].append(row)
    mark = "SKIP" if row["skip"] else "    "
    print(f"{mark}{i:>2} {api.replace('Windows ', ''):12} {d['max_input_channels']:>2} {native:>6}  "
          f"{str(row['opens_at'] or '-'):>7} {row['fail_ms']:>7}  {d['name'][:58]}")

json.dump(out, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\nsaved: {sys.argv[1]}")
