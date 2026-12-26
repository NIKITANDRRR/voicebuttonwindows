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


def test_resolve_engine():
    saved = vb.ENGINE
    try:
        vb.ENGINE = "auto"
        assert vb.resolve_engine("cpu") == "gigaam"
        assert vb.resolve_engine("cuda") == "whisper"
        vb.ENGINE = "whisper"
        assert vb.resolve_engine("cpu") == "whisper"
        vb.ENGINE = "gigaam"
        assert vb.resolve_engine("cuda") == "gigaam"
    finally:
        vb.ENGINE = saved


def test_speech_spans_silence_is_empty():
    # Silero VAD (bundled with faster-whisper) finds no speech in pure silence,
    # so GigaAM never sees it and cannot invent words there
    assert vb.speech_spans(np.zeros(vb.SAMPLE_RATE * 5, dtype=np.float32)) == []


def test_transcribe_long_splits_long_spans():
    # A single 60 s span must be hard-split into pieces <= 28 s (300 s in one
    # pass = 14 GB of memory). A fake engine records the piece lengths it got.
    orig = vb.speech_spans
    lens = []

    class _Fake:
        def transcribe(self, a):
            lens.append(len(a))
            return "x"

    try:
        vb.speech_spans = lambda a, min_silence_ms=3000: [(0, len(a))]
        r = vb.transcribe_long(np.zeros(vb.SAMPLE_RATE * 60, dtype=np.float32),
                               vb.SAMPLE_RATE, _Fake())
    finally:
        vb.speech_spans = orig
    cap = vb.SAMPLE_RATE * 28 + 1
    assert all(l <= cap for l in lens), lens
    assert len(lens) >= 3, lens  # 60 s / ~26 s = 3 pieces
    assert r["segments"] and r["text"]


def test_interleave_tracks_orders_by_time_and_labels_sides():
    remote = [{"start": 4.0, "end": 6.0, "text": "Привет"},
              {"start": 0.0, "end": 1.5, "text": "Добрый день."}]
    local = [{"start": 1.6, "end": 3.0, "text": "Здравствуйте."},
             {"start": 6.2, "end": 7.0, "text": "   "}]  # blank text is dropped
    rows = vb.interleave_tracks(remote, local)
    assert [(r["who"], r["text"]) for r in rows] == [
        ("Они", "Добрый день."), ("Я", "Здравствуйте."), ("Они", "Привет")]


def test_interleave_tracks_empty_and_ties():
    assert vb.interleave_tracks([], []) == []
    assert vb.interleave_tracks(None, [{"start": 0, "text": ""}]) == []
    # stable sort: on equal starts the remote side comes first
    rows = vb.interleave_tracks([{"start": 2.0, "text": "а"}], [{"start": 2.0, "text": "б"}])
    assert [r["who"] for r in rows] == ["Они", "Я"]


def test_format_dialogue_timecodes():
    rows = [{"t": 0.5, "who": "Они", "text": "Начали."}, {"t": 3723.9, "who": "Я", "text": "Да."}]
    assert vb.format_dialogue(rows) == "[00:00:00] Они: Начали.\n[01:02:03] Я: Да."
    assert vb.format_dialogue([]) == ""


def test_launch_command_names_this_file():
    import os
    cmd = vb.launch_command()
    assert "python" in cmd.lower()
    assert os.path.abspath(vb.__file__).lower() in cmd.lower()


def test_help_blocks_markup():
    blocks = vb._help_blocks("## Заголовок\n• пункт\n\nобычный текст")
    assert blocks == [("h", "Заголовок"), ("b", "пункт"), ("", ""), ("p", "обычный текст")]
    assert vb._help_blocks("") == [("", "")]


def test_ui_translation_ru_and_en():
    saved = (vb._UI, vb.UI_LANGUAGE)
    try:
        vb._UI = "ru"
        assert vb.T("Справка") == "Справка"
        assert vb.T("Готов") == "Готов"
        vb._UI = "en"
        assert vb.T("Справка") == "Help"
        assert vb.T("Готов") == "Ready"
        assert vb.T("Нет такого ключа") == "Нет такого ключа"  # falls through to the source
    finally:
        vb._UI, vb.UI_LANGUAGE = saved


def test_resolve_ui_language_explicit_wins():
    saved = vb.UI_LANGUAGE
    try:
        vb.UI_LANGUAGE = "en"
        assert vb.resolve_ui_language() == "en"
        vb.UI_LANGUAGE = "ru"
        assert vb.resolve_ui_language() == "ru"
    finally:
        vb.UI_LANGUAGE = saved


