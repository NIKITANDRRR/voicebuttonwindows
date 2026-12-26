"""Recognition quality benchmark on YOUR voice and YOUR microphone.

    .venv\\Scripts\\python.exe scripts\\bench_quality.py record         # read 20 phrases (~5 min)
    .venv\\Scripts\\python.exe scripts\\bench_quality.py run             # all CPU candidates
    .venv\\Scripts\\python.exe scripts\\bench_quality.py run gigaam small # labels containing a word

Every candidate is the app's real code path (same VAD, prompt, term repair),
so the table shows what F9 will produce, not a lab number: word errors against
the reference text, domain-term hits, time per phrase. Recording starts when
you speak and stops after 1.3 s of silence, so a phrase cannot "slide" out of
its window (that had happened with the old fixed-length bench_real_*.wav).
Recordings and results live in scripts/bench_wavs/<computer>/ (gitignored).
"""
import gc
import json
import platform
import re
import socket
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import voicebutton as vb  # noqa: E402

SET_FILE = HERE / "bench_set.json"
WAV_ROOT = HERE / "bench_wavs"
START_RMS, END_SILENCE_S, WAIT_S, MAX_S = 0.006, 1.3, 8.0, 30.0


# ── scoring ──────────────────────────────────────────────

def norm_words(text):
    text = text.lower().replace("ё", "е")
    return re.sub(r"[^а-яa-z0-9]+", " ", text).split()


def match_terms(terms, text):
    """Whole-word, non-overlapping term hits (H31): 'САК' must not count inside
    'САКВ', and 'Метран' must not be counted inside 'ПГ Метран'."""
    words = norm_words(text)
    used = [False] * len(words)
    found = set()
    for term in sorted(terms, key=lambda t: -len(norm_words(str(t)))):
        tw = norm_words(str(term))
        n = len(tw)
        if not n:
            continue
        for i in range(len(words) - n + 1):
            if not any(used[i:i + n]) and words[i:i + n] == tw:
                used[i:i + n] = [True] * n
                found.add(term)
                break
    return [t for t in terms if t in found]


def edit_ops(ref, hyp):
    """Levenshtein alignment -> (substitutions, deletions, insertions)."""
    R, H = len(ref), len(hyp)
    d = [[0] * (H + 1) for _ in range(R + 1)]
    for i in range(R + 1):
        d[i][0] = i
    for j in range(H + 1):
        d[0][j] = j
    for i in range(1, R + 1):
        for j in range(1, H + 1):
            d[i][j] = min(d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]),
                          d[i - 1][j] + 1, d[i][j - 1] + 1)
    sub = dele = ins = 0
    i, j = R, H
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            sub += ref[i - 1] != hyp[j - 1]
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            dele, i = dele + 1, i - 1
        else:
            ins, j = ins + 1, j - 1
    return sub, dele, ins


# ── recording ────────────────────────────────────────────

def _beep(freq=880, dur=0.12):
    try:
        import winsound
        winsound.Beep(freq, int(dur * 1000))
    except Exception:
        pass


