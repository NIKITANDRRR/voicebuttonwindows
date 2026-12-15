"""Compare recognition engines on the same WAVs with known text.

    .venv\\Scripts\\python.exe scripts\\bench_compare.py                 # home bench phrases
    .venv\\Scripts\\python.exe scripts\\bench_compare.py mydir refs.json # your own set

refs.json: {"name.wav": "reference text", ...}; wavs are 16-bit PCM mono 16 kHz
(record with scripts\\bench_quality.py record or any recorder). Prints word
errors, domain-term hits and time per phrase for every engine that can run on
this machine. Every candidate is the app's real code path.
"""
import gc
import json
import platform
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import voicebutton as vb  # noqa: E402
from bench_quality import edit_ops, norm_words, read_wav  # noqa: E402

ROOT = HERE.parent

# The three bench files recorded 25.11.2026. Their labels in bench_speed.py are
# shifted by one file (verified by speech envelope 14.12.2026): file 1 is
# silence, file 2 holds phrase 1, file 3 the tail of phrase 2 plus phrase 3.
DEFAULT_SET = {
    "bench_real_2.wav": "Привет, отправь мне ТЭО по САКВ до пятницы, пожалуйста.",
    "bench_real_3.wav": "Согласование, ТФВС в работе. Мы подняли сервис, чтобы можно было "
                        "с ноутбука заходить в локалке. Только там нельзя передать показания "
                        "счётчиков, придётся видимо звонить каждый месяц.",
}
TERMS = ["Метраникс", "Метран", "ПГ Метран", "КМ", "ЧЗ", "ЧЦЗ", "ТЭО", "ТФВС", "САКВ", "САК",
         "ФИО", "артикул"]


def _whisper(size, device):
    def make():
        from faster_whisper import WhisperModel
        kwargs = dict(device=device, compute_type="int8_float16" if device == "cuda" else "int8")
        if vb.MODEL_CACHE_DIR:
            kwargs["download_root"] = vb.MODEL_CACHE_DIR
        return vb.WhisperEngine(WhisperModel(size, **kwargs))
    return make


def _gigaam(name):
    def make():
        return vb.GigaAMEngine(vb._load_gigaam(name))
    return make


def candidates(filters):
    cuda = vb.detect_device()[0] == "cuda"
    cands = [
        ("GigaAM-v4 | cpu", _gigaam(vb.GIGAAM_MODEL)),
        ("Whisper small | cpu", _whisper("small", "cpu")),      # the old CPU fallback
        ("Whisper large-v3 | cpu", _whisper("large-v3", "cpu")),  # strongest Whisper, reference
    ]
    if cuda:
        cands.insert(1, ("Whisper medium | cuda", _whisper("medium", "cuda")))  # the home PC's setup
    return [c for c in cands if not filters or any(f in c[0].lower() for f in filters)]


def main():
    argv = [a for a in sys.argv[1:]]
    filters = [a.lower() for a in argv if not a.endswith(".json") and not Path(a).is_dir()]
    wav_dir, refs = ROOT, dict(DEFAULT_SET)
    for a in argv:
        if Path(a).is_dir():
            wav_dir = Path(a)
        elif a.endswith(".json"):
            refs = json.loads(Path(a).read_text(encoding="utf-8"))
    clips = [(n, read_wav(wav_dir / n)) for n in refs if (wav_dir / n).exists()]
    if not clips:
        print("no WAVs found")
        return 1
    print(f"{socket.gethostname()} | {platform.processor()} | GPU: "
          f"{'yes' if vb.detect_device()[0] == 'cuda' else 'no'} | {len(clips)} phrases\n")

    rows = []
    for label, factory in candidates(filters):
        t0 = time.time()
        engine = factory()
        engine.warmup()
        load_s = time.time() - t0
        errs = words = term_hits = term_total = 0
        times, texts = [], []
        for name, audio in clips:
            t0 = time.time()
            text = engine.transcribe(audio)
            times.append(time.time() - t0)
            texts.append(text)
            ref = norm_words(refs[name])
            sub, dele, ins = edit_ops(ref, norm_words(text))
            errs += sub + dele + ins
            words += len(ref)
            lowered = vb._norm_word(text)
            term_hits += sum(vb._norm_word(t) in lowered for t in TERMS
                             if vb._norm_word(t) in " ".join(norm_words(refs[name])))
            term_total += sum(vb._norm_word(t) in " ".join(norm_words(refs[name])) for t in TERMS)
        speech = sum(len(a) / vb.SAMPLE_RATE for _, a in clips)
        rows.append(dict(engine=label, load_s=round(load_s, 1), errors=errs, words=words,
                         wer=errs / words, terms=f"{term_hits}/{term_total}",
                         t_min=round(min(times), 2), t_max=round(max(times), 2),
                         rtf=sum(times) / speech, texts=texts, times=times))
        print(f"done: {label}", flush=True)
        del engine
        gc.collect()

    print(f"\n{'engine':24s} {'WER':>6s} {'errors':>8s} {'terms':>7s} {'fastest':>8s} {'slowest':>8s} {'RTF':>6s}")
    for r in rows:
        print(f"{r['engine']:24s} {r['wer']:6.3f} {r['errors']:>3d}/{r['words']:<4d} {r['terms']:>7s} "
              f"{r['t_min']:7.2f}s {r['t_max']:7.2f}s {r['rtf']:6.3f}")
    print("\nSide by side (ref / engines):")
    for i, (name, _) in enumerate(clips):
        print(f"\n[{name}]  ref: {refs[name]}")
        for r in rows:
            print(f"   {r['engine']:24s} {r['times'][i]:5.2f}s  {r['texts'][i]}")
    out = HERE / "bench_wavs" / "bench_compare.json"  # gitignored, like the recordings
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nSaved: {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