def test_ui_translation_templates_format():
    saved = vb._UI
    try:
        vb._UI = "en"
        assert vb.T("{K} — вставить из истории (последние {N})").format(K="F8", N=10) == \
            "F8 = paste from history (10 last)"
        vb._UI = "ru"
        assert vb.T("{K} — вставить из истории (последние {N})").format(K="F8", N=10) == \
            "F8 — вставить из истории (последние 10)"
    finally:
        vb._UI = saved


def test_paste_lcid():
    saved = (vb.PASTE_LOCALE, vb.LANGUAGE)
    try:
        vb.PASTE_LOCALE = "auto"
        vb.LANGUAGE = "ru"
        assert vb.paste_lcid() == 0x0419
        vb.LANGUAGE = "en"
        assert vb.paste_lcid() == 0x0409
        vb.PASTE_LOCALE = "off"
        assert vb.paste_lcid() is None
        vb.PASTE_LOCALE = "1049"
        assert vb.paste_lcid() == 1049
    finally:
        vb.PASTE_LOCALE, vb.LANGUAGE = saved


def test_pretty_mic_name():
    assert vb._pretty_mic_name("BTHHFENUM\\BthHFEnum\\8&abc&0&1\n\n;(Baseus Bowie H1s)") == \
        "Hands-Free (Baseus Bowie H1s)"
    assert vb._pretty_mic_name("  Jabra  Speak 710  ") == "Jabra Speak 710"
    assert vb._pretty_mic_name("Микрофон (Realtek High Definition Audio)") == \
        "Микрофон (Realtek High Definition Audio)"


def test_mic_model_matches_pretty_name_back_to_raw_endpoint():
    # a saved ini value may be the pretty "Hands-Free (...)" — the model string
    # is what maps it back to the raw WDM-KS endpoint
    assert vb._mic_model("Hands-Free (Baseus Bowie H1s)") == "baseus bowie h1s"
    assert vb._mic_model("BTHHFENUM\\BthHFEnum\\8&abc&0&1 ;(Baseus Bowie H1s)") == "baseus bowie h1s"
    assert vb._mic_model("Микрофон (Realtek High Definition Audio)") == "realtek high definition audio"
    assert vb._mic_model("Jabra Speak 710") == "jabra speak 710"  # no parens -> whole name
    assert vb._mic_model("") == ""


def test_hotkey_helpers():
    # Tk keysym -> keyboard-library key name
    assert vb._keysym_to_name("F9") == "f9"
    assert vb._keysym_to_name("F12") == "f12"
    assert vb._keysym_to_name("a") == "a"
    assert vb._keysym_to_name("Pause") == "pause"
    assert vb._keysym_to_name("Control_L") is None   # a modifier is not the key
    assert vb._keysym_to_name("№") is None           # unsupported
    # combos come out in canonical modifier order
    assert vb._combo_str({"shift", "ctrl"}, "f9") == "ctrl+shift+f9"
    assert vb._combo_str({"alt", "ctrl"}, "f10") == "ctrl+alt+f10"
    assert vb._combo_str(set(), "f9") == "f9"


def test_lite_forces_gigaam_and_rejects_non_wav():
    # the Lite bundle carries no faster-whisper: whatever the ini says, GigaAM;
    # and there is no PyAV decoder, so only .wav files can be read
    saved = vb.LITE
    try:
        vb.LITE = True
        assert vb.resolve_engine("cuda") == "gigaam"
        try:
            vb.load_audio("x.mp3")
            assert False, "Lite must refuse a non-wav file"
        except RuntimeError as e:
            assert "Lite" in str(e)
        vb.LITE = False
        assert vb.resolve_engine("cuda") == "whisper"   # full build unchanged
    finally:
        vb.LITE = saved