def record_phrase():
    """Record from the system default mic: start on speech, stop after
    END_SILENCE_S of silence. Returns mono float32 @ 16 kHz, or None."""
    frames, level = [], {"v": 0.0}

    def _cb(indata, n, time_info, status):
        level["v"] = float(np.sqrt(np.mean(indata[:, 0].astype(np.float32) ** 2)))
        frames.append(indata.copy())

    stream, sr = vb.open_input_stream(None, _cb)  # the app's own open path
    block = stream.blocksize or int(sr * 0.1)
    try:
        t0 = time.time()
        while level["v"] < START_RMS and time.time() - t0 < WAIT_S:
            time.sleep(0.02)
        if level["v"] < START_RMS:
            return None
        del frames[:-max(1, int(0.3 * sr / block))]  # keep a 0.3 s pre-roll
        last_voice = time.time()
        while time.time() - last_voice < END_SILENCE_S and time.time() - t0 < MAX_S:
            if level["v"] >= START_RMS:
                last_voice = time.time()
            time.sleep(0.02)
    finally:
        stream.stop()
        stream.close()
    audio = np.concatenate(frames, axis=0).astype(np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return vb.resample_to(audio.flatten(), sr)


def write_wav(path, audio):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(vb.SAMPLE_RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return data.astype(np.float32) / 32768.0


def load_set():
    return json.loads(SET_FILE.read_text(encoding="utf-8"))["phrases"]


def record():
    phrases = load_set()
    out_dir = WAV_ROOT / socket.gethostname()
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Recording {len(phrases)} phrases into {out_dir}")
    print("Wait for the beep, then read the phrase as you would dictate it.")
    idx = 0
    while idx < len(phrases):
        p = phrases[idx]
        print(f"\n[{idx + 1}/{len(phrases)}] ({p['group']})  {p['text']}")
        ans = input("  Enter = record   r = redo previous   s = skip   q = quit > ").strip().lower()
        if ans == "q":
            break
        if ans == "s":
            idx += 1
            continue
        if ans == "r":
            idx = max(0, idx - 1)
            continue
        if ans:
            continue
        _beep()
        audio = record_phrase()
        if audio is None:
            print("  nothing heard — speak right after the beep")
            continue
        write_wav(out_dir / f"{p['id']}.wav", audio)
        print(f"  saved {p['id']}.wav  ({len(audio) / vb.SAMPLE_RATE:.1f} s)")
        idx += 1
    print("\nDone. Now:  scripts\\bench_quality.py run")


# ── candidates (the app's real engines) ──────────────────

def _whisper(size):
    def make():
        from faster_whisper import WhisperModel
        kwargs = dict(device="cpu", compute_type="int8")
        if vb.MODEL_CACHE_DIR:
            kwargs["download_root"] = vb.MODEL_CACHE_DIR
        return vb.WhisperEngine(WhisperModel(size, **kwargs))
    return make


def _gigaam(name):
    def make():
        return vb.GigaAMEngine(vb._load_gigaam(name))
    return make


CANDS = [
    ("whisper-small", _whisper("small")),   # what CPU machines ran before the GigaAM engine
    ("whisper-medium", _whisper("medium")),
    ("gigaam-v4", _gigaam("gigaam-v4-e2e-rnnt")),
    ("gigaam-v3", _gigaam("gigaam-v3-e2e-rnnt")),
]


def run(filters):
    host = socket.gethostname()
    wav_dir = WAV_ROOT / host
    if not wav_dir.is_dir():
        print(f"No recordings in {wav_dir}. Run: scripts\\bench_quality.py record")
        return 1
    clips = [(p, read_wav(wav_dir / f"{p['id']}.wav")) for p in load_set()
             if (wav_dir / f"{p['id']}.wav").exists()]
    if not clips:
        print(f"No WAVs in {wav_dir}")
        return 1
    print(f"{socket.gethostname()} | {platform.processor()} | {len(clips)} phrases | CPU only")

    results = {}
    for label, factory in CANDS:
        if filters and not any(f in label for f in filters):
            continue
        print(f"\n=== {label} ===", flush=True)
        t0 = time.time()
        engine = factory()
        engine.warmup()
        print(f"loaded + warmed up in {time.time() - t0:.1f}s", flush=True)
        rows = []
        for p, audio in clips:
            t0 = time.time()
            text = engine.transcribe(audio)
            dt = time.time() - t0
            ref = norm_words(p["text"])
            sub, dele, ins = edit_ops(ref, norm_words(text))
            hits = match_terms(p["terms"], text)
            rows.append(dict(id=p["id"], group=p["group"], ref=p["text"], hyp=text,
                             dur=round(len(audio) / vb.SAMPLE_RATE, 2), time=round(dt, 3),
                             sub=sub, dele=dele, ins=ins, nref=len(ref),
                             terms=p["terms"], term_hits=hits))
        errs = sum(r["sub"] + r["dele"] + r["ins"] for r in rows)
        words = sum(r["nref"] for r in rows)
        groups = sorted({r["group"] for r in rows})
        results[label] = dict(
            rows=rows, errors=errs, words=words,
            wer=round(errs / words, 4) if words else None,
            wer_by_group={g: round(sum(r["sub"] + r["dele"] + r["ins"] for r in rows if r["group"] == g)
                                  / max(1, sum(r["nref"] for r in rows if r["group"] == g)), 4)
                          for g in groups},
            term_hits=f"{sum(len(r['term_hits']) for r in rows)}/{sum(len(r['terms']) for r in rows)}",
            time_avg=round(sum(r["time"] for r in rows) / len(rows), 3),
            time_max=round(max(r["time"] for r in rows), 3),
            rtf=round(sum(r["time"] for r in rows) / max(1e-9, sum(r["dur"] for r in rows)), 3),
        )
        del engine
        gc.collect()

    lines = [
        f"VoiceButton CPU benchmark — {host} — {time.strftime('%Y-%m-%d %H:%M')}",
        f"{platform.processor()} | {platform.platform()} | {len(clips)} phrases",
        "",
        f"{'candidate':16} {'WER':>6} {'terms':>7} {'t avg':>6} {'t max':>6} {'RTF':>6}   WER by group",
    ]
    for label, r in results.items():
        by = "  ".join(f"{g}={v:.3f}" for g, v in r["wer_by_group"].items())
        lines.append(f"{label:16} {r['wer']:>6.3f} {r['term_hits']:>7} {r['time_avg']:>6.2f} "
                     f"{r['time_max']:>6.2f} {r['rtf']:>6.3f}   {by}")
    lines += ["", "WER = share of words wrong (substituted + missing + inserted); terms = domain",
              "terms recognised exactly; t = seconds per phrase; RTF = time / speech duration.", ""]
    for label, r in results.items():
        lines.append(f"--- {label}: errors ---")
        for row in r["rows"]:
            if row["sub"] + row["dele"] + row["ins"] or len(row["term_hits"]) < len(row["terms"]):
                miss = [t for t in row["terms"] if t not in row["term_hits"]]
                lines.append(f"{row['id']}  sub={row['sub']} del={row['dele']} ins={row['ins']}"
                             + (f" term-miss={miss}" if miss else ""))
                lines.append(f"   ref: {row['ref']}")
                lines.append(f"   hyp: {row['hyp']}")
        lines.append("")
    report = "\n".join(lines)
    (wav_dir / f"bench_results_{host}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (wav_dir / f"bench_results_{host}.txt").write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"Saved: {wav_dir}")
    return 0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "record":
        return record() or 0
    if mode == "run":
        return run([a.lower() for a in sys.argv[2:]])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
