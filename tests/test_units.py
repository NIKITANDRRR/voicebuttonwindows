"""Unit tests for the pure helpers of voicebutton.py (no audio device needed).

Run with the project venv:
    .venv\\Scripts\\python.exe tests\\test_units.py      (plain runner)
    .venv\\Scripts\\python.exe -m pytest tests           (if pytest is installed)
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import voicebutton as vb  # noqa: E402


def test_term_fixes_restore_canonical_spelling():
    got = vb.apply_term_fixes("метраникс внедрил систему на чцз, км прошёл согласование")
    assert got == "Метраникс внедрил систему на ЧЦЗ, КМ прошёл согласование"


def test_term_fixes_known_mishearings():
    assert vb.apply_term_fixes("отправь мне тэо по скв до пятницы") == "отправь мне ТЭО по САКВ до пятницы"
    assert vb.apply_term_fixes("Согласование тфлс в работе") == "Согласование ТФВС в работе"


def test_term_fixes_multiword_phrase():
    assert vb.apply_term_fixes("заказ пг метран на завтра") == "заказ ПГ Метран на завтра"


def test_term_fixes_never_touch_word_forms():
    # no fuzzy matching: a declined form is not a misspelled term
    assert vb.apply_term_fixes("узнай артикула и артикулов") == "узнай артикула и артикулов"
    assert vb.apply_term_fixes("метраникса") == "метраникса"


def test_term_fixes_empty():
    assert vb.apply_term_fixes("") == ""


def test_parse_term_fixes():
    assert vb.parse_term_fixes("скв=САКВ, тфлс = ТФВС ; бсд=БСД") == {
        "скв": "САКВ", "тфлс": "ТФВС", "бсд": "БСД"}
    assert vb.parse_term_fixes("мусор, =x, a=") == {}


def test_join_utterances():
    assert vb._join_utterances([]) == ""
    assert vb._join_utterances(["Один"]) == "Один"
    assert vb._join_utterances(["Согласование в работе", "Мы подняли сервис"]) == \
        "Согласование в работе. Мы подняли сервис"
    assert vb._join_utterances(["Готово.", "Потом"]) == "Готово. Потом"
    assert vb._join_utterances(["Правда?", "Да"]) == "Правда? Да"


def test_resample_to_keeps_tone():
    sr = 48000
    t = np.arange(sr, dtype=np.float64) / sr
    tone = np.sin(2 * np.pi * 440 * t).astype(np.float32)  # 440 whole cycles in 1 s
    out = vb.resample_to(tone, sr)
    assert len(out) == 16000 and out.dtype == np.float32
    t2 = np.arange(16000, dtype=np.float64) / 16000
    assert float(np.max(np.abs(out - np.sin(2 * np.pi * 440 * t2)))) < 0.01


def test_resample_to_edge_cases():
    assert len(vb.resample_to(np.zeros(0, dtype=np.float32), 48000)) == 0
    same = np.zeros(16, dtype=np.float32)
    assert vb.resample_to(same, vb.SAMPLE_RATE) is same


def test_punctuate_pauses():
    from types import SimpleNamespace

    def res(tokens, gaps):  # gaps[i] = silence before token i
        starts, ends, t = [], [], 0.0
        for i, tok in enumerate(tokens):
            t += gaps[i]
            starts.append(t)
            ends.append(t + 0.2)
            t += 0.2
        return SimpleNamespace(text="".join(tokens), tokens=tokens, timestamps=starts, end_timestamps=ends)

    # a 2.5 s pause between utterances -> period + capital
    got = vb.punctuate_pauses(res(["Согласование", " ТФВС", " в", " работе", " мы", " подняли"],
                                  [0, .3, .3, .3, 2.5, .3]))
    assert got == "Согласование ТФВС в работе. Мы подняли"
    # model already placed a comma: pause after it changes nothing
    got = vb.punctuate_pauses(res([" придётся", ",", " видимо", " звонить"], [0, .3, 1.4, .3]))
    assert got == "придётся, видимо звонить"
    # short pauses are not sentence boundaries
    got = vb.punctuate_pauses(res([" мы", " подняли", " сервис"], [0, .4, .6]))
    assert got == "мы подняли сервис"
    # nothing to align -> raw text
    assert vb.punctuate_pauses(SimpleNamespace(text="Привет", tokens=None, timestamps=None,
                                                end_timestamps=None)) == "Привет"


def test_speech_spans_silence_is_empty():
    # Silero VAD (assets/silero_vad_v6.onnx) finds no speech in pure silence,
    # so GigaAM never sees it and cannot invent words there
    assert vb.speech_spans(np.zeros(vb.SAMPLE_RATE * 5, dtype=np.float32)) == []


def test_speech_spans_assembles_spans_from_probs():
    # Drive the span state machine with a synthetic Silero probability curve:
    # 1 s silence, 2 s speech, 4 s silence (>= 3 s pause -> split), 1 s speech,
    # 1 s silence.  The real model's output for synthetic tones is ~0.3 (see the
    # silence test), so the curve is injected instead of synthesising speech.
    sr, w = vb.SAMPLE_RATE, 512
    probs = np.zeros(sr * 9 // w, dtype=np.float32)
    probs[int(sr * 1 / w):int(sr * 3 / w)] = 0.9
    probs[int(sr *7 / w):int(sr * 8 / w)] = 0.9
    orig = vb._vad_probs
    vb._vad_probs = lambda audio, **kw: probs[: len(audio) // w]
    try:
        spans = vb.speech_spans(np.zeros(sr * 9, dtype=np.float32))
    finally:
        vb._vad_probs = orig
    assert len(spans) == 2, spans
    tol = int(sr * 0.2)
    assert spans[0][0] < sr * 1 and abs(spans[0][1] - sr * 3) < tol
    assert abs(spans[1][0] - sr * 7) < tol and spans[1][1] == sr * 9


def test_paste_lcid_follows_language_and_override():
    saved_locale, saved_lang = vb.PASTE_LOCALE, vb.LANGUAGE
    try:
        vb.LANGUAGE = "ru"
        vb.PASTE_LOCALE = "auto"
        assert vb.paste_lcid() == 0x0419
        vb.LANGUAGE = "en"
        assert vb.paste_lcid() == 0x0409
        vb.PASTE_LOCALE = "off"
        assert vb.paste_lcid() is None
        vb.PASTE_LOCALE = "de"
        assert vb.paste_lcid() == 0x0407
        vb.PASTE_LOCALE = "1049"          # explicit LCID
        assert vb.paste_lcid() == 1049
    finally:
        vb.PASTE_LOCALE, vb.LANGUAGE = saved_locale, saved_lang


def test_html_payload_offsets_point_at_the_fragment():
    payload = vb._html_payload("Привет <мир>", "ru-RU")
    head, _, _doc = payload.decode("utf-8").partition("<html>")
    fields = dict(line.split(":", 1) for line in head.splitlines() if ":" in line)
    start_html, end_html = int(fields["StartHTML"]), int(fields["EndHTML"])
    start_frag, end_frag = int(fields["StartFragment"]), int(fields["EndFragment"])
    assert payload[start_html:start_html + 6] == b"<html>"
    assert end_html == len(payload)
    assert payload[start_frag:start_frag + 6] == b"<span "
    assert payload[end_frag - 7:end_frag] == b"</span>"
    assert b'lang="ru-RU"' in payload
    assert b"letter-spacing:0.0pt" in payload
    assert "Привет &lt;мир&gt;".encode("utf-8") in payload


def test_tsc_file_name_format():
    import time as _t
    name = vb.tsc_file_name(_t.strptime("231512 25122026", "%H%M%S %d%m%Y"))
    assert name == "transc_231512_25122026.tsc"


def test_mic_model_and_pretty_name():
    hfp = "Головной телефон (@System32\\drivers\\bthhfenum.sys,#2;%1 Hands-Free%0\r\n;(Baseus Bowie H1s))"
    assert vb._mic_model(hfp) == "baseus bowie h1s"
    assert vb._mic_model("Головной телефон (Baseus Bowie ") == "baseus bowie"
    assert vb._mic_model("Головной телефон (Baseus Bowie H1s)") == "baseus bowie h1s"
    assert vb._pretty_mic_name(hfp) == "Hands-Free (Baseus Bowie H1s)"
    assert "\n" not in vb._pretty_mic_name(hfp)
    assert vb._pretty_mic_name("Микрофон (Realtek(R) Audio)") == "Микрофон (Realtek(R) Audio)"


def test_file_recording_worker_flushes_the_tail():
    import tempfile
    import threading
    import time as _t
    audio = np.sin(2 * np.pi * 220 * np.arange(int(vb.SAMPLE_RATE * 1.6)) / vb.SAMPLE_RATE).astype(np.float32)
    pos = {"i": 0}

    def get_audio():
        if pos["i"] >= len(audio):
            return np.zeros(0, dtype=np.float32)
        chunk = audio[pos["i"]:pos["i"] + int(vb.SAMPLE_RATE * 0.2)]
        pos["i"] += chunk.size
        return chunk

    stop = threading.Event()
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / vb.tsc_file_name()
        t = threading.Thread(target=vb.file_recording_worker,
                             args=(str(path), stop, get_audio, lambda: False,
                                   lambda seg: "сегмент"), daemon=True)
        t.start()
        _t.sleep(0.7)
        stop.set()
        t.join(5)
        text = path.read_text(encoding="utf-8")
    assert text.strip() == "сегмент"


def test_keysym_to_name_accepts_fkeys_and_letters():
    assert vb._keysym_to_name("F9") == "f9"
    assert vb._keysym_to_name("F12") == "f12"
    assert vb._keysym_to_name("a") == "a"
    assert vb._keysym_to_name("Insert") == "insert"
    assert vb._keysym_to_name("Pause") == "pause"
    assert vb._keysym_to_name("Shift_L") is None      # a modifier alone is not a key
    assert vb._keysym_to_name("dead_acute") is None


def test_combo_str_orders_modifiers():
    assert vb._combo_str({"shift", "ctrl"}, "f9") == "ctrl+shift+f9"
    assert vb._combo_str(set(), "f9") == "f9"
    assert vb._combo_str({"alt", "ctrl", "windows"}, "k") == "ctrl+alt+windows+k"


def test_relative_cache_dir_is_relative_to_the_ini():
    import tempfile
    orig_ini, orig_dir = vb.CONFIG_FILE, vb.MODEL_CACHE_DIR
    try:
        with tempfile.TemporaryDirectory() as d:
            ini = Path(d) / "voicebutton.ini"
            ini.write_text("[model]\ncache_dir = model\n", encoding="utf-8")
            vb.CONFIG_FILE = ini
            vb.MODEL_CACHE_DIR = None
            vb._load_config_file()
            assert vb.MODEL_CACHE_DIR == str(Path(d) / "model")
    finally:
        vb.CONFIG_FILE, vb.MODEL_CACHE_DIR = orig_ini, orig_dir


def test_find_gigaam_local_accepts_a_flat_cache_dir():
    import tempfile
    orig_dir, orig_spec = vb.MODEL_CACHE_DIR, vb._gigaam_spec
    try:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config.json").write_text("{}", encoding="utf-8")
            (Path(d) / "v4_rnnt_encoder.int8.onnx").write_bytes(b"x")
            vb.MODEL_CACHE_DIR = d
            vb._gigaam_spec = lambda name: ("istupakov/gigaam-v4-onnx", ["v4_rnnt_encoder.int8.onnx"])
            assert vb._find_gigaam_local("gigaam-v4-e2e-rnnt") == d
    finally:
        vb.MODEL_CACHE_DIR, vb._gigaam_spec = orig_dir, orig_spec


if __name__ == "__main__":
    failed = 0
    for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL  {name}: {e!r}")
    print(f"\n{failed} failed")
    sys.exit(1 if failed else 0)