def test_clipboard_rich_sets_locale_and_html():
    """The Word/Outlook fix: CF_LOCALE (16) carries the language, 'HTML Format' pins lang=,
    and the plain setter adds the locale without any HTML."""
    if sys.platform != "win32":
        print("  (skipped: win32 only)")
        return
    import ctypes
    from ctypes import wintypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetClipboardData.restype = wintypes.HANDLE
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]

    def formats():
        out, f = [], u32.EnumClipboardFormats(0)
        while f:
            buf = ctypes.create_unicode_buffer(64)
            u32.GetClipboardFormatNameW(f, buf, 64)
            out.append((f, buf.value))
            f = u32.EnumClipboardFormats(f)
        return out

    def locale_value():
        if not vb._open_clipboard(u32):
            return None
        try:
            fmts = formats()
            h = u32.GetClipboardData(16)
            if not h:
                return None
            ptr = k32.GlobalLock(wintypes.HGLOBAL(h))
            try:
                return ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD))[0]
            finally:
                k32.GlobalUnlock(wintypes.HGLOBAL(h))
        finally:
            u32.CloseClipboard()

    saved = vb.clipboard_get_text()
    try:
        assert vb.clipboard_set_rich("Проверка буфера", 0x0419, "auto")
        assert vb._open_clipboard(u32)
        fmts = formats()
        u32.CloseClipboard()
        ids = {i for i, _ in fmts}
        names = {n for _, n in fmts}
        assert 13 in ids, "CF_UNICODETEXT missing"
        assert 16 in ids, "CF_LOCALE missing"
        assert "HTML Format" in names
        assert locale_value() == 0x0419
        assert vb.clipboard_get_text() == "Проверка буфера"
        # plain text + locale only — no HTML fragment this time
        assert vb.clipboard_set_text("Только текст", 0x0409)
        assert vb._open_clipboard(u32)
        names = {n for _, n in formats()}
        u32.CloseClipboard()
        assert "HTML Format" not in names
        assert locale_value() == 0x0409
        assert vb.clipboard_get_text() == "Только текст"
        # format=text: the rich setter declines, paste_text() then falls back to plain
        assert vb.clipboard_set_rich("x", 0x0419, "text") is False
    finally:
        if saved is not None:
            vb.clipboard_set_text(saved)


def test_tray_menu_contract_lite_vs_full():
    """`--menu-dump` runs the REAL build_menu() per variant: what is in the tray, what is
    not, and how the beep submenu is wired (master checkbox drives the two toggles)."""
    import json
    import os
    import tempfile
    dump = os.path.join(tempfile.gettempdir(), "voicebutton-menu.json")
    saved = (vb.LITE, vb.LOG_FILE, vb.UI_LANGUAGE, vb._UI, vb.ENGINE, vb.DEVICE, sys.argv)
    try:
        vb.LOG_FILE = os.path.join(tempfile.gettempdir(), "voicebutton-test-menu.log")
        vb.UI_LANGUAGE, vb._UI = "ru", "ru"
        vb.ENGINE, vb.DEVICE = "gigaam", "cpu"        # the CPU build's defaults: fast to load

        def run(lite):
            if os.path.exists(dump):
                os.remove(dump)
            vb.LITE = lite
            sys.argv = ["voicebutton.py", "--menu-dump"]
            vb.main()
            with open(dump, encoding="utf-8") as f:
                return json.load(f)

        lite = run(True)
        assert lite["lite"] is True
        t = [n["text"] for n in lite["items"]]
        assert "VoiceButton Lite" in t
        for present in ("Микрофон", "Сигналы", "Открыть настройки (voicebutton.ini)", "Канал автора", "Выход"):
            assert present in t, present
        for absent in ("История", "Движок", "Модель", "Распознать файл…", "Записать встречу",
                       "Записать онлайн-встречу", "Справка", "Язык", "Горячие клавиши…",
                       "О программе…", "Запускать с Windows", "Перезапустить",
                       "Открыть папку с журналом"):
            assert absent not in t, absent
        master, start, stop = next(n for n in lite["items"] if n["text"] == "Сигналы")["items"]
        assert master["text"] == "Общий сигнал" and master["enabled"]
        assert (start["enabled"], stop["enabled"]) == (master["checked"], master["checked"])

        full = run(False)
        assert full["lite"] is False
        t = [n["text"] for n in full["items"]]
        assert any(x.startswith("VoiceButton") and "Lite" not in x for x in t)
        for present in ("Микрофон", "Распознать файл…", "Записать встречу", "Записать онлайн-встречу",
                        "Справка", "Язык", "Горячие клавиши…", "О программе…", "Канал автора",
                        "Запускать с Windows", "Движок", "Выход"):
            assert present in t, present
    finally:
        vb.LITE, vb.LOG_FILE, vb.UI_LANGUAGE, vb._UI, vb.ENGINE, vb.DEVICE, sys.argv = saved


def test_ui_language_default_russian_windows_only():
    # R6: a German/Chinese/etc. Windows must not get a Russian menu
    saved = (vb.UI_LANGUAGE, vb._system_ui_is_russian, vb._system_ui_is_english)
    try:
        vb.UI_LANGUAGE = "auto"
        vb._system_ui_is_russian = lambda: True
        vb._system_ui_is_english = lambda: False
        assert vb.resolve_ui_language() == "ru"
        vb._system_ui_is_russian = lambda: False
        vb._system_ui_is_english = lambda: False      # e.g. German Windows
        assert vb.resolve_ui_language() == "en"
        vb._system_ui_is_english = lambda: True
        assert vb.resolve_ui_language() == "en"
    finally:
        vb.UI_LANGUAGE, vb._system_ui_is_russian, vb._system_ui_is_english = saved


def test_meeting_dir_falls_back_when_windows_blocks_documents():
    # R5: Controlled Folder Access refuses writes to Documents -> %LOCALAPPDATA% fallback
    import tempfile
    saved = (vb.MEETING_DIR, vb.MEETING_DIR_FALLBACK)
    try:
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td) / "not-a-dir"
            blocker.write_text("x", encoding="utf-8")
            vb.MEETING_DIR = str(blocker / "Meetings")     # parent is a file: mkdir must fail
            vb.MEETING_DIR_FALLBACK = None
            got = vb._meeting_dir()
            assert got == vb.MEETING_DIR_FALLBACK and got != vb.MEETING_DIR
            assert Path(got).is_dir()
            assert vb._meeting_dir() == got                # cached, no second probe
        with tempfile.TemporaryDirectory() as td:
            vb.MEETING_DIR = str(Path(td) / "Meetings")
            vb.MEETING_DIR_FALLBACK = None
            assert vb._meeting_dir() == vb.MEETING_DIR     # writable folder used as-is
            assert not (Path(vb.MEETING_DIR) / ".vb-write-test").exists()   # probe cleaned up
    finally:
        vb.MEETING_DIR, vb.MEETING_DIR_FALLBACK = saved


def test_whisper_cuda_failure_falls_back_to_cpu():
    # R4: an old NVIDIA driver / CUDA init failure must not kill the app
    import faster_whisper
    saved_model = faster_whisper.WhisperModel
    saved = (vb.ENGINE, vb.DEVICE, vb.MODEL_SIZE)
    calls = []

    class FakeModel:
        def __init__(self, size, **kw):
            calls.append(kw.get("device"))
            if kw.get("device") == "cuda":
                raise RuntimeError("CUDA driver too old (simulated)")
            self.device = kw.get("device")

    try:
        faster_whisper.WhisperModel = FakeModel
        vb.ENGINE, vb.DEVICE, vb.MODEL_SIZE = "whisper", "cuda", "tiny"
        eng, device = vb._build_engine()
        assert device == "cpu"
        assert calls == ["cuda", "cpu"]
        assert eng.model.device == "cpu"
    finally:
        faster_whisper.WhisperModel = saved_model
        vb.ENGINE, vb.DEVICE, vb.MODEL_SIZE = saved


def test_startup_setup_makes_tray_icon_visible():
    """pystray: with a custom setup callback the icon stays invisible unless the
    callback sets icon.visible = True (the default setup only does that). A startup
    balloon was added in v1.7.1 and the tray icon silently vanished from the tray.

    Lives ABOVE the ``__main__`` runner on purpose: the runner iterates ``globals()``
    and then calls ``sys.exit``, so a test defined below it never runs (the first
    copy of this test shipped dead that way)."""
    import inspect
    src = inspect.getsource(vb.main)
    i = src.index("def _startup_notice")
    body = src[i:i + 700]
    assert "icon.visible = True" in body.split("try:")[0]


def test_all_tk_window_helpers_collect_their_garbage_in_thread():
    """Every function that creates its own tk.Tk() must be wrapped in _tk_cleanup:
    a Tcl interpreter freed by cyclic GC from ANOTHER thread aborts the process
    (Tcl_AsyncDelete: async handler deleted by the wrong thread, CPython gh-83274;
    on Windows: 0x80000003 in tcl86t.dll, «Записать встречу» / «Распознать файл…»)."""
    for name in ("_run_with_progress", "show_text_window", "_transcribe_window",
                 "show_hotkey_dialog", "show_model_chooser", "show_error_dialog",
                 "show_info_dialog", "show_loading_window", "download_gigaam_with_ui"):
        assert hasattr(getattr(vb, name), "__wrapped__"), name


def test_tk_cleanup_collects_after_the_window_function_returns():
    calls = []
    orig = vb.gc.collect

    def fake():
        calls.append(1)
        return orig()

    @vb._tk_cleanup
    def win():
        return 42

    vb.gc.collect = fake
    try:
        assert win() == 42
    finally:
        vb.gc.collect = orig
    assert calls == [1]



def test_free_output_path_never_clobbers():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        t = d / "meeting.txt"
        assert vb._free_output_path(t) == t
        t.write_text("старое", encoding="utf-8")
        f2 = vb._free_output_path(t)
        assert f2 == d / "meeting (2).txt"
        f2.write_text("x", encoding="utf-8")
        assert vb._free_output_path(t) == d / "meeting (3).txt"
        vb._write_text_atomic(t, "новое")
        assert t.read_text(encoding="utf-8") == "новое"
        assert not (d / "meeting.txt.tmp").exists()


def test_gigaam_transcribe_splits_long_spans():
    # F10 continuous speech (>28 s to the model in one pass = ~14 GB at 300 s)
    # must be hard-split like transcribe_long does.
    orig = vb.speech_spans
    lens = []

    class _FakeResult:
        tokens, timestamps, end_timestamps, text = [], [], [], ""

    class _FakeModelTs:
        def recognize(self, a, sample_rate=None):
            lens.append(len(a))
            return _FakeResult()

    eng = vb.GigaAMEngine.__new__(vb.GigaAMEngine)
    eng.model_ts = _FakeModelTs()
    try:
        vb.speech_spans = lambda a, min_silence_ms=3000: [(0, len(a))]
        eng.transcribe(np.zeros(vb.SAMPLE_RATE * 60, dtype=np.float32))
    finally:
        vb.speech_spans = orig
    cap = vb.SAMPLE_RATE * 28 + 1
    assert all(l <= cap for l in lens), lens
    assert len(lens) >= 3, lens


def test_progress_window_close_does_not_abandon_work():
    import inspect
    src = inspect.getsource(vb._run_with_progress)
    assert "WM_DELETE_WINDOW" in src and "withdraw" in src


def test_get_vram_mb_is_cached():
    calls = []
    orig_run, orig_at = vb.subprocess.run, dict(vb._VRAM_CACHE)

    class _R:
        returncode = 0
        stdout = "6144\n"

    def fake_run(*a, **k):
        calls.append(1)
        return _R()

    vb.subprocess.run = fake_run
    vb._VRAM_CACHE.update(at=0.0, mb=None)
    try:
        v1 = vb.get_vram_mb()
        v2 = vb.get_vram_mb()
        v3 = vb.get_vram_mb(force=True)
    finally:
        vb.subprocess.run = orig_run
        vb._VRAM_CACHE.update(orig_at)
    assert v1 == v2 == v3 == 6144
    assert len(calls) == 2  # cached + forced


def test_open_input_stream_closes_stream_when_start_fails():
    import sys
    import types
    closed = []

    class _S:
        samplerate = 16000

        def start(self):
            raise RuntimeError("boom")

        def close(self):
            closed.append(1)

    fake = types.ModuleType("sounddevice")
    fake.InputStream = lambda **kw: _S()
    fake.query_devices = lambda *a, **k: {"max_input_channels": 1, "default_samplerate": 16000}
    orig = sys.modules.get("sounddevice")
    sys.modules["sounddevice"] = fake
    try:
        try:
            vb.open_input_stream(None, lambda *a: None)
            assert False, "expected RuntimeError"
        except RuntimeError:
            pass
    finally:
        if orig is not None:
            sys.modules["sounddevice"] = orig
        else:
            sys.modules.pop("sounddevice", None)
    assert closed, "the created-but-not-started stream must be closed"


def test_config_file_handles_percent_and_zero_history_size():
    import tempfile
    saved = {k: getattr(vb, k) for k in ("CONFIG_FILE", "HISTORY_SIZE", "MEETING_DIR")}
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "voicebutton.ini"
        p.write_text("[meetings]\ndir = %USERPROFILE%\\Documents\\VB-meet\n"
                     "[hotkeys]\nhistory_size = 0\n", encoding="utf-8")
        vb.CONFIG_FILE = p
        try:
            vb._load_config_file()          # %USERPROFILE% must not raise
            assert vb.HISTORY_SIZE == 1     # 0 would grow the history without a bound
            assert vb.MEETING_DIR.endswith("VB-meet")
        finally:
            vb.CONFIG_FILE = saved["CONFIG_FILE"]
            vb.HISTORY_SIZE = saved["HISTORY_SIZE"]
            vb.MEETING_DIR = saved["MEETING_DIR"]


def test_config_file_bad_value_keeps_defaults():
    import tempfile
    saved = vb.CONFIG_FILE
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "voicebutton.ini"
        p.write_text("[model]\nbeam = abc\n", encoding="utf-8")
        vb.CONFIG_FILE = p
        try:
            vb._load_config_file()   # must log and continue, never kill the import
        finally:
            vb.CONFIG_FILE = saved


def test_transcribe_jobs_own_their_audio():
    import inspect
    src = inspect.getsource(vb.main)
    assert 'def _transcribe_worker(frames, rate):' in src
    assert 'frames = recording["frames"]' in src
    assert '_transcribe_q.put((frames, rate))' in src
    assert 'def _transcribe_pump' in src


def test_clipboard_snapshot_restores_all_formats():
    if sys.platform != "win32":
        print("  (skipped: win32 only)")
        return
    orig = vb.clipboard_snapshot()
    try:
        assert vb.clipboard_set_rich("Буфер-тест", 0x0419, "auto")
        snap = vb.clipboard_snapshot()
        assert snap is not None
        data, _skipped = snap
        assert 13 in data and 16 in data          # CF_UNICODETEXT + CF_LOCALE
        assert vb.clipboard_set_text("другое")
        assert vb.clipboard_get_text() == "другое"
        assert vb.clipboard_restore_snapshot(snap)
        assert vb.clipboard_get_text() == "Буфер-тест"
    finally:
        if orig is not None:
            vb.clipboard_restore_snapshot(orig)


def test_clipboard_seq_changes_on_set():
    if sys.platform != "win32":
        print("  (skipped: win32 only)")
        return
    saved = vb.clipboard_snapshot()
    try:
        s0 = vb.clipboard_seq()
        assert vb.clipboard_set_text("seq-test")
        s1 = vb.clipboard_seq()
        assert s1 != s0
    finally:
        if saved is not None:
            vb.clipboard_restore_snapshot(saved)


def test_clipboard_owner_hwnd_exists():
    if sys.platform != "win32":
        print("  (skipped: win32 only)")
        return
    assert vb._clipboard_owner_hwnd()


def test_paste_goes_through_one_serialized_worker():
    import inspect
    src = inspect.getsource(vb.main)
    assert "paste_q = queue.Queue()" in src
    assert "def _paste_worker" in src
    assert "def _do_paste" in src
    assert "clipboard_seq()" in src


def test_meeting_and_online_wav_written_off_the_callback():
    import inspect
    src = inspect.getsource(vb.main)
    assert 'def _meeting_writer(q, wf):' in src
    assert 'meeting["q"].put_nowait(' in src
    assert 'def _pump(q, wf, rate):' in src
    assert 'q.put_nowait((int((time.monotonic() - t0) * rate), frame_count,' in src
    # the callback must not touch the wave file any more
    cb = src[src.index("def audio_callback"):src.index("def audio_callback") + 1600]
    assert ".writeframes(" not in cb


def test_open_new_wav_never_overwrites():
    import tempfile
    import wave
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "meeting.wav"
        wf, fh = vb._open_new_wav(str(p))
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 10)
        wf.close()
        fh.close()
        with wave.open(str(p), "rb") as w:
            assert w.getnframes() == 10
        try:
            vb._open_new_wav(str(p))
            assert False, "expected FileExistsError"
        except FileExistsError:
            pass


def test_hotkey_repeat_guard_and_combo_names():
    import inspect
    assert "_norm_mod" in inspect.getsource(vb.bind_combo_hotkey)
    msrc = inspect.getsource(vb.main)
    assert "once=True" in msrc
    assert "_open_new_wav(" in msrc


def test_capture_controller_owns_transitions():
    import inspect
    src = inspect.getsource(vb.main)
    assert 'ctl = {"state": "IDLE", "shutting": False}' in src
    assert 'ctl_q.put("ptt_down")' in src
    assert 'def _ctl_worker' in src
    assert 'capture-controller' in src
    assert 'if ctl["shutting"]:' in src
    # hotkey handlers must only enqueue — they never call the capture functions
    h = src[src.index("def on_press"):src.index("def _history_paste")]
    for fn in ("ensure_stream", "start_recording", "stop_and_transcribe", "start_meeting"):
        assert fn not in h, fn


def test_wait_for_parent_exit_noop_without_env():
    import os
    import time
    saved = os.environ.pop("VOICEBUTTON_PARENT_PID", None)
    try:
        t0 = time.monotonic()
        vb._wait_for_parent_exit(timeout_s=1.0)
        assert time.monotonic() - t0 < 0.5
    finally:
        if saved is not None:
            os.environ["VOICEBUTTON_PARENT_PID"] = saved


def test_exit_drains_queues_and_blocks_new_commands():
    import inspect
    src = inspect.getsource(vb.main)
    assert 'ctl["shutting"] = True' in src
    assert "def _drain_queues" in src
    assert "_drain_queues(3.0)" in src
    assert 'env["VOICEBUTTON_PARENT_PID"] = str(os.getpid())' in src


def test_warm_engine_falls_back_to_cpu_when_warmup_fails():
    calls = []

    class Eng:
        def __init__(self, dev):
            self.dev = dev
            self.warmed = False

        def warmup(self):
            if self.dev == "cuda":
                raise RuntimeError("cuBLAS init failed")
            self.warmed = True

    def load(kind, device, ct):
        calls.append((kind, device))
        return Eng(device), device

    eng, dev = vb.warm_engine_with_fallback("whisper", "cuda", "int8_float16", load)
    assert dev == "cpu" and eng.warmed
    assert calls == [("whisper", "cuda"), ("whisper", "cpu")]


def test_warm_engine_raises_when_cpu_warmup_fails():
    class Bad:
        def warmup(self):
            raise RuntimeError("boom")

    def load(kind, device, ct):
        return Bad(), device

    try:
        vb.warm_engine_with_fallback("gigaam", "cpu", "int8", load)
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_cpu_build_ignores_device_cuda():
    saved_dev, saved_cpu = vb.DEVICE, vb.CPU_BUILD
    try:
        vb.CPU_BUILD = True
        vb.DEVICE = "cuda"
        assert vb.resolve_device() == "cpu"
    finally:
        vb.DEVICE, vb.CPU_BUILD = saved_dev, saved_cpu


def test_requirements_lock_pins_runtime_deps():
    root = Path(__file__).resolve().parent.parent
    lock = (root / "requirements.lock").read_text(encoding="utf-8").lower()
    for pkg in ("faster-whisper", "sounddevice", "keyboard", "pystray", "pyautogui",
                "pyperclip", "pillow", "onnx-asr", "onnxruntime", "pyaudiowpatch",
                "pyinstaller", "av==", "ctranslate2"):
        assert pkg in lock, pkg


def test_match_terms_whole_word_no_nesting():
    import sys as _sys
    scripts = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts) not in _sys.path:
        _sys.path.insert(0, str(scripts))
    from bench_quality import match_terms
    assert match_terms(["САК", "САКВ"], "по САКВ") == ["САКВ"]
    assert match_terms(["Метран", "ПГ Метран"], "в ПГ Метран") == ["ПГ Метран"]
    assert match_terms(["ТЭО", "САКВ", "ТФВС"], "ТЭО по САКВ, затем ТФВС") == ["ТЭО", "САКВ", "ТФВС"]
    assert match_terms(["ТЭО"], "ТЭОшка") == []


def test_log_level_and_dictation_event_for_the_gate():
    import inspect
    src = inspect.getsource(vb)
    assert "%(levelname)s %(message)s" in src
    assert '"[event] dictation frames=' in src
    root = Path(__file__).resolve().parent.parent
    gate = (root / "scripts" / "release_gate.py").read_text(encoding="utf-8")
    assert "frames_ok" in gate and "dictation frames=" in gate


def test_dir_has_gigaam_size_and_manifest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / "config.json").write_text("{}")
        (p / "model.onnx").write_bytes(b"1234")
        assert vb._dir_has_gigaam(d, ["*.onnx"]) is True
        (p / "model.onnx").write_bytes(b"")           # truncated file, right name
        assert vb._dir_has_gigaam(d, ["*.onnx"]) is False
        (p / "model.onnx").write_bytes(b"1234")
        (p / "voicebutton-manifest.json").write_text('{"files": {"model.onnx": 99}}')
        assert vb._dir_has_gigaam(d, ["*.onnx"]) is False
        (p / "voicebutton-manifest.json").write_text('{"files": {"model.onnx": 4}}')
        assert vb._dir_has_gigaam(d, ["*.onnx"]) is True


def test_is_model_cached_honours_model_cache_dir():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        sub = Path(d) / "models--Systran--faster-whisper-tiny"
        (sub / "snapshots" / "x").mkdir(parents=True)
        (sub / "snapshots" / "x" / "model.bin").write_bytes(b"x")
        saved = vb.MODEL_CACHE_DIR
        try:
            vb.MODEL_CACHE_DIR = d
            assert vb.is_model_cached("tiny") is True
            assert vb.is_model_cached("no-such-size-xyz") is False
        finally:
            vb.MODEL_CACHE_DIR = saved


def test_gigaam_download_pins_revision_and_writes_manifest():
    import inspect
    src = inspect.getsource(vb._download_gigaam_files)
    assert "/tree/{rev}?recursive=true" in src
    assert "/resolve/{rev}/" in src
    assert "voicebutton-manifest.json" in src


def test_build_uses_generated_variant_module_not_source_edits():
    root = Path(__file__).resolve().parent.parent
    br = (root / "build_releases.py").read_text(encoding="utf-8")
    assert "voicebutton_buildcfg.py" in br
    assert "SRC.write_text" not in br
    src = (root / "voicebutton.py").read_text(encoding="utf-8")
    assert "import voicebutton_buildcfg" in src
    gate = (root / "scripts" / "release_gate.py").read_text(encoding="utf-8")
    assert "voicebutton_buildcfg.py" in gate


def test_buildcfg_module_overrides_variant_values():
    import subprocess
    import tempfile
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as d:
        # a tiny harness that imports voicebutton with a buildcfg next to it
        Path(d, "voicebutton_buildcfg.py").write_text(
            'MODEL_SIZE = "tiny"\nENGINE = "gigaam"\nLITE = True\nAPP_VERSION = "9.9.9-lite"\n',
            encoding="utf-8")
        script = Path(d, "probe.py")
        script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(root)!r})\n"
            f"sys.path.insert(0, {d!r})\n"
            "import voicebutton as vb\n"
            "print(vb.MODEL_SIZE, vb.ENGINE, vb.LITE, vb.APP_VERSION, vb.CPU_BUILD)\n",
            encoding="utf-8")
        out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                             timeout=180).stdout.strip().splitlines()[-1]
        assert out == "tiny gigaam True 9.9.9-lite True", out


def test_bundle_version_check_and_release_sha256():
    import sys as _sys
    import hashlib
    import tempfile
    root = Path(__file__).resolve().parent.parent
    vb_src = (root / "scripts" / "verify_bundle.py").read_text(encoding="utf-8")
    assert '"onnxruntime.dll"' in vb_src
    assert "_expected_ort_version" in vb_src
    rp_src = (root / "scripts" / "release_publish.py").read_text(encoding="utf-8")
    assert "sha256_file" in rp_src and "SHA256SUMS" in rp_src
    scripts = str(root / "scripts")
    if scripts not in _sys.path:
        _sys.path.insert(0, scripts)
    import release_publish as rp
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "a.bin"
        p.write_bytes(b"hello")
        assert rp.sha256_file(str(p)) == hashlib.sha256(b"hello").hexdigest()


def test_dedupe_overlap_and_split_span_overlap():
    assert vb._dedupe_overlap("раз два три", "три четыре пять") == "четыре пять"
    assert vb._dedupe_overlap("раз два", "три четыре") == "три четыре"
    assert vb._dedupe_overlap("", "x") == "x"
    rng = np.random.RandomState(0)
    audio = (rng.randn(vb.SAMPLE_RATE * 60) * 0.01).astype(np.float32)
    pieces = vb._split_span(audio, 0, len(audio), vb.SAMPLE_RATE * 28, overlap=vb.SPAN_OVERLAP)
    assert all(b - a <= vb.SAMPLE_RATE * 28 for a, b in pieces)
    assert all(pieces[i + 1][0] < pieces[i][1] for i in range(len(pieces) - 1))
    assert pieces[-1][1] == len(audio)


def test_transcribe_piece_prefers_ready():
    calls = []

    class Eng:
        kind = "whisper"

        def transcribe(self, a):
            calls.append("full")
            return "FULL"

        def transcribe_ready(self, a):
            calls.append("ready")
            return "READY"

    assert vb.transcribe_piece(Eng(), np.zeros(10, dtype=np.float32)) == "READY"
    assert calls == ["ready"]

    class Old:
        def transcribe(self, a):
            return "full"

    assert vb.transcribe_piece(Old(), np.zeros(10, dtype=np.float32)) == "full"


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
