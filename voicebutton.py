"""
VoiceButton — push-to-talk transcription via F9.

Hold F9 to record, release to transcribe and paste at cursor.
F10 toggles continuous mode — keeps recording until F10 pressed again.

Pastes result into active window at cursor position via Ctrl+V.
Runs as system tray icon (no console window).

Settings can be overridden per machine via voicebutton.ini next to
the script (or next to the exe) — see voicebutton.ini.example.
"""

import sys
import os
import json
import time
import subprocess
import threading
import logging
import tempfile
from pathlib import Path
import numpy as np

# ── Config ──────────────────────────────────────────────
GIGAAM_MODEL = "gigaam-v4-e2e-rnnt"  # onnx-asr model: Russian + English, punctuation built in
GIGAAM_QUANT = "int8"       # int8 (~255 MB)
SAMPLE_RATE = 16000         # GigaAM expects 16 kHz
MIC_DEVICE = None           # None = system default input (works on ANY machine), or substring match e.g. "Jabra"
LANGUAGE = "ru"             # "ru" = force Russian, "auto" = detect
HOTKEY = "f9"               # push-to-talk key (hold to record)
CONTINUOUS_HOTKEY = "f10"   # continuous mode toggle (press once)
HISTORY_KEY = "f8"          # paste from history (repeated presses go further back)
HISTORY_SIZE = 10           # recent dictations kept in memory
FILE_HOTKEY = "f11"         # record transcription to a file (transcribations\transc_*.tsc)
SOUND_FEEDBACK = True       # master switch: any beep at all
BEEP_START = True           # beep when recording starts   (local option)
BEEP_STOP = True            # beep when recording stops    (local option)
OVERLAY_ENABLED = True      # mic level bar overlay while recording
PASTE_LOCALE = "auto"       # CF_LOCALE of the pasted text: auto = from LANGUAGE | off | ru | en | ...
PASTE_FORMAT = "auto"       # auto = CF_HTML + text (language + zero letter-spacing) | text = plain text
KEEP_OPEN_S = 0.0           # seconds to keep the mic stream open after a dictation (0 = close at once)

# Domain terms the recognizer tends to mangle (company names, jargon).
# The canonical spelling is restored after transcription.
VOCABULARY = ["Метраникс", "Метран", "ПГ Метран", "КМ", "ЧЗ", "ЧЦЗ", "ТЭО", "ТФВС", "САКВ", "САК", "ФИО", "артикул"]

# Known mishearings of domain terms, repaired after GigaAM transcription.
# Keys are lowercase; extend via ini [prompt] fix = wrong=Right, ...
TERM_FIXES = {
    "скв": "САКВ", "сакаве": "САКВ",
    "тфлс": "ТФВС", "тфс": "ТФВС",
    "метроникс": "Метраникс", "посаг": "САКВ",
    "эксел": "Excel", "пиф": "PDF",
}

LOG_FILE = os.path.join(tempfile.gettempdir(), "voicebutton.log")
LOG_MAX_BYTES = 1_048_576  # 1 MB per file
LOG_BACKUP_COUNT = 3       # keep last 3 rotated files (4 MB total max)

# Where to store downloaded models. None = default cache (~/.cache/voicebutton).
MODEL_CACHE_DIR = None
# ────────────────────────────────────────────────────────

# Logging (file-based since no console in tray mode).
# Rotating handler prevents log from filling up disk.
log = logging.getLogger("voicebutton")
log.setLevel(logging.INFO)
if LOG_FILE:
    from logging.handlers import RotatingFileHandler
    fh = RotatingFileHandler(
        LOG_FILE,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(fh)

# ── External config file (voicebutton.ini) ───────────────
# Optional per-machine overrides, so repo code and installed copies never
# diverge (mic, hotkeys, terms, cache dir) — same code, different ini.
# See voicebutton.ini.example.
CONFIG_FILE = Path(
    sys.executable if getattr(sys, "frozen", False) else __file__
).with_suffix(".ini")


def _load_config_file():
    global LANGUAGE, MIC_DEVICE, GIGAAM_MODEL, TERM_FIXES
    global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, HISTORY_SIZE, FILE_HOTKEY
    global VOCABULARY, MODEL_CACHE_DIR
    global SOUND_FEEDBACK, OVERLAY_ENABLED, BEEP_START, BEEP_STOP
    global PASTE_LOCALE, PASTE_FORMAT, KEEP_OPEN_S

    import configparser
    parser = configparser.ConfigParser()
    if not CONFIG_FILE.exists():
        return
    if not parser.read(CONFIG_FILE, encoding="utf-8"):
        log.warning(f"Config file unreadable: {CONFIG_FILE}")
        return
    log.info(f"Config loaded: {CONFIG_FILE}")

    GIGAAM_MODEL = parser.get("model", "gigaam", fallback=GIGAAM_MODEL).strip() or GIGAAM_MODEL
    _lang = parser.get("model", "language", fallback=LANGUAGE).strip().lower()
    LANGUAGE = None if _lang in ("", "auto") else _lang

    _mic = parser.get("audio", "mic", fallback="").strip()
    MIC_DEVICE = _mic if _mic else None
    try:
        KEEP_OPEN_S = max(0.0, parser.getfloat("audio", "keep_open", fallback=KEEP_OPEN_S))
    except ValueError:
        log.warning(f"Config [audio] keep_open is not a number in {CONFIG_FILE} — ignored")

    HOTKEY = parser.get("hotkeys", "ptt", fallback=HOTKEY).strip().lower()
    CONTINUOUS_HOTKEY = parser.get("hotkeys", "continuous", fallback=CONTINUOUS_HOTKEY).strip().lower()
    HISTORY_KEY = parser.get("hotkeys", "history", fallback=HISTORY_KEY).strip().lower()
    FILE_HOTKEY = parser.get("hotkeys", "file", fallback=FILE_HOTKEY).strip().lower()
    HISTORY_SIZE = parser.getint("hotkeys", "history_size", fallback=HISTORY_SIZE)

    SOUND_FEEDBACK = parser.getboolean("feedback", "sound", fallback=SOUND_FEEDBACK)
    # Per-beep switches: default to the master value, so old ini files keep working.
    BEEP_START = parser.getboolean("feedback", "beep_start", fallback=SOUND_FEEDBACK)
    BEEP_STOP = parser.getboolean("feedback", "beep_stop", fallback=SOUND_FEEDBACK)
    OVERLAY_ENABLED = parser.getboolean("feedback", "overlay", fallback=OVERLAY_ENABLED)

    PASTE_LOCALE = parser.get("paste", "locale", fallback=PASTE_LOCALE).strip().lower()
    PASTE_FORMAT = parser.get("paste", "format", fallback=PASTE_FORMAT).strip().lower()

    _terms = parser.get("prompt", "terms", fallback="").strip()
    if _terms:
        VOCABULARY = [t.strip() for t in _terms.split(",") if t.strip()]
    _fix = parser.get("prompt", "fix", fallback="").strip()
    if _fix:
        TERM_FIXES = {**TERM_FIXES, **parse_term_fixes(_fix)}

    _cache = parser.get("model", "cache_dir", fallback="").strip()
    if _cache:
        # a relative cache_dir is relative to the ini/exe folder, so the whole
        # folder (exe + ini + model\) can be moved or handed to another PC
        if not os.path.isabs(_cache):
            _cache = os.path.normpath(os.path.join(str(CONFIG_FILE.parent), _cache))
        MODEL_CACHE_DIR = _cache


# ── Domain term repair (GigaAM engine) ──────────────────

def _norm_word(word):
    return word.strip().lower().replace("ё", "е")


def parse_term_fixes(spec):
    """'скв=САКВ, тфлс=ТФВС' -> {'скв': 'САКВ', 'тфлс': 'ТФВС'} (ini [prompt] fix)."""
    fixes = {}
    for part in spec.replace(";", ",").split(","):
        wrong, sep, right = part.strip().partition("=")
        if sep and wrong.strip() and right.strip():
            fixes[_norm_word(wrong)] = right.strip()
        elif part.strip():
            log.warning(f"Term fix ignored (expected 'misheard=correct'): {part.strip()}")
    return fixes


import re as _re

_WORD_SPLIT = _re.compile(r"([а-яёА-ЯЁa-zA-Z0-9]+)")


def apply_term_fixes(text):
    """Restore domain terms in a transcription (exact matches only, no fuzzy)."""
    if not text:
        return text
    for term in VOCABULARY:
        if " " in term.strip():
            text = _re.sub(r"(?<!\w)" + _re.escape(term.strip()) + r"(?!\w)",
                           lambda _match, canon=term: canon, text, flags=_re.IGNORECASE)
    canon = {_norm_word(t): t for t in VOCABULARY if " " not in t.strip()}
    return "".join(TERM_FIXES.get(_norm_word(tok)) or canon.get(_norm_word(tok)) or tok
                   for tok in _WORD_SPLIT.split(text) if tok)


# ── Speech segmentation for GigaAM (Silero VAD via onnxruntime) ──
# GigaAM invents words on pure silence (7 s of room noise -> "Спасибо."), so
# silence never reaches the model. The VAD is Silero v6 (MIT, snakers4/silero-vad)
# — the same silero_vad_v6.onnx that used to come inside faster-whisper — run
# directly in our existing onnxruntime stack. Only pauses >= 3 s split: GigaAM
# keeps a whole thought in context and rides out thinking pauses.

_VAD_SESSION = None


def _vad_model_path():
    """assets/silero_vad_v6.onnx: bundled dir when frozen (onefile extracts to
    sys._MEIPASS, onedir keeps it in _internal), repo folder otherwise."""
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent
    return Path(base) / "assets" / "silero_vad_v6.onnx"


def _vad_session():
    """Lazy onnxruntime session for the 1.2 MB Silero VAD model in assets/."""
    global _VAD_SESSION
    if _VAD_SESSION is None:
        import onnxruntime
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.log_severity_level = 4
        _VAD_SESSION = onnxruntime.InferenceSession(
            str(_vad_model_path()), providers=["CPUExecutionProvider"], sess_options=opts)
    return _VAD_SESSION


def _vad_probs(audio, num_samples=512, context_size=64):
    """Speech probability per 512-sample window (Silero VAD v6 graph)."""
    session = _vad_session()
    padded = np.pad(np.asarray(audio, dtype=np.float32),
                    (0, num_samples - audio.shape[0] % num_samples))
    batched = padded.reshape(-1, num_samples)
    context = batched[..., -context_size:].copy()
    context[-1] = 0
    context = np.roll(context, 1, 0)
    batched = np.concatenate([context, batched], 1).reshape(-1, num_samples + context_size)
    h = np.zeros((1, 1, 128), dtype=np.float32)
    c = np.zeros((1, 1, 128), dtype=np.float32)
    out = []
    for i in range(0, batched.shape[0], 10000):
        probs, h, c = session.run(None, {"input": batched[i:i + 10000], "h": h, "c": c})
        out.append(probs)
    return np.concatenate(out, axis=0)


def speech_spans(audio, min_silence_ms=3000, threshold=0.5,
                 min_speech_ms=300, speech_pad_ms=150):
    """Speech spans [(start, end), ...] in samples (Silero VAD, window 512)."""
    audio = np.asarray(audio, dtype=np.float32).flatten()
    if audio.size == 0:
        return []
    window = 512
    probs = _vad_probs(audio)
    neg_threshold = max(threshold - 0.15, 0.01)
    min_speech = SAMPLE_RATE * min_speech_ms / 1000
    pad = SAMPLE_RATE * speech_pad_ms / 1000
    min_silence = SAMPLE_RATE * min_silence_ms / 1000
    length = len(audio)
    triggered = False
    speeches, cur = [], {}
    temp_end = 0
    for i, p in enumerate(probs):
        if p >= threshold and temp_end:
            temp_end = 0
        if p >= threshold and not triggered:
            triggered = True
            cur["start"] = window * i
            continue
        if p < neg_threshold and triggered:
            if not temp_end:
                temp_end = window * i
            if window * i - temp_end < min_silence:
                continue
            cur["end"] = temp_end
            if cur["end"] - cur["start"] > min_speech:
                speeches.append(cur)
            cur = {}
            temp_end = 0
            triggered = False
            continue
    if cur and length - cur["start"] > min_speech:
        cur["end"] = length
        speeches.append(cur)
    for i, sp in enumerate(speeches):
        if i == 0:
            sp["start"] = int(max(0, sp["start"] - pad))
        if i != len(speeches) - 1:
            silence = speeches[i + 1]["start"] - sp["end"]
            if silence < 2 * pad:
                sp["end"] += int(silence // 2)
                speeches[i + 1]["start"] = int(max(0, speeches[i + 1]["start"] - silence // 2))
            else:
                sp["end"] = int(min(length, sp["end"] + pad))
                speeches[i + 1]["start"] = int(max(0, speeches[i + 1]["start"] - pad))
        else:
            sp["end"] = int(min(length, sp["end"] + pad))
    return [(s["start"], s["end"]) for s in speeches]


def _join_utterances(parts):
    """Join utterances split at pauses; a sentence boundary gets a period."""
    if not parts:
        return ""
    text = parts[0]
    for part in parts[1:]:
        text += (" " if text[-1] in ".!?…" else ". ") + part
    return text


PAUSE_S = 1.0
_PUNCT_NEXT = ",.;:!?…"


def _capitalize_token(token):
    """' мы' -> ' Мы' (GigaAM tokens are char-level with a leading space)."""
    for i, ch in enumerate(token):
        if ch.isalpha():
            return token[:i] + ch.upper() + token[i + 1:]
    return token


def punctuate_pauses(result, min_pause_s=PAUSE_S):
    """Put sentence breaks where the speaker actually stopped (token timestamps)."""
    tokens, starts, ends = result.tokens, result.timestamps, result.end_timestamps
    text = result.text or ""
    if not tokens or not starts or not ends:
        return text.strip()
    out = []
    pending_cap = False
    for i, token in enumerate(tokens):
        if (i > 0 and starts[i] is not None and ends[i - 1] is not None
                and starts[i] - ends[i - 1] >= min_pause_s
                and "".join(out).rstrip()[-1:].isalnum()
                and token.lstrip()[:1] not in _PUNCT_NEXT):
            out.append(".")
            pending_cap = True
        if pending_cap:
            capitalized = _capitalize_token(token)
            pending_cap = not capitalized.strip()
            token = capitalized
        out.append(token)
    return "".join(out).strip()


# ── Recognition engine ──────────────────────────────────

class GigaAMEngine:
    """GigaAM via onnxruntime on CPU: Russian + English, punctuation built in."""

    def __init__(self, model):
        self.model = model
        self.model_ts = model.with_timestamps()  # same sessions, token timestamps

    def describe(self):
        return GIGAAM_MODEL.split("-e2e")[0].replace("gigaam", "GigaAM")

    def warmup(self):
        self.model.recognize(np.zeros(SAMPLE_RATE, dtype=np.float32), sample_rate=SAMPLE_RATE)

    def transcribe(self, audio):
        parts = [punctuate_pauses(self.model_ts.recognize(audio[s:e], sample_rate=SAMPLE_RATE))
                 for s, e in speech_spans(audio)]
        return apply_term_fixes(_join_utterances([p for p in parts if p]))


_load_config_file()


# ── Helper functions ─────────────────────────────────────


def resample_to(audio, src_rate, dst_rate=SAMPLE_RATE):
    """Resample mono float32 audio (no scipy in the venv).

    LOCAL (30.11): the built-in HD Audio mic refuses 16 kHz in every host API
    (MME error 11 / WASAPI "Invalid sample rate"), so we record at the device's
    native rate and band-limit down to 16 kHz here. FFT keeps the spectrum below
    the new Nyquist, which is what GigaAM expects.
    """
    if src_rate == dst_rate or len(audio) == 0:
        return audio
    audio = np.asarray(audio, dtype=np.float32).flatten()
    n_out = max(1, int(round(len(audio) * dst_rate / src_rate)))
    # Huge buffers: FFT would need too much RAM -> plain linear interp instead.
    if len(audio) > 4_000_000:
        idx = np.linspace(0, len(audio) - 1, n_out, dtype=np.float64)
        return np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    spec = np.fft.rfft(audio)
    spec = spec[: n_out // 2 + 1]
    out = np.fft.irfft(spec, n=n_out) * (n_out / len(audio))
    return out.astype(np.float32)


def open_input_stream(dev, callback):
    """Open a started 16 kHz mono float32 input stream on dev (None = system
    default). Returns (stream, sample_rate).

    Simple opener for the diagnostic scripts (mic_probe, bench_quality). The
    app itself uses ensure_stream() in main(), which ranks host-API endpoints
    and releases the mic between dictations. Fallbacks for odd devices:
    stereo-only (2 ch, mixed down by the caller), int16-only, native rate
    (resample with resample_to). Re-raises the last error when nothing opens.
    """
    import sounddevice as sd
    info = sd.query_devices(dev) if dev is not None else sd.query_devices(kind="input")
    max_ch = max(1, int(info.get("max_input_channels", 1) or 1))
    native = int(info.get("default_samplerate", SAMPLE_RATE) or SAMPLE_RATE)
    attempts, seen = [], set()
    for rate, ch, dtype in (
        (SAMPLE_RATE, 1, "float32"),
        (SAMPLE_RATE, min(2, max_ch), "float32"),
        (SAMPLE_RATE, 1, "int16"),
        (native, 1, "float32"),
        (native, min(2, max_ch), "float32"),
    ):
        if ch >= 1 and (rate, ch, dtype) not in seen:
            seen.add((rate, ch, dtype))
            attempts.append(dict(samplerate=rate, channels=ch, dtype=dtype))
    last_err = None
    for a in attempts:
        try:
            s = sd.InputStream(blocksize=int(a["samplerate"] * 0.1), device=dev,
                               callback=callback, **a)
            s.start()
            return s, int(s.samplerate)
        except Exception as e:
            last_err = e
    raise last_err or RuntimeError("no usable input format")


def _save_ini_setting(section, key, value):
    """Insert or replace a key in voicebutton.ini, preserving comments/format."""
    # a value must stay on one line: a WDM-KS hands-free name carries CRLF and
    # used to be written verbatim, corrupting the ini
    value = " ".join(str(value).split())
    try:
        lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines() if CONFIG_FILE.exists() else []
    except Exception:
        lines = []
    out, in_section, replaced = [], False, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_section and not replaced:
                out.append(f"{key} = {value}")
                replaced = True
            in_section = stripped.lower() == f"[{section}]"
            out.append(line)
            continue
        if (in_section and not replaced and "=" in line
                and not stripped.startswith("#")
                and stripped.replace(" ", "").lower().startswith(key + "=")):
            out.append(f"{key} = {value}")
            replaced = True
            continue
        out.append(line)
    if in_section and not replaced:
        out.append(f"{key} = {value}")
        replaced = True
    if not replaced:
        out.append("")
        out.append(f"[{section}]")
        out.append(f"{key} = {value}")
    CONFIG_FILE.write_text("\n".join(out).lstrip() + "\n", encoding="utf-8")
    log.info(f"Config saved: [{section}] {key} = {value} -> {CONFIG_FILE}")


# ── Hotkey remapping (tray → Hotkeys…) ───────────────────────────────────
# A hotkey is a single key ("f9") or a combo ("ctrl+shift+f9"). The picker
# dialog lets the user click a field and press the new key; the choice is
# saved to [hotkeys] of voicebutton.ini and the hooks are rebound live.
KEY_SPECIAL = {
    "Prior": "page up", "Next": "page down", "Pause": "pause", "Break": "pause",
    "Scroll_Lock": "scroll lock", "Caps_Lock": "caps lock", "Num_Lock": "num lock",
    "Insert": "insert", "Delete": "delete", "Home": "home", "End": "end",
    "Tab": "tab", "BackSpace": "backspace", "Return": "enter", "Escape": "esc",
    "space": "space", "Print": "print screen", "Menu": "apps",
}
KEY_MOD_KEYSYM = {"Control_L": "ctrl", "Control_R": "ctrl", "Shift_L": "shift", "Shift_R": "shift",
                  "Alt_L": "alt", "Alt_R": "alt", "Meta_L": "windows", "Meta_R": "windows",
                  "Super_L": "windows", "Super_R": "windows", "Win_L": "windows", "Win_R": "windows"}
MOD_ORDER = ("ctrl", "shift", "alt", "windows")


def _keysym_to_name(keysym):
    """Tk keysym → keyboard-library key name ('F9' → 'f9')."""
    if not keysym or keysym in KEY_MOD_KEYSYM:
        return None
    if keysym in KEY_SPECIAL:
        return KEY_SPECIAL[keysym]
    if len(keysym) >= 2 and keysym[0] == "F" and keysym[1:].isdigit():
        return keysym.lower()
    if len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return keysym.lower()
    return None


def _combo_str(mods, key):
    """Build 'ctrl+shift+f9' in canonical modifier order."""
    ordered = [m for m in MOD_ORDER if m in mods]
    return "+".join(ordered + [key])


def bind_combo_hotkey(name, on_down, on_up=None):
    """Bind a combo like ctrl+shift+f9 with our own hold tracking.

    keyboard.add_hotkey(trigger_on_release=True) does not fire on release for
    combos, so push-to-talk never stopped. Here: down = the main key pressed
    while all modifiers are held; up = the main key or any modifier released.
    """
    parts = [x.strip().lower() for x in name.split("+") if x.strip()]
    mods, key = parts[:-1], parts[-1]
    import keyboard as _kb
    st = {"down": False}

    def _press(e):
        if st["down"]:
            return
        try:
            if all(_kb.is_pressed(m) for m in mods):
                st["down"] = True
                on_down()
        except Exception:
            log.exception("combo press")

    def _release(e):
        if st["down"] and (getattr(e, "name", None) == key or getattr(e, "name", None) in mods):
            st["down"] = False
            if on_up:
                try:
                    on_up()
                except Exception:
                    log.exception("combo release")

    _kb.on_press_key(key, _press, suppress=False)
    for k in dict.fromkeys([key] + mods):
        _kb.on_release_key(k, _release, suppress=False)
    log.info(f"Hotkey combo: {name} (key={key}, mods={mods})")
    return st


def show_hotkey_dialog(current, selftest=None):
    """Pick the hotkeys: click a field, then press a key (Ctrl/Shift/Alt allowed).

    Returns {'ptt','continuous','history','file'} or None. One action = one key
    or a combo (e.g. ctrl+shift+f9).
    """
    import tkinter as tk

    rows = [("ptt", "Hold to talk"),
            ("continuous", "Continuous recording (toggle)"),
            ("history", "Paste from history"),
            ("file", "Record to a .tsc file (toggle)")]
    picked = dict(current)
    waiting = {"slot": None}
    held = set()
    result = {"value": None}

    root = tk.Tk()
    root.title("VoiceButton — hotkeys")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    tk.Label(root, text="Hotkeys", font=("Segoe UI", 12, "bold")).pack(pady=(14, 2))
    tk.Label(root, text="Click a field, then press a key — Ctrl, Shift or Alt may be held (Ctrl+Shift+F9).",
             font=("Segoe UI", 9), fg="gray").pack(pady=(0, 8))

    frame = tk.Frame(root)
    frame.pack(fill="x", padx=16)
    buttons = {}

    def refresh():
        for slot, _ in rows:
            if waiting["slot"] == slot:
                mods = [m for m in MOD_ORDER if m in held]
                txt = ("+".join(mods + ["..."]) if mods else "press a key...").upper()
            else:
                txt = picked[slot].upper()
            buttons[slot].config(text=txt)

    def start_capture(slot):
        waiting["slot"] = slot
        held.clear()
        refresh()
        root.focus_force()

    for slot, title in rows:
        row = tk.Frame(frame)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=title, width=30, anchor="w").pack(side="left")
        b = tk.Button(row, width=22, text=picked[slot].upper(),
                      command=lambda s=slot: start_capture(s))
        b.pack(side="left")
        buttons[slot] = b

    err = tk.Label(root, text="", fg="#b00020", font=("Segoe UI", 9))
    err.pack(pady=(6, 0))

    def on_key(event):
        if waiting["slot"] is None:
            return None
        ks = event.keysym
        if ks in KEY_MOD_KEYSYM:
            held.add(KEY_MOD_KEYSYM[ks])
            refresh()
            return "break"
        name = _keysym_to_name(ks)
        if not name:
            err.config(text="This key is not supported — use F1–F12, Pause, Insert, a letter...")
            return "break"
        combo = _combo_str(held, name)
        slot = waiting["slot"]
        if combo in {v for k, v in picked.items() if k != slot}:
            err.config(text=f"{combo.upper()} is already used by another action")
            return "break"
        picked[slot] = combo
        waiting["slot"] = None
        held.clear()
        err.config(text="")
        refresh()
        return "break"

    def on_key_release(event):
        if event.keysym in KEY_MOD_KEYSYM:
            held.discard(KEY_MOD_KEYSYM[event.keysym])
            if waiting["slot"] is not None:
                refresh()

    root.bind("<KeyPress>", on_key)
    root.bind("<KeyRelease>", on_key_release)

    def ok():
        if len(set(picked.values())) != len(picked):
            err.config(text="The keys must be different")
            return
        result["value"] = dict(picked)
        root.destroy()

    btns = tk.Frame(root)
    btns.pack(pady=12)
    tk.Button(btns, text="Save", width=12, command=ok).pack(side="left", padx=4)
    tk.Button(btns, text="Cancel", width=12, command=lambda: root.destroy()).pack(side="left", padx=4)

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")

    if selftest:                      # for the automated test: (slot, [keysym, ...])
        slot, keys = selftest
        keys = list(keys) if isinstance(keys, (list, tuple)) else [keys]

        def _auto(i=0):
            if i == 0:
                start_capture(slot)
            if i < len(keys):
                root.event_generate(f"<KeyPress-{keys[i]}>")
                root.after(80, lambda: _auto(i + 1))
            else:
                root.after(100, ok)

        root.after(150, _auto)

    root.mainloop()
    return result["value"]


# ── Clipboard: CF_LOCALE + CF_HTML (Outlook / Word proofing language) ────
# Office takes the proofing language of pasted text from the clipboard's
# CF_LOCALE entry. pyperclip sets only CF_UNICODETEXT, so Windows reports no
# locale and Outlook tags Russian dictation as English — every word gets a red
# squiggle. CF_LOCALE = 0x0419 makes Outlook insert the text as Russian; the
# optional HTML fragment also pins lang="" and letter-spacing 0 (corporate
# templates sometimes carry "разрядка" in their styles).
LCID_BY_LANG = {
    "ru": 0x0419, "uk": 0x0422, "en": 0x0409, "de": 0x0407, "fr": 0x040C,
    "es": 0x040A, "it": 0x0410, "pl": 0x0415, "kk": 0x043F, "tr": 0x041F,
}
LANG_TAG = {
    "ru": "ru-RU", "uk": "uk-UA", "en": "en-US", "de": "de-DE", "fr": "fr-FR",
    "es": "es-ES", "it": "it-IT", "pl": "pl-PL", "kk": "kk-KZ", "tr": "tr-TR",
}


def paste_lcid():
    """LCID to tag pasted text with, or None to leave the clipboard as-is."""
    val = (PASTE_LOCALE or "auto").strip().lower()
    if val in ("", "off", "none", "0"):
        return None
    if val == "auto":
        lang = (LANGUAGE or "").strip().lower()
        return LCID_BY_LANG.get(lang)
    if val.isdigit():
        return int(val)
    return LCID_BY_LANG.get(val)


def _open_clipboard(u32):
    for _ in range(10):
        if u32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def clipboard_set_text(text, lcid=None):
    """Put text on the clipboard together with CF_LOCALE. False = failed."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT, CF_LOCALE, GMEM_MOVEABLE = 13, 16, 0x0002
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    payload = (text + "\x00").encode("utf-16-le")
    h_text = k32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not h_text:
        return False
    dst = k32.GlobalLock(h_text)
    ctypes.memmove(dst, payload, len(payload))
    k32.GlobalUnlock(h_text)

    h_loc = None
    if lcid:
        h_loc = k32.GlobalAlloc(GMEM_MOVEABLE, ctypes.sizeof(wintypes.DWORD))
        if h_loc:
            dst = k32.GlobalLock(h_loc)
            ctypes.cast(dst, ctypes.POINTER(wintypes.DWORD))[0] = lcid
            k32.GlobalUnlock(h_loc)

    if not _open_clipboard(u32):
        return False
    try:
        u32.EmptyClipboard()
        ok = bool(u32.SetClipboardData(CF_UNICODETEXT, h_text))
        if h_loc:
            u32.SetClipboardData(CF_LOCALE, h_loc)
        return ok
    finally:
        u32.CloseClipboard()


def clipboard_get_text():
    """Text currently on the clipboard (CF_UNICODETEXT), or None if busy/empty."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetClipboardData.restype = wintypes.HANDLE
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    if not _open_clipboard(u32):
        return None
    try:
        h = u32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        ptr = k32.GlobalLock(wintypes.HGLOBAL(h))
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k32.GlobalUnlock(wintypes.HGLOBAL(h))
    finally:
        u32.CloseClipboard()


def _html_payload(text, lang_tag):
    """CF_HTML document that carries ONLY the language and zero letter-spacing.

    No font-family on purpose: Word/Outlook keeps the destination font but gets
    an explicit language (no red squiggles) and letter-spacing 0.
    """
    import html as _html
    nl = "\r\n"
    esc = _html.escape(text).replace(nl, "<br>").replace("\n", "<br>")
    frag = '<span lang="' + lang_tag + '" style="letter-spacing:0.0pt">' + esc + "</span>"
    doc = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
           "</head><body><!--StartFragment-->" + frag + "<!--EndFragment--></body></html>")
    head_tpl = ("Version:0.9" + nl + "StartHTML:{sh:010d}" + nl + "EndHTML:{eh:010d}" + nl
                + "StartFragment:{sf:010d}" + nl + "EndFragment:{ef:010d}" + nl)
    base = len(head_tpl.format(sh=0, eh=0, sf=0, ef=0).encode("utf-8"))
    pre = doc.split("<!--StartFragment-->")[0]
    upto_end = doc.split("<!--EndFragment-->")[0]
    head = head_tpl.format(
        sh=base,
        eh=base + len(doc.encode("utf-8")),
        sf=base + len(pre.encode("utf-8")) + len("<!--StartFragment-->"),
        ef=base + len(upto_end.encode("utf-8")),
    )
    return (head + doc).encode("utf-8")


def clipboard_set_rich(text, lcid=None, fmt="auto"):
    """Text + CF_LOCALE + HTML fragment. False means: caller should fall back."""
    if sys.platform != "win32" or (fmt or "auto") == "text" or not text:
        return False
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT, CF_LOCALE, GMEM_MOVEABLE = 13, 16, 0x0002
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.RegisterClipboardFormatW.restype = wintypes.UINT
    u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]

    def _alloc(payload):
        if payload is None:
            return None
        h = k32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
        if not h:
            return None
        dst = k32.GlobalLock(h)
        ctypes.memmove(dst, payload, len(payload))
        k32.GlobalUnlock(h)
        return h

    lang = (LANGUAGE or "ru").strip().lower()
    h_text = _alloc((text + "\x00").encode("utf-16-le"))
    h_html = _alloc(_html_payload(text, LANG_TAG.get(lang, "ru-RU")))
    h_loc = _alloc(lcid.to_bytes(4, "little")) if lcid else None

    if not _open_clipboard(u32):
        return False
    try:
        u32.EmptyClipboard()
        ok = bool(h_text) and bool(u32.SetClipboardData(CF_UNICODETEXT, h_text))
        if h_html:
            cf_html = u32.RegisterClipboardFormatW("HTML Format")
            u32.SetClipboardData(cf_html, h_html)
        if h_loc:
            u32.SetClipboardData(CF_LOCALE, h_loc)
        return ok
    finally:
        u32.CloseClipboard()


# ── Microphone names ─────────────────────────────────────
def _mic_model(name):
    """Vendor/model string inside the last (...) of a device name.

    MME truncates names to 31 chars (no closing paren), WDM-KS hands-free
    endpoints carry a driver path and CRLF inside the parens — both still map
    to the same model string: "baseus bowie h1s".
    """
    ln = (name or "").lower()
    p = ln.rfind("(")
    return (ln[p + 1:].rstrip(")").strip()) if p >= 0 else ln.strip()


def _pretty_mic_name(name):
    """Single-line, human-readable name for the tray menu and the ini value."""
    clean = " ".join((name or "").split())        # WDM-KS BT names contain CR/LF
    if "bthhfenum" in clean.lower():
        tail = clean.rsplit(";", 1)[-1].strip().strip("()").strip()
        if tail:
            return f"Hands-Free ({tail})"
    return clean


def resolve_mic(pref):
    """Resolve MIC_DEVICE (None | str substring | int index) to
    (device_index_or_None, display_name). None = system default input —
    the safe fallback on machines that don't have the preferred device
    (a failed substring match must NOT leak a string into InputStream)."""
    try:
        import sounddevice as sd
        if pref is None or (isinstance(pref, str) and not pref.strip()):
            return None, "System default"
        if isinstance(pref, int):
            return pref, sd.query_devices(pref)["name"]
        pref_l = str(pref).strip().lower()
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and pref_l in d["name"].lower():
                return i, d["name"]
        return None, "System default"
    except Exception:
        return None, "System default"


def show_error_dialog(title, message):
    """Show a tkinter error dialog."""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, message)
    root.destroy()


def show_loading_window(model_name, downloading=False, engine="", label=None):
    """Show a centered loading window with indeterminate progress bar.

    Returns the tk.Tk root. Caller destroys it when done.
    """
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("VoiceButton")
    root.geometry("420x170")
    root.resizable(False, False)

    # Center on screen
    root.update_idletasks()
    x = (root.winfo_screenwidth() - 420) // 2
    y = (root.winfo_screenheight() - 170) // 2
    root.geometry(f"+{x}+{y}")

    shown = label or model_name
    line1 = f"Loading {shown} model..."
    line2 = ""

    lbl1 = tk.Label(root, text=line1, font=("Segoe UI", 12, "bold"))
    lbl1.pack(pady=(30, 5))
    lbl2 = tk.Label(root, text=line2, font=("Segoe UI", 10))
    lbl2.pack(pady=(0, 15))

    progress = ttk.Progressbar(root, mode="indeterminate", length=360)
    progress.pack(pady=(0, 20))
    progress.start(12)

    root.update()
    return root


# ── GigaAM engine loading ────────────────────────────────

def _gigaam_spec(model_name):
    """(repo_id, file patterns for GIGAAM_QUANT) from onnx-asr model specs."""
    from onnx_asr.model_specs import create_asr_resolver
    resolver = create_asr_resolver(model_name)
    repo_id = resolver.repo_id or ""
    patterns = list(resolver.model_spec.file_patterns(GIGAAM_QUANT).values())
    return repo_id, patterns


def _gigaam_cache_root():
    return MODEL_CACHE_DIR or os.path.join(os.path.expanduser("~"), ".cache", "voicebutton")


def gigaam_dir(model_name):
    """MODEL_CACHE_DIR subfolder for the GigaAM model; None = default cache."""
    return os.path.join(MODEL_CACHE_DIR, model_name) if MODEL_CACHE_DIR else None


def _dir_has_gigaam(path, patterns):
    try:
        names = os.listdir(path)
    except Exception:
        return False
    if "config.json" not in names:
        return False
    import fnmatch
    return all(any(fnmatch.fnmatch(n, pat) for n in names) for pat in patterns)


def _find_gigaam_local(model_name):
    """Directory with all GigaAM files for GIGAAM_QUANT, or None (no network).
    Checks MODEL_CACHE_DIR, our own cache dir and the HuggingFace hub cache."""
    try:
        repo_id, patterns = _gigaam_spec(model_name)
    except Exception:
        return None
    cands = []
    if MODEL_CACHE_DIR:
        cands.append(MODEL_CACHE_DIR)                 # flat: cache_dir holds the model files itself
        cands.append(os.path.join(MODEL_CACHE_DIR, model_name))
    cands.append(os.path.join(_gigaam_cache_root(), model_name))
    hub = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub",
                       "models--" + repo_id.replace("/", "--"), "snapshots")
    try:
        cands += [os.path.join(hub, n) for n in sorted(os.listdir(hub))]
    except Exception:
        pass
    for d in cands:
        if os.path.isdir(d) and _dir_has_gigaam(d, patterns):
            return d
    return None


def is_gigaam_cached(model_name):
    """True when the GigaAM model files are already local (no network call)."""
    return _find_gigaam_local(model_name) is not None


def _urlopen(req, timeout=30):
    """urlopen with a truststore fallback for a stale/broken SSL_CERT_FILE."""
    import urllib.request
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except Exception as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            try:
                import ssl
                import truststore
                ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                return urllib.request.urlopen(req, timeout=timeout, context=ctx)
            except Exception:
                pass
        raise


def _download_gigaam_files(model_name, target_dir, progress_cb):
    """Download the GigaAM files directly from HuggingFace over HTTPS (no xet,
    no HF cache) with progress callbacks; resumes .part files and verifies
    sizes against the repo tree metadata."""
    import fnmatch
    import time as _time
    import urllib.parse
    import urllib.request

    repo_id, patterns = _gigaam_spec(model_name)
    tree_url = f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=true"
    progress_cb({"phase": "meta", "done": 0, "total": 0})
    with _urlopen(urllib.request.Request(tree_url, headers={"User-Agent": "VoiceButton/1.0"}),
                  timeout=20) as r:
        tree = json.loads(r.read().decode("utf-8"))
    wanted = []
    for e in tree:
        p, sz = e.get("path", ""), e.get("size")
        if not p or sz is None:
            continue
        if p in ("config.json", "config.yaml") or any(fnmatch.fnmatch(p, pat) for pat in patterns):
            wanted.append((p, int(sz)))
    wanted.sort(key=lambda t: (0 if t[0].endswith(".json") else 1 if t[0].endswith(".txt") else 2, t[0]))
    if not any(p == "config.json" for p, _ in wanted):
        raise RuntimeError(f"repo {repo_id}: config.json not found for {model_name}")
    os.makedirs(target_dir, exist_ok=True)
    total = sum(sz for _, sz in wanted)
    completed = 0
    for idx, (path, size) in enumerate(wanted):
        dest = os.path.join(target_dir, path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isfile(dest) and os.path.getsize(dest) == size:
            completed += size
            progress_cb({"phase": "download", "done": completed, "total": total,
                         "file": path, "file_i": idx + 1, "files_n": len(wanted)})
            continue
        part = dest + ".part"
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        if have > size:
            have = 0
        url = f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(path)}"
        headers = {"User-Agent": "VoiceButton/1.0"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            resp = _urlopen(urllib.request.Request(url, headers=headers), timeout=30)
        except Exception:
            if have:
                have = 0
                resp = _urlopen(urllib.request.Request(url, headers={"User-Agent": "VoiceButton/1.0"}), timeout=30)
            else:
                raise
        with resp:
            status = getattr(resp, "status", 200) or 200
            if status == 206 and have:
                mode = "ab"
            else:
                mode = "wb"
                have = 0
            last = 0.0
            progress_cb({"phase": "download", "done": completed + have, "total": total,
                         "file": path, "file_i": idx + 1, "files_n": len(wanted)})
            with open(part, mode) as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    have += len(chunk)
                    now = _time.time()
                    if now - last >= 0.25:
                        last = now
                        progress_cb({"phase": "download", "done": completed + have,
                                     "total": total, "file": path,
                                     "file_i": idx + 1, "files_n": len(wanted)})
        if have != size:
            raise RuntimeError(f"{path}: downloaded {have} of {size} bytes")
        os.replace(part, dest)
        completed += size
        progress_cb({"phase": "download", "done": completed, "total": total,
                     "file": path, "file_i": idx + 1, "files_n": len(wanted)})


def download_gigaam_with_ui(model_name, label, target_dir):
    """Show a determinate progress window and download the model.
    Returns (True, None) or (False, error_text)."""
    import queue
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("VoiceButton")
    root.geometry("460x205")
    root.resizable(False, False)
    root.update_idletasks()
    x = (root.winfo_screenwidth() - 460) // 2
    y = (root.winfo_screenheight() - 205) // 2
    root.geometry(f"+{x}+{y}")
    root.protocol("WM_DELETE_WINDOW", lambda: None)

    tk.Label(root, text=f"Downloading {label} model",
             font=("Segoe UI", 12, "bold")).pack(pady=(18, 4))
    lbl_main = tk.Label(root, text="Connecting to huggingface.co...", font=("Segoe UI", 10))
    lbl_main.pack(pady=(0, 10))
    bar = ttk.Progressbar(root, orient="horizontal", length=400,
                          mode="determinate", maximum=100.0)
    bar.pack(pady=(0, 8))
    lbl_detail = tk.Label(root, text="", font=("Segoe UI", 9), fg="gray")
    lbl_detail.pack(pady=(0, 2))
    tk.Label(root, text="First run only — the model is ~0.25 GB and is saved for future runs.",
             font=("Segoe UI", 8), fg="gray").pack()

    q = queue.Queue()
    result = {"ok": False, "error": None}
    ui = {"start": time.time(), "last_update": time.time(),
          "sample_t": time.time(), "sample_bytes": 0, "speed": 0.0}

    def _worker():
        try:
            _download_gigaam_files(model_name, target_dir, lambda st: q.put(("progress", st)))
            q.put(("done", None))
        except Exception as e:
            log.exception("GigaAM download failed")
            q.put(("error", str(e)))

    def _mb(n):
        return f"{n / 1048576:.1f} MB"

    def _poll():
        now = time.time()
        try:
            while True:
                kind, payload = q.get_nowait()
                if kind == "progress":
                    ui["last_update"] = now
                    st = payload
                    if st.get("phase") == "download":
                        done, total = st.get("done", 0), st.get("total", 0)
                        pct = (100.0 * done / total) if total else 0.0
                        bar["value"] = pct
                        dt = now - ui["sample_t"]
                        if dt >= 1.0:
                            ui["speed"] = (done - ui["sample_bytes"]) / dt
                            ui["sample_t"], ui["sample_bytes"] = now, done
                        sp = f" · {ui['speed'] / 1048576:.1f} MB/s" if ui["speed"] > 0 else ""
                        lbl_main.config(text=f"{_mb(done)} / {_mb(total)} ({pct:.0f}%){sp}")
                        lbl_detail.config(
                            text=f"File {st.get('file_i', 0)}/{st.get('files_n', 0)}: "
                                 f"{os.path.basename(st.get('file', ''))} · elapsed {int(now - ui['start'])} s")
                elif kind == "done":
                    result["ok"] = True
                    root.after(0, root.destroy)
                    return
                elif kind == "error":
                    result["error"] = payload
                    root.after(0, root.destroy)
                    return
        except queue.Empty:
            pass
        idle = now - ui["last_update"]
        if idle > 10:
            lbl_main.config(text=f"No data for {int(idle)} s — check network/proxy")
        root.after(150, _poll)

    threading.Thread(target=_worker, daemon=True).start()
    root.after(150, _poll)
    root.mainloop()
    return result["ok"], result["error"]


def _load_gigaam(model_name, local_dir=None):
    """onnxruntime CPU session for the GigaAM model."""
    import onnxruntime as rt
    import onnx_asr
    so = rt.SessionOptions()
    so.log_severity_level = 3  # no ORT warnings in a windowed tray app
    so.inter_op_num_threads = 1
    kwargs = dict(quantization=GIGAAM_QUANT, sess_options=so)
    local_dir = local_dir or _find_gigaam_local(model_name)
    if local_dir:
        kwargs["path"] = local_dir
    return onnx_asr.load_model(model_name, **kwargs)


def load_gigaam_with_ui(model_name):
    """Load GigaAM (with progress download / loading window).
    Error dialog + sys.exit(1) on failure."""
    label = model_name.split("-e2e")[0].replace("gigaam", "GigaAM")
    local = _find_gigaam_local(model_name)
    if not local:
        target = os.path.join(_gigaam_cache_root(), model_name)
        log.info(f"First run — downloading {model_name} to {target}...")
        ok, err = download_gigaam_with_ui(model_name, label, target)
        if not ok:
            log.error(f"GigaAM download failed: {err}")
            show_error_dialog("VoiceButton — Download failed",
                              f"Could not download {label}:\n{err}\n\n"
                              f"Check network/proxy access to huggingface.co.\nLog: {LOG_FILE}")
            sys.exit(1)
        local = target
        log.info(f"Model downloaded to {local}")
    else:
        log.info(f"Loading cached model '{model_name}' from {local}...")
    win = show_loading_window(model_name, False, engine="", label=label)
    result = {"model": None, "error": None}

    def _load():
        try:
            result["model"] = _load_gigaam(model_name, local)
        except Exception as e:
            result["error"] = e
            log.error(f"GigaAM load error: {e}")
        finally:
            win.after(0, win.destroy)

    threading.Thread(target=_load, daemon=True).start()
    win.mainloop()
    if result["error"] is not None:
        show_error_dialog("VoiceButton — Error",
                          f"Failed to load {model_name}:\n{result['error']}")
        sys.exit(1)
    log.info("Model loaded.")
    return result["model"]


# ── Headless selftest (frozen build check) ───────────────

def _read_wav16(path):
    """16-bit PCM WAV -> mono float32 at 16 kHz (selftest input)."""
    import wave
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit PCM")
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16)
    audio = data.astype(np.float32) / 32768.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    return resample_to(audio, sr, SAMPLE_RATE)


def run_selftest(wav_paths):
    """`voicebutton.exe --selftest [wav...]` — headless engine check.

    Loads the engine like startup (no windows, tray, hotkeys or single-instance
    lock, so it also runs while the app is running), transcribes the WAVs or
    1 s of silence, writes %TEMP%\\voicebutton-selftest.json and returns 0 on
    success.
    """
    out = Path(tempfile.gettempdir()) / "voicebutton-selftest.json"
    report = {"config": str(CONFIG_FILE), "ok": False, "results": []}
    try:
        eng = GigaAMEngine(_load_gigaam(GIGAAM_MODEL))
        report.update(engine=eng.describe(), device="cpu")
        eng.warmup()
        clips = [(Path(p).name, _read_wav16(p)) for p in wav_paths]
        if not clips:
            clips = [("silence-1s", np.zeros(SAMPLE_RATE, dtype=np.float32))]
        for name, audio in clips:
            t0 = time.time()
            text = eng.transcribe(audio)
            report["results"].append({"file": name, "dur_s": round(len(audio) / SAMPLE_RATE, 2),
                                      "time_s": round(time.time() - t0, 3), "text": text})
        report["ok"] = True
    except Exception as e:
        log.exception("Selftest failed")
        report["error"] = repr(e)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    out.write_text(text, encoding="utf-8")
    if sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        print(text + f"\nReport: {out}")
    return 0 if report["ok"] else 1


# ── File transcription (FILE_HOTKEY → transcribations\transc_*.tsc) ─────
def tsc_file_name(now=None):
    """transc_%time%_%date%.tsc → transc_231512_12122026.tsc (HHMMSS_DDMMYYYY)."""
    return "transc_" + time.strftime("%H%M%S_%d%m%Y", now or time.localtime()) + ".tsc"


def _flush_segment(f, seg, transcribe):
    """Transcribe one segment and append the text to the .tsc file (silence skipped)."""
    try:
        if float(np.abs(seg).max()) < 0.005:
            return
        t0 = time.time()
        text = (transcribe(seg) or "").strip()
        log.info(f"[file] seg {seg.size / SAMPLE_RATE:.1f}s -> {time.time() - t0:.2f}s: {text[:100]!r}")
        if text:
            f.write(text + "\n")
            f.flush()
    except Exception:
        log.exception("[file] could not write the segment")


def file_recording_worker(path, stop_evt, get_audio, is_paused, transcribe,
                          min_flush=1.2, max_seg=18.0, tail_s=0.45, sample_rate=SAMPLE_RATE):
    """Write recognised text into the .tsc file until stop_evt is set.

    get_audio() returns the next 16 kHz mono chunk and clears the buffer;
    is_paused() True: chunks are dropped (pause), the file stays open;
    a segment is flushed on a quiet tail (0.45 s) or at max_seg.
    """
    seg = np.zeros(0, dtype=np.float32)
    f = open(path, "a", encoding="utf-8")
    try:
        while not stop_evt.is_set():
            time.sleep(0.2)
            chunk = get_audio()
            if is_paused():
                seg = np.zeros(0, dtype=np.float32)
                continue
            if chunk is not None and chunk.size:
                seg = np.concatenate([seg, chunk]) if seg.size else chunk
            dur = seg.size / sample_rate
            if dur < min_flush:
                continue
            tail = seg[-int(tail_s * sample_rate):]
            tail_rms = float(np.sqrt(np.mean(tail ** 2)))
            seg_rms = float(np.sqrt(np.mean(seg ** 2)))
            quiet = tail_rms < max(0.0035, 0.15 * seg_rms)
            if dur >= max_seg or quiet:
                _flush_segment(f, seg, transcribe)
                seg = np.zeros(0, dtype=np.float32)
        chunk = get_audio()
        if chunk is not None and chunk.size and not is_paused():
            seg = np.concatenate([seg, chunk]) if seg.size else chunk
        if seg.size >= int(0.4 * sample_rate):
            _flush_segment(f, seg, transcribe)
    finally:
        try:
            f.close()
        except Exception:
            pass


def acquire_single_instance_lock():
    """True if we are the only VoiceButton instance. False if one is already
    running (a second copy would double-hook hotkeys and paste every dictation
    twice — seen in the wild 25.11)."""
    if sys.platform != "win32":
        return True
    import ctypes
    ERROR_ALREADY_EXISTS = 183
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "VoiceButton_SingleInstance")
    return kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def main():
    import ctypes
    import keyboard
    import sounddevice as sd

    # One instance only: second launch notifies and exits (mutex lives for
    # the process lifetime, no cleanup needed)
    if not acquire_single_instance_lock():
        import logging
        logging.basicConfig(level=logging.INFO)
        print("VoiceButton is already running (check the tray). Exiting.")
        ctypes.windll.user32.MessageBoxW(
            0,
            "VoiceButton уже запущен — ищите зелёный значок микрофона в трее.\n"
            "Это окно сейчас закроется, второй экземпляр запущен не будет "
            "(иначе каждая диктовка вставлялась бы дважды).",
            "VoiceButton",
            0x40,
        )
        sys.exit(0)
    import pystray
    from PIL import Image, ImageDraw

    # Check admin rights (keyboard hook needs it on Windows)
    if sys.platform == "win32":
        is_admin = ctypes.windll.shell32.IsUserAnAdmin() != 0
        if not is_admin:
            log.warning("Not running as Administrator — keyboard hook may fail")
        else:
            log.info("Running as Administrator — OK")

    # List audio devices
    log.info("Audio devices:")
    devices = sd.query_devices()
    default_in = sd.default.device[0]
    log.info(f"  Default input: device #{default_in}")
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            log.info(f"  #{i}: {d['name']} (in:{d['max_input_channels']})")

    # GigaAM-v4 on CPU is the only engine: Russian + English, punctuation built in
    engine = GigaAMEngine(load_gigaam_with_ui(GIGAAM_MODEL))

    # Warm up so the first real dictation is not slow (first transcribe
    # triggers lazy loading of the onnx sessions).
    try:
        t0 = time.time()
        engine.warmup()
        log.info(f"Engine {engine.describe()} ready, warmed up in {time.time() - t0:.1f}s")
    except Exception as e:
        log.error(f"Warmup failed: {e}")

    # Mic: resolved DYNAMICALLY, before every recording — preferred device
    # (ini [audio] mic, substring) if present, else the system default input.
    # Works on ANY machine: no hardcoded device list, a missing preferred mic
    # degrades to the default instead of breaking, replugging is picked up,
    # and a machine with no mic at all keeps the app alive with a tray hint.
    mic_state = {"dev": None, "name": "System default", "ok": False, "is_default": True,
                 "from_pref": False, "rate": SAMPLE_RATE}
    stream_ref = {"stream": None}

    # ── State ───────────────────────────────────────────────
    recording = {"active": False, "frames": [], "lock": threading.Lock(),
                 "first": threading.Event(), "gen": 0}
    # mode: "idle" | "ptt" (push-to-talk, waiting for release) | "continuous" | "file"
    state = {"mode": "idle"}
    # Last N dictations: items (newest last), index = how far back HISTORY_KEY went
    history = {"items": [], "index": 0}
    # Mic level overlay: level fed by the audio callback, visible flag by start/stop
    overlay = {"level": 0.0, "visible": False, "file": False, "paused": False}
    # File transcription (FILE_HOTKEY → transcribations\transc_*.tsc)
    file_rec = {"active": False, "paused": False, "path": None, "stop": None, "thread": None}
    icon_ref = {"icon": None}  # filled after icon creation

    # ── Tray icon ───────────────────────────────────────────
    def mic_icon(is_recording=False):
        """Draw a simple microphone icon. Red when recording, green when idle."""
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        color = (255, 80, 80, 255) if is_recording else (100, 200, 100, 255)
        # Mic body (rounded rectangle)
        draw.rounded_rectangle([24, 8, 40, 32], radius=8, fill=color)
        # Arc stand
        draw.arc([16, 20, 48, 50], start=0, end=180, fill=color, width=3)
        # Stem
        draw.line([32, 48, 32, 56], fill=color, width=3)
        # Base
        draw.line([24, 56, 40, 56], fill=color, width=3)
        return img

    def set_tray(recording_active, text):
        if icon_ref["icon"]:
            icon_ref["icon"].icon = mic_icon(recording_active)
            icon_ref["icon"].title = f"VoiceButton — {text}"

    # ── Audio ───────────────────────────────────────────────
    def audio_callback(indata, frames, time_info, status):
        if recording["active"]:
            recording["frames"].append(indata.copy())
            recording["first"].set()      # the start cue waits for this
            # feed the level bar (portaudio thread: only cheap math here)
            block = indata[:, 0]
            overlay["level"] = float(np.sqrt(np.mean(block ** 2)))

    # ── Beep output (Bluetooth hands-free call mode) ─────────
    # While a hands-free capture stream is open the headset sits in call mode
    # and mutes its A2DP (music) endpoint: winsound.Beep on the default output
    # becomes inaudible (the loopback still shows the samples). The hands-free
    # render pin of the same headset (a WDM-KS device with the same raw name)
    # does play in call mode — but only when it is opened BEFORE the capture
    # stream: after a cold capture start that pin refuses to open with
    # paInvalidDevice for the rest of the session (measured: retries over 4.3 s
    # all failed, while opening it first made every later open succeed). So
    # the beep output is opened silently right before the hands-free mic and
    # kept open while the mic is; beeps are queued into it as a sine wave.
    beep_out = {"stream": None, "dev": None, "rate": 0, "wave": None, "pos": 0,
                "cb_frames": 0, "freq_log": ["?"], "start_queued": False}

    def _hf_render_device(raw=None):
        """Output device index for a hands-free input device's raw name
        (defaults to the currently open mic). None when there is none."""
        if raw is None:
            if not mic_state.get("ok") or stream_ref.get("stream") is None:
                return None
            dev = mic_state.get("dev")
            if dev is None:
                return None
            try:
                raw = sd.query_devices(dev)["name"]
            except Exception:
                return None
        try:
            for i, d in enumerate(sd.query_devices()):
                if d["max_output_channels"] > 0 and d["name"] == raw:
                    return i
        except Exception:
            pass
        return None

    def _open_beep_out(dev):
        """Open the hands-free render pin silently; it stays open with the mic."""
        if beep_out["stream"] is not None:
            return True
        try:
            sr = int(round(sd.query_devices(dev)["default_samplerate"])) or 48000
        except Exception:
            sr = 48000

        def _cb(outdata, frames, time_info, status):
            try:
                beep_out["cb_frames"] = beep_out.get("cb_frames", 0) + frames
                w = beep_out["wave"]
                if w is None:
                    outdata[:] = 0.0
                    return
                i = beep_out["pos"]
                chunk = w[i:i + frames]
                outdata[:len(chunk), 0] = chunk
                if len(chunk) < frames:
                    outdata[len(chunk):, 0] = 0.0
                    beep_out["wave"] = None
                    log.info(f"beep played: {freq_log[0]} (frames total {beep_out['cb_frames']}, status={status})")
                beep_out["pos"] = i + frames
            except Exception as e:
                log.exception(f"beep callback error: {e}")
                raise

        freq_log = ["?"]
        try:
            st = sd.OutputStream(samplerate=sr, channels=1, dtype="float32",
                                 device=dev, callback=_cb)
            st.start()
        except Exception as e:
            log.warning(f"Beep output #{dev} not opened: {e}")
            return False
        beep_out.update(stream=st, dev=dev, rate=sr, wave=None, pos=0, cb_frames=0, freq_log=freq_log)
        log.info(f"Beep output opened: #{dev} @ {sr} Hz (hands-free, call mode)")
        return True

    def _beep_out_flowing(wait=0.45):
        """True when the open beep output is really consuming frames.

        The WDM-KS render pin of a BT hands-free filter accepts its buffer
        (~2730 frames = 0.17 s) and then either flows or stalls forever
        (intermittent driver/SCO race). A stalled stream never plays a queued
        tone, so it is closed and reopened.
        """
        f1 = beep_out.get("cb_frames", 0)
        time.sleep(wait)
        return beep_out.get("cb_frames", 0) > f1 + 300

    def _ensure_beep_out():
        """Open (or reopen) the hands-free beep output and verify it flows."""
        if beep_out["stream"] is not None:
            if _beep_out_flowing(0.25):
                return True
            log.info("beep output stalled — reopening")
            _close_beep_out()
        dev = _hf_render_device()
        if dev is None:
            return False
        for attempt in range(3):
            if not _open_beep_out(dev):
                time.sleep(0.2)
                continue
            if _beep_out_flowing(0.45):
                return True
            log.info(f"beep output #{dev} stalled after open (attempt {attempt + 1}) — reopening")
            _close_beep_out()
            time.sleep(0.2)
        log.warning(f"beep output #{dev} could not be started")
        return False

    def _close_beep_out():
        st = beep_out.get("stream")
        beep_out.update(stream=None, dev=None, rate=0, wave=None, pos=0, start_queued=False)
        if st is not None:
            for action in ("stop", "close"):
                try:
                    getattr(st, action)()
                except Exception:
                    pass

    def _play_tone(dev, freq, dur):
        """One-shot sine beep on an output device (callback API — WDM-KS has no
        blocking write). Fallback when no persistent beep output is open."""
        try:
            sr = int(round(sd.query_devices(dev)["default_samplerate"])) or 48000
        except Exception:
            sr = 48000
        n = max(1, int(sr * dur))
        t = np.arange(n, dtype=np.float32) / sr
        wave = (0.35 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        pos = [0]
        done = threading.Event()

        def _cb(outdata, frames, time_info, status):
            i = pos[0]
            chunk = wave[i:i + frames]
            outdata[:len(chunk), 0] = chunk
            if len(chunk) < frames:
                outdata[len(chunk):, 0] = 0.0
                done.set()
                raise sd.CallbackStop
            pos[0] = i + frames

        try:
            with sd.OutputStream(samplerate=sr, channels=1, dtype="float32",
                                 device=dev, callback=_cb) as o:
                o.start()
                done.wait(dur + 0.6)
            return True
        except Exception as e:
            log.warning(f"Beep on output #{dev} failed ({e})")
            return False

    def _queue_tone(freq, dur):
        """Put a sine of freq/dur into the open beep output (callback plays it)."""
        sr = beep_out["rate"]
        n = max(1, int(sr * dur))
        t = np.arange(n, dtype=np.float32) / sr
        beep_out["pos"] = 0
        beep_out["freq_log"][0] = f"{freq:.0f} Hz {dur:.2f} s"
        beep_out["wave"] = (0.35 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        return n

    def play_beep(freq, dur=0.12, kind=None):
        """Non-blocking beep; a worker thread so the tone never stalls the hook.

        kind: "start" | "stop" | None — start/stop can be switched off on their
        own (tray → Beeps, or [feedback] beep_start / beep_stop in the ini).
        With a hands-free mic open the tone goes into that headset's hands-free
        output (its A2DP endpoint is muted in call mode); otherwise winsound.Beep
        on the default output.
        """
        enabled = SOUND_FEEDBACK and (BEEP_START if kind == "start" else
                                      BEEP_STOP if kind == "stop" else True)
        if not enabled:
            log.info(f"Beep ({kind or 'generic'}) is off — skipped")
            return

        def _b():
            if beep_out["stream"] is not None and beep_out["rate"]:
                _queue_tone(freq, dur)
                return
            dev = _hf_render_device()
            if dev is not None and _play_tone(dev, freq, dur):
                return
            try:
                import winsound
                winsound.Beep(freq, int(dur * 1000))
            except Exception:
                pass

        threading.Thread(target=_b, daemon=True).start()

    def _rates_for(dev):
        """Sample rates to try for a device, best first: 16 kHz (what GigaAM
        wants), then the device's native rate and other common ones. Built-in
        mics often refuse 16 kHz (MME error 11 / WASAPI "Invalid sample rate"),
        so we fall back to the native rate and resample before transcription."""
        rates = [SAMPLE_RATE]
        try:
            native = int(round(sd.query_devices(dev)["default_samplerate"])) if dev is not None else 48000
        except Exception:
            native = 48000
        for r in (native, 48000, 44100, 32000):
            if r and r not in rates:
                rates.append(r)
        return rates

    # keep_open: hold the mic stream for KEEP_OPEN_S seconds after a dictation.
    # A Bluetooth headset switches A2DP<->HFP on every open/close (music cuts,
    # hiss, first samples 0.7-2.5 s late) — keeping the stream warm avoids that
    # on repeated presses. 0 = close at once (upstream behaviour).
    keep_open = {"token": 0}

    def _cancel_idle_close():
        keep_open["token"] += 1

    def _schedule_idle_close():
        if KEEP_OPEN_S <= 0:
            close_stream()
            return
        keep_open["token"] += 1
        token = keep_open["token"]

        def _worker():
            time.sleep(KEEP_OPEN_S)
            if token != keep_open["token"]:
                return          # a new recording started meanwhile
            if not recording["active"]:
                close_stream()

        threading.Thread(target=_worker, daemon=True, name="vb-idle-close").start()

    def close_stream():
        """Release the mic between recordings. WDM-KS capture on this laptop is
        exclusive: holding the stream while idle blocked Bitrix/other apps from
        the headset. Opening on press and closing after stop keeps us good
        neighbours; WDM-KS reopen after a clean close works (tested cycles)."""
        keep_open["token"] += 1       # cancels a pending keep_open timer
        s = stream_ref.get("stream")
        stream_ref["stream"] = None
        mic_state["ok"] = False
        if s is not None:
            for action in ("stop", "close"):
                try:
                    getattr(s, action)()
                except Exception:
                    pass
        _close_beep_out()

    def _refresh_audio_devices():
        """Re-initialise PortAudio so devices that appeared after the app was
        started (a reconnected Bluetooth headset) get fresh indices.

        PortAudio enumerates devices once, at initialisation. A headset that
        was disconnected when the app started is not in that list; after it is
        reconnected the old indices point at devices that are gone, and every
        open fails with "Invalid device" (-9996) / ERROR_DEVICE_NOT_CONNECTED
        (0x48F). No stream may be open while PortAudio is re-initialised.
        """
        try:
            if stream_ref.get("stream") is not None or beep_out.get("stream") is not None:
                close_stream()
            sd._terminate()
            sd._initialize()
            log.info(f"Audio devices refreshed: {len(sd.query_devices())} devices")
            return True
        except Exception as e:
            log.warning(f"Audio device refresh failed: {e}")
            return False

    def ensure_stream():
        """Open the best mic; if every candidate fails, re-enumerate the audio
        devices once (a headset reconnected after start) and try again."""
        if _ensure_stream_once():
            return True
        if _refresh_audio_devices():
            return _ensure_stream_once()
        return False

    def _ensure_stream_once():
        """(Re)open the input stream on the best mic available RIGHT NOW.

        Called before each recording start only (the stream is released after
        every dictation, so idle VoiceButton does not occupy the mic). The
        preferred mic (ini [audio] mic, substring) is matched across ALL its
        host-API endpoints and every endpoint is ranked WDM-KS -> WASAPI ->
        DirectSound -> MME (on this machine only WDM-KS capture actually opens:
        MME gives error 11, DirectSound and WASAPI both refuse). Falls back to
        the system default, then any other real input device. If nothing opens,
        the app stays alive with a tray hint. Never raises. True = working stream.
        """
        _cancel_idle_close()          # we are about to record: do not close

        def _api_prio(idx):
            try:
                name = sd.query_hostapis(sd.query_devices(idx)["hostapi"])["name"]
            except Exception:
                return 99
            return {"Windows WDM-KS": 0, "Windows WASAPI": 1,
                    "Windows DirectSound": 2, "MME": 3}.get(name, 99)

        # Junk endpoints that never carry a live voice: remap/primary-driver
        # pseudo devices (the MME "Первичный драйвер записи звука" is the DEFAULT
        # input on a PC with VB-Cable installed — picking it records silence),
        # virtual cables and Virtual Desktop's virtual mic (VDVAD Wave).
        _skip = ("переназнач", "remap", "первичный драйвер", "primary sound",
                 "vb-audio", "cable", "virtual", "vdvad", "steam")
        try:
            devs = sd.query_devices()
        except Exception:
            devs = []
        inputs = []
        for i, d in enumerate(devs):
            if d["max_input_channels"] <= 0:
                continue
            if any(b in d["name"].lower() for b in _skip):
                continue
            inputs.append((i, d["name"]))

        # every endpoint of the preferred mic, best host API first
        pref = []
        if MIC_DEVICE and isinstance(MIC_DEVICE, str):
            pl = MIC_DEVICE.strip().lower()
            pref = [(i, n) for (i, n) in inputs if pl in n.lower()]
            if not pref:
                # The menu saves a single-line pretty name ("Hands-Free (Baseus
                # Bowie H1s)") that no endpoint contains verbatim; match by the
                # model string instead, so every endpoint of that mic — WDM-KS
                # included — is still found.
                pm = _mic_model(MIC_DEVICE)
                if pm:
                    for i, n in inputs:
                        m = _mic_model(n)
                        if m and (m == pm or m.startswith(pm) or pm.startswith(m)):
                            pref.append((i, n))
            if not pref:
                log.warning(f"Mic '{MIC_DEVICE}' not found — trying system default / other inputs")
        pref.sort(key=lambda t: (_api_prio(t[0]), t[0]))
        dflt_pref = []
        if not pref:
            # No ini preference = System default. Take the default input device
            # of EACH host API (MME / DirectSound / WASAPI / WDM-KS): they all
            # point at the same physical default mic, but their names differ
            # ("Микрофон (2- Realtek USB2.0 Audio)" vs "Микрофон (Realtek
            # USB2.0 Audio)"), so matching by name misses the working WDM-KS
            # endpoint. Ranking by host API finds it without name matching.
            try:
                for h in sd.query_hostapis():
                    di = h.get("default_input_device")
                    if di is None or di < 0 or di >= len(devs):
                        continue
                    d = devs[di]
                    if d["max_input_channels"] <= 0:
                        continue
                    if any(b in d["name"].lower() for b in _skip):
                        continue
                    if not any(p[0] == di for p in dflt_pref):
                        dflt_pref.append((di, d["name"]))
            except Exception:
                dflt_pref = []
            dflt_pref.sort(key=lambda t: (_api_prio(t[0]), t[0]))
            if not dflt_pref:
                try:
                    dflt = sd.default.device[0]
                    if dflt is not None and dflt >= 0:
                        d = devs[dflt]
                        if (d["max_input_channels"] > 0
                                and not any(b in d["name"].lower() for b in _skip)):
                            dflt_pref = [(dflt, d["name"])]
                except Exception:
                    dflt_pref = []
        others = [(i, n) for (i, n) in inputs
                  if i not in [p[0] for p in pref] and i not in [p[0] for p in dflt_pref]]
        others.sort(key=lambda t: (_api_prio(t[0]), t[0]))

        # Real devices before the bare "System default": when the default input
        # is a virtual cable, opening it only records silence — try the ranked
        # real endpoints (WDM-KS -> WASAPI -> DirectSound -> MME) first.
        cands = pref + dflt_pref + others + [(None, "System default")]

        cur = stream_ref["stream"]
        cur_alive = cur is not None and mic_state["ok"] and getattr(cur, "active", True)
        if cur is not None and not cur_alive:
            try:
                cur.close()
            except Exception:
                pass
            stream_ref["stream"] = None
            cur = None
        # reuse the open stream only if it is still alive AND still satisfies
        # the current preference (match by name — indices shift on replug)
        if cur_alive:
            cur_name = (mic_state["name"] or "").lower()
            if pref:
                # the ini substring, or an endpoint of the SAME preferred mic we
                # already opened — its host-API name may not contain the ini
                # string ("HD Audio Microphone" vs "2- High Definition Audio")
                if MIC_DEVICE.strip().lower() in cur_name or mic_state.get("from_pref"):
                    return True
            else:
                # No preferred mic: KEEP a working stream instead of re-resolving
                # on every press. Re-resolving is what killed F9 at home: the
                # fallback lands on an exclusive WDM-KS endpoint, and the app's
                # OWN open handle makes the second open fail ("Invalid device" /
                # "Device unavailable") -> ensure_stream() False -> no recording.
                if mic_state.get("is_default"):
                    try:
                        if mic_state.get("dev") == sd.default.device[0]:
                            return True
                    except Exception:
                        pass
                best = min(inputs, key=lambda t: (_api_prio(t[0]), t[0])) if inputs else None
                if best is not None and best[0] == mic_state.get("dev"):
                    return True
            # fall through and re-resolve

        last_err = None
        for dev, name in cands:
            disp = _pretty_mic_name(name)   # WDM-KS BT names carry CRLF + driver path
            # Already holding this very endpoint? A second handle on an exclusive
            # WDM-KS endpoint fails — that failure is us, not a dead mic.
            if cur_alive and ((dev is None and mic_state.get("is_default"))
                              or (dev is not None and dev == mic_state.get("dev"))):
                return True
            for rate in _rates_for(dev):
                try:
                    s = sd.InputStream(
                        samplerate=int(rate),
                        channels=1,
                        dtype="float32",
                        callback=audio_callback,
                        blocksize=int(rate * 0.1),
                        device=dev,
                    )
                    s.start()
                except Exception as e:
                    last_err = e
                    log.warning(f"Mic open failed ({dev} @ {rate} Hz): {e}")
                    continue
                # success: replace the old stream
                if cur is not None:
                    try:
                        cur.stop()
                        cur.close()
                    except Exception:
                        pass
                stream_ref["stream"] = s
                mic_state["ok"] = True
                mic_state["rate"] = int(rate)
                if dev is None:
                    mic_state["is_default"] = True
                    mic_state["from_pref"] = False
                    try:
                        mic_state["dev"] = sd.default.device[0]
                        mic_state["name"] = _pretty_mic_name(sd.query_devices(mic_state["dev"])["name"])
                    except Exception:
                        mic_state["dev"] = None
                        mic_state["name"] = "System default"
                else:
                    mic_state["is_default"] = False
                    mic_state["dev"] = dev
                    mic_state["name"] = disp
                    mic_state["from_pref"] = any(dev == p[0] for p in pref)
                if mic_state["is_default"]:
                    log.info(f"Mic: system default input #{mic_state['dev']} ({mic_state['name']})")
                elif not pref and any(dev == p[0] for p in dflt_pref):
                    log.info(f"System default mic: {disp} @ {rate} Hz")
                    if rate != SAMPLE_RATE:
                        log.info(f"Audio stream opened: {disp} @ {rate} Hz (native, will resample)")
                else:
                    if not pref:
                        log.warning(f"System default mic unavailable — using fallback: {disp}")
                    if pref and not any(dev == p[0] for p in pref):
                        log.warning(f"Preferred mic '{MIC_DEVICE}' is busy/unavailable "
                                    f"(probably held by another app) — using fallback: {disp}")
                    if rate != SAMPLE_RATE:
                        log.info(f"Audio stream opened: {disp} @ {rate} Hz (native, will resample)")
                    else:
                        log.info(f"Audio stream opened: {disp} @ {rate} Hz")
                # Bluetooth hands-free mic: open the headset's own render pin
                # AFTER the capture stream (the A2DP endpoint is muted in call
                # mode; the hands-free pin plays — but only while SCO is up,
                # and it must be opened after the capture, not before).
                if "hands-free" in str(name).lower() or "головной телефон" in str(name).lower():
                    _ensure_beep_out()
                return True

        # Nothing opened. If we still HOLD a live stream, keep using it: an
        # exclusive endpoint refuses a second handle, so failing to re-open our
        # own device must not make the app go deaf.
        if cur_alive:
            log.warning(f"No mic could be opened ({last_err}); keeping the existing stream")
            return True
        mic_state["ok"] = False
        log.error(f"No working microphone found: {last_err}")
        set_tray(False, "No microphone found")
        return False
    def _stream_warm():
        """True when the input stream is already open (keep_open) and running."""
        s = stream_ref.get("stream")
        return bool(s is not None and mic_state.get("ok") and getattr(s, "active", True))

    def _arm_start_cue(beep=True):
        """Start feedback: beep now if the stream is warm, else after first audio.

        Opening a Bluetooth hands-free endpoint blocks 0.7-0.9 s before the
        first sample arrives. A beep played at the key press on a COLD stream
        sounds before any audio exists — the user starts talking at the beep
        and the first word is lost — so a cold start beeps only when the first
        block actually arrives (and logs the delay). A WARM stream (kept open
        by [audio] keep_open) delivers audio at once, so the beep is played
        immediately at the key press instead.
        """
        recording["gen"] += 1
        gen = recording["gen"]

        def _cue():
            t0 = time.time()
            got = recording["first"].wait(3.0)
            waited = time.time() - t0
            if recording["gen"] != gen or not recording["active"]:
                return          # stopped before audio arrived — no start beep
            if not got:
                log.warning("mic: no audio within 3 s after the key press (slow or silent device)")
            elif waited > 0.25:
                log.info(f"mic: audio started {waited:.2f} s after the key press (slow device start)")
            if beep:
                play_beep(880, 0.10, "start")

        threading.Thread(target=_cue, daemon=True, name="vb-start-cue").start()

    def start_recording(cue_beep=True):
        recording["first"].clear()
        recording["frames"] = []
        recording["active"] = True
        overlay["visible"] = True
        set_tray(True, "Recording...")
        log.info("● Recording...")
        _arm_start_cue(beep=cue_beep)

    def stop_and_transcribe():
        recording["active"] = False
        recording["gen"] += 1          # cancels a pending start cue
        overlay["visible"] = False
        play_beep(440, 0.15, "stop")
        _schedule_idle_close()         # closes at once unless [audio] keep_open is set
        set_tray(False, "Transcribing...")
        log.info("Transcribing...")

        # NEVER transcribe inside the hotkey callback: a low-level keyboard
        # hook that blocks for seconds freezes ALL keyboard input and the
        # synthetic Ctrl+V gets lost/delayed — that is the "works every other
        # time, the text just stays in the clipboard" report.
        threading.Thread(target=_transcribe_worker, daemon=True).start()

    def _transcribe_worker():
        # An uncaught exception here only kills the worker, not the hook — but
        # a silent failure is worse, so log it with a traceback.
        try:
            with recording["lock"]:
                if not recording["frames"]:
                    set_tray(False, "Ready")
                    return
                audio = np.concatenate(recording["frames"], axis=0)
                recording["frames"] = []

            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            audio = audio.astype(np.float32).flatten()

            # Stream may have run at the device's native rate (44.1/48 kHz) —
            # bring it down to GigaAM's 16 kHz before transcribing.
            _rate = mic_state.get("rate", SAMPLE_RATE)
            if _rate != SAMPLE_RATE and len(audio):
                _before = len(audio)
                audio = resample_to(audio, _rate, SAMPLE_RATE)
                log.info(f"Resampled {_rate} -> {SAMPLE_RATE} Hz ({_before} -> {len(audio)} samples)")

            duration = len(audio) / SAMPLE_RATE
            peak = np.abs(audio).max()
            rms = np.sqrt(np.mean(audio ** 2))
            log.info(f"dur={duration:.1f}s peak={peak:.4f} rms={rms:.4f}")
            if duration < 0.3:
                log.info("Too short, ignoring.")
                set_tray(False, "Ready")
                return
            if peak < 0.01:
                log.warning("Audio is SILENT — wrong mic or muted?")
                set_tray(False, "Ready")
                return

            text = engine.transcribe(audio)
            log.info(f">> {text}")

            if text:
                history["items"].append(text)
                if len(history["items"]) > HISTORY_SIZE:
                    history["items"] = history["items"][-HISTORY_SIZE:]
                history["index"] = 0
                update_history_menu()
                paste_text(text)
            else:
                log.info("(no speech detected)")
            set_tray(False, "Ready")
        except Exception:
            log.exception("Transcription failed — hotkeys kept alive")
            set_tray(False, "Error (see log)")

    # ── File transcription (FILE_HOTKEY → transcribations\transc_*.tsc) ──
    def _drain_audio():
        """Take everything recorded since the last call as 16 kHz mono float32."""
        with recording["lock"]:
            frames = recording["frames"]
            recording["frames"] = []
        if not frames:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(frames, axis=0)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        audio = audio.astype(np.float32).flatten()
        rate = mic_state.get("rate", SAMPLE_RATE)
        if rate != SAMPLE_RATE and audio.size:
            audio = resample_to(audio, rate, SAMPLE_RATE)
        return audio

    def _file_app_dir():
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent

    def start_file_recording():
        """Start writing the dictation into transcribations\\transc_*.tsc."""
        if state["mode"] != "idle":
            return False
        warm = _stream_warm()
        if warm:
            play_beep(880, 0.10, "start")   # audio already flows — beep right now
        if not ensure_stream():
            return False
        folder = _file_app_dir() / "transcribations"
        try:
            folder.mkdir(exist_ok=True)
            path = folder / tsc_file_name()
        except Exception:
            log.exception("[file] cannot create the transcribations folder")
            close_stream()
            return False
        stop_evt = threading.Event()
        file_rec.update(active=True, paused=False, path=str(path), stop=stop_evt, thread=None)
        recording["first"].clear()
        with recording["lock"]:
            recording["frames"] = []
        recording["active"] = True
        state["mode"] = "file"
        overlay.update(visible=True, file=True, paused=False)
        _arm_start_cue(beep=not warm)
        set_tray(True, "Recording to file...")
        log.info(f"● Recording (file) from {mic_state['name']!r} -> {path}")
        t = threading.Thread(target=file_recording_worker, daemon=True, name="vb-file",
                             args=(str(path), stop_evt, _drain_audio,
                                   lambda: bool(file_rec["paused"]),
                                   lambda seg: engine.transcribe(seg)))
        file_rec["thread"] = t
        t.start()
        return True

    def stop_file_recording(reason="stop"):
        """Finish the .tsc file: flush the tail, close the mic, back to idle."""
        if state["mode"] != "file":
            return
        path = file_rec.get("path")
        stop_evt, t = file_rec.get("stop"), file_rec.get("thread")
        if stop_evt is not None:
            stop_evt.set()
        if t is not None:
            t.join(timeout=30)
        recording["active"] = False
        recording["gen"] += 1
        _schedule_idle_close()
        file_rec.update(active=False, paused=False, thread=None, stop=None)
        state["mode"] = "idle"
        overlay.update(visible=False, file=False, paused=False)
        play_beep(440, 0.15, "stop")
        set_tray(False, "Ready")
        log.info(f"[file] recording stopped ({reason}), file closed: {path}")

    def toggle_file_pause():
        if state["mode"] != "file":
            return
        file_rec["paused"] = not file_rec["paused"]
        overlay["paused"] = bool(file_rec["paused"])
        log.info("[file] paused" if file_rec["paused"] else "[file] resumed")

    def on_file_hotkey(event=None):
        try:
            if state["mode"] == "file":
                stop_file_recording("hotkey")
            elif state["mode"] == "idle":
                start_file_recording()
        except Exception:
            log.exception("on_file_hotkey failed — hotkeys kept alive")

    def _foreground_info():
        """pid / exe / title of the window the paste will land in (diagnostics)."""
        try:
            import ctypes
            from ctypes import wintypes
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            hwnd = u32.GetForegroundWindow()
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            n = u32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            exe = "?"
            h = k32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
            if h:
                try:
                    b = ctypes.create_unicode_buffer(260)
                    size = wintypes.DWORD(260)
                    if k32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(size)):
                        exe = b.value.rsplit("\\", 1)[-1]
                finally:
                    k32.CloseHandle(h)
            return f"pid={pid.value} exe={exe} title={buf.value!r}"
        except Exception as e:
            return f"<unknown: {e}>"

    def paste_text(text):
        """Paste text at the cursor position. Saves/restores the clipboard.

        The keys are sent from a WORKER thread, never from the hotkey callback:
        the `keyboard` library dispatches its own hook on that thread, so a
        synthetic Ctrl+V sent from inside the callback is dropped — the text
        reached the clipboard but never the target window.
        """
        import pyperclip

        log.info(f"Paste target: {_foreground_info()}")
        saved = None
        try:
            saved = pyperclip.paste()
        except Exception as e:
            log.warning(f"Clipboard read failed (non-text data?) — will not restore: {e}")

        lcid = paste_lcid()
        copied = False
        how = "none"
        try:
            if (PASTE_FORMAT or "auto") != "text":
                copied = clipboard_set_rich(text, lcid, PASTE_FORMAT)
                if copied:
                    how = "html+text"
            if not copied:
                copied = bool(lcid) and clipboard_set_text(text, lcid)
                if copied:
                    how = "text+locale"
            if not copied:
                pyperclip.copy(text)
                copied = True
                how = "pyperclip"
                if lcid:
                    log.warning("clipboard locale not set — Word/Outlook may spell-check the text as English")
        except Exception as e:
            log.error(f"clipboard copy failed: {e}")
        got = clipboard_get_text() if copied else None
        if got is None or got.strip() != text.strip():
            log.error(f"paste aborted: clipboard is locked or holds foreign text "
                      f"(got {0 if got is None else len(got)} chars, want {len(text)})")
            play_beep(220, 0.25)
            set_tray(False, "Clipboard busy")
            return
        log.info(f"paste: via {how} (format={PASTE_FORMAT}), {len(text)} chars, lcid={lcid}")
        time.sleep(0.05)

        def _send_and_restore():
            try:
                keyboard.press("ctrl")
                time.sleep(0.03)
                keyboard.press("v")
                time.sleep(0.03)
                keyboard.release("v")
                time.sleep(0.02)
                keyboard.release("ctrl")
                log.info("Ctrl+V sent (worker thread).")
            except Exception as e:
                log.error(f"keyboard Ctrl+V failed: {e}")
                try:
                    import pyautogui
                    pyautogui.hotkey("ctrl", "v")
                    log.info("pyautogui Ctrl+V sent.")
                except Exception as e2:
                    log.error(f"pyautogui fallback failed: {e2}")

            time.sleep(0.7)
            try:
                if saved is None:
                    log.warning("Clipboard not restored (previous content unreadable) — dictated text stays in the clipboard.")
                else:
                    pyperclip.copy(saved)
                    log.info("Clipboard restored.")
            except Exception as e:
                log.warning(f"Clipboard restore failed: {e}")

        threading.Thread(target=_send_and_restore, daemon=True).start()

    # ── Hotkey handlers ─────────────────────────────────────
    def on_press(event):
        # Continuous mode → stop and transcribe
        if state["mode"] == "continuous":
            stop_and_transcribe()
            state["mode"] = "idle"
            return

        # Normal push-to-talk start
        if state["mode"] == "idle":
            warm = _stream_warm()
            if warm:
                play_beep(880, 0.10, "start")   # audio already flows — beep right now
            if not ensure_stream():
                return  # no mic at all — tray already says so
            start_recording(cue_beep=not warm)
            state["mode"] = "ptt"

    def on_release(event):
        # Release = transcribe immediately (no double-press wait)
        if state["mode"] != "ptt":
            return
        state["mode"] = "idle"
        stop_and_transcribe()

    def on_continuous(event):
        # CONTINUOUS_HOTKEY toggles continuous: record until pressed again
        if state["mode"] == "continuous":
            stop_and_transcribe()
            state["mode"] = "idle"
        else:
            if state["mode"] == "idle":
                warm = _stream_warm()
                if warm:
                    play_beep(880, 0.10, "start")   # audio already flows — beep right now
                if not ensure_stream():
                    return
                start_recording(cue_beep=not warm)
            state["mode"] = "continuous"
            log.info("Continuous mode activated.")

    def on_history(event):
        # HISTORY_KEY re-pastes dictations; each further press goes one step back
        items = history["items"]
        if not items:
            log.info("History is empty.")
            return
        i = history["index"] % len(items)
        text = items[len(items) - 1 - i]
        history["index"] = i + 1
        log.info(f"History paste ({i + 1}/{len(items)} back): {text[:60]}")
        paste_text(text)

    # ── Mic level overlay ───────────────────────────────────
    # Thin always-on-top bar bottom-right: green grows with voice level,
    # red on clipping. Fed by audio_callback via overlay["level"].
    def overlay_loop():
        import tkinter as tk
        BAR_W, BAR_H = 160, 12
        BTN_W, BTN_H = 34, 22
        GAP, PAD = 4, 4
        FILE_W = PAD + BTN_W + GAP + BTN_W + GAP + BAR_W + PAD     # 240
        BAR_X = PAD + BTN_W + GAP + BTN_W + GAP                    # 80
        BAR_Y = (BTN_H - BAR_H) // 2                               # 5
        cy = BTN_H // 2
        x_pp = PAD
        x_stop = PAD + BTN_W + GAP

        root = tk.Tk()
        root.overrideredirect(True)  # no title bar/border
        root.attributes("-topmost", True)
        canvas = tk.Canvas(root, width=BAR_W, height=BAR_H, bg="#1c1c1c", highlightthickness=0)
        canvas.pack()

        bar = canvas.create_rectangle(0, 0, 0, BAR_H, fill="#39d353", width=0)

        # file mode: button 1 = ▶ (resume) / ‖ (pause), button 2 = ■ (finish)
        pp_bg = canvas.create_rectangle(x_pp, 0, x_pp + BTN_W, BTN_H, fill="#2d333b", width=0, state="hidden")
        play = canvas.create_polygon(x_pp + 6, cy - 5, x_pp + 6, cy + 5, x_pp + 15, cy,
                                     fill="#6e7681", width=0, state="hidden")
        pb1 = canvas.create_rectangle(x_pp + 21, cy - 5, x_pp + 24, cy + 5,
                                      fill="#6e7681", width=0, state="hidden")
        pb2 = canvas.create_rectangle(x_pp + 27, cy - 5, x_pp + 30, cy + 5,
                                      fill="#6e7681", width=0, state="hidden")
        stop_bg = canvas.create_rectangle(x_stop, 0, x_stop + BTN_W, BTN_H,
                                          fill="#3a1d1d", width=0, state="hidden")
        stop_sq = canvas.create_rectangle(x_stop + BTN_W // 2 - 5, cy - 5,
                                          x_stop + BTN_W // 2 + 5, cy + 5,
                                          fill="#f85149", width=0, state="hidden")
        btns = (pp_bg, play, pb1, pb2, stop_bg, stop_sq)

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        ui = {"file": False}
        shown = {"v": False}

        def apply_mode(is_file):
            ui["file"] = is_file
            if is_file:
                canvas.config(width=FILE_W, height=BTN_H)
                root.geometry(f"{FILE_W}x{BTN_H}+{sw - FILE_W - 24}+{sh - BTN_H - 96}")
                for it in btns:
                    canvas.itemconfigure(it, state="normal")
                canvas.coords(bar, BAR_X, BAR_Y, BAR_X, BAR_Y + BAR_H)
            else:
                canvas.config(width=BAR_W, height=BAR_H)
                root.geometry(f"{BAR_W}x{BAR_H}+{sw - BAR_W - 24}+{sh - BAR_H - 96}")
                for it in btns:
                    canvas.itemconfigure(it, state="hidden")
                canvas.coords(bar, 0, 0, 0, BAR_H)

        def on_click(ev):
            if not ui["file"] or not overlay.get("file"):
                return
            if x_pp <= ev.x <= x_pp + BTN_W:
                toggle_file_pause()
            elif x_stop <= ev.x <= x_stop + BTN_W:
                stop_file_recording("Stop button")

        canvas.bind("<Button-1>", on_click)

        def tick():
            # speech rms ~0.05-0.15 -> scale x8 so normal voice fills the bar
            lvl = min(1.0, overlay["level"] * 8.0)
            want = bool(overlay.get("file"))
            if want != ui["file"]:
                apply_mode(want)
            if ui["file"]:
                canvas.coords(bar, BAR_X, BAR_Y, BAR_X + int(BAR_W * lvl), BAR_Y + BAR_H)
                paused = bool(overlay.get("paused"))
                canvas.itemconfigure(play, fill="#6e7681" if paused else "#ffffff")
                for it in (pb1, pb2):
                    canvas.itemconfigure(it, fill="#ffffff" if paused else "#6e7681")
            else:
                canvas.coords(bar, 0, 0, int(BAR_W * lvl), BAR_H)
            canvas.itemconfigure(bar, fill="#f85149" if lvl >= 0.98 else "#39d353")
            if overlay["visible"] and not shown["v"]:
                root.deiconify()
                root.attributes("-topmost", True)
                shown["v"] = True
            elif not overlay["visible"] and shown["v"]:
                root.withdraw()
                shown["v"] = False
            root.after(50, tick)

        apply_mode(False)
        root.withdraw()
        tick()
        root.mainloop()

    def _run_overlay():
        try:
            overlay_loop()
        except Exception as e:
            log.warning(f"Overlay failed (app continues without it): {e}")

    if OVERLAY_ENABLED:
        threading.Thread(target=_run_overlay, daemon=True).start()

    # ── Mic opens on demand ─────────────────────────────────
    # Do NOT keep a stream open at startup: WDM-KS capture is exclusive and an
    # idle VoiceButton would block Bitrix/other apps from the microphone.
    # ensure_stream() opens the best mic on each F9 press; stop_and_transcribe
    # closes it again.

    # Bind hotkeys — wrapped so an exception in a hook callback (which runs
    # in the keyboard listener thread and would otherwise be silently swallowed)
    # logs its entry and error instead of killing the hotkeys.
    def _safe_hotkey(name, fn):
        def _wrapped(event=None):
            try:
                log.info(f"[hotkey] {name}")
                fn(event)
            except Exception as e:
                log.error(f"Hotkey handler {name} failed: {e}", exc_info=True)
        return _wrapped

    def register_hotkeys():
        """(Re)bind the four hotkeys to the current HOTKEY / CONTINUOUS_HOTKEY /
        HISTORY_KEY / FILE_HOTKEY. A single key goes through keyboard.on_press_key,
        a combo (ctrl+shift+f9) through bind_combo_hotkey()."""
        try:
            keyboard.unhook_all()
        except Exception:
            pass

        def _bind(name, down, up=None):
            if not name:
                return
            if "+" in name:
                try:
                    bind_combo_hotkey(name, down, up)
                except Exception as e:
                    log.error(f"Hotkey '{name}' not registered: {e}")
                return
            try:
                keyboard.on_press_key(name, down, suppress=False)
                if up:
                    keyboard.on_release_key(name, up, suppress=False)
            except Exception as e:
                log.error(f"Hotkey '{name}' not registered: {e}")

        _bind(HOTKEY, _safe_hotkey("ptt-press", on_press), _safe_hotkey("ptt-release", on_release))
        _bind(CONTINUOUS_HOTKEY, _safe_hotkey("continuous", on_continuous))
        _bind(HISTORY_KEY, _safe_hotkey("history", on_history))
        _bind(FILE_HOTKEY, _safe_hotkey("file", on_file_hotkey))

    register_hotkeys()

    log.info(f"Ready. Hold {HOTKEY.upper()} to record, {CONTINUOUS_HOTKEY.upper()} toggles continuous, "
             f"{HISTORY_KEY.upper()} pastes history, {FILE_HOTKEY.upper()} records to a .tsc file.")

    def _choose_hotkeys(icon, item):
        """Tray → Hotkeys…: pick new keys in a dialog, save them to the ini and
        rebind the hooks at once (no restart — the model stays loaded)."""
        def _ask():
            global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, FILE_HOTKEY
            try:
                keyboard.unhook_all()   # a key pressed in the dialog must not start a recording
            except Exception:
                pass
            try:
                picked = show_hotkey_dialog({"ptt": HOTKEY, "continuous": CONTINUOUS_HOTKEY,
                                             "history": HISTORY_KEY, "file": FILE_HOTKEY})
                if picked:
                    HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, FILE_HOTKEY = (
                        picked["ptt"], picked["continuous"], picked["history"], picked["file"])
                    for k in ("ptt", "continuous", "history", "file"):
                        _save_ini_setting("hotkeys", k, picked[k])
                    log.info(f"Hotkeys changed: {HOTKEY} / {CONTINUOUS_HOTKEY} / {HISTORY_KEY} / {FILE_HOTKEY}")
            except Exception:
                log.exception("Hotkey dialog failed")
            register_hotkeys()
            try:
                if icon_ref["icon"]:
                    icon_ref["icon"].menu = build_menu()
            except Exception:
                pass
        threading.Thread(target=_ask, daemon=True).start()

    # ── Tray menu ───────────────────────────────────────────
    # Find model cache path for info display
    cache_display = MODEL_CACHE_DIR or str(Path.home() / ".cache" / "huggingface" / "hub")

    def on_exit(icon, item):
        log.info("Exiting...")
        try:
            if state["mode"] == "file":
                stop_file_recording("exit")
        except Exception:
            log.exception("Could not finish the file recording on exit")
        try:
            s = stream_ref["stream"]
            if s is not None:
                s.stop()
                s.close()
        except Exception:
            pass
        keyboard.unhook_all()
        icon.stop()

    def _make_history_paster(idx):
        def _paste(icon, item):
            if idx < len(history["items"]):
                paste_text(history["items"][idx])
        return _paste

    def _restart_app(icon):
        """Spawn a replacement instance and exit this one. No hook race:
        the new instance binds hotkeys only after its model has loaded."""
        try:
            flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            if getattr(sys, "frozen", False):
                cmd = [sys.executable]
                app_dir = os.path.dirname(os.path.abspath(sys.executable))
            else:
                # Running as a .py script (pythonw voicebutton.py): relaunch the
                # SAME script. A bare [sys.executable] starts an empty interpreter
                # that exits instantly, so the app would just vanish on restart.
                cmd = [sys.executable, os.path.abspath(__file__)]
                app_dir = os.path.dirname(os.path.abspath(__file__))
            env = os.environ.copy()
            # PyInstaller onefile passes _PYI_* variables (and often PATH/TCL_LIBRARY
            # entries inside the current _MEI temp dir) to the real Python child.
            # A restarted exe that inherits them reuses THIS process's _MEI; when we
            # exit, our bootloader deletes it and the new instance dies with
            # ImportError: cannot import name '_imaging' from PIL (or _tkinter).
            # Strip them so the new process extracts its own fresh _MEI.
            for k in list(env):
                if k.startswith("_PYI_"):
                    env.pop(k, None)
            mei = getattr(sys, "_MEIPASS", "") or ""
            if mei:
                ml = mei.lower()
                if "PATH" in env:
                    env["PATH"] = os.pathsep.join(
                        p for p in env["PATH"].split(os.pathsep) if ml not in p.lower())
                for k in list(env):
                    if k != "PATH" and ml in str(env.get(k, "")).lower():
                        env.pop(k, None)
            subprocess.Popen(cmd, creationflags=flags, cwd=app_dir, env=env)
        except Exception as e:
            log.error(f"Restart failed: {e} — change applies on next manual start")
            return False
        on_exit(icon, None)
        return True

    def _make_ini_switch(section, key, value):
        """Tray-click handler: save a setting to voicebutton.ini, restart to apply."""
        def _switch(icon, item):
            log.info(f"Config switch: [{section}] {key} = {value!r}, restarting...")
            try:
                _save_ini_setting(section, key, value)
            except Exception as e:
                log.error(f"Config save failed: {e}")
                return
            _restart_app(icon)
        return _switch

    def _make_beep_toggle(which):
        """Tray checkbox: switch the start/stop beep on/off live and persist it."""
        def _toggle(icon, item):
            global BEEP_START, BEEP_STOP
            if which == "start":
                BEEP_START = not BEEP_START
                value = BEEP_START
                _save_ini_setting("feedback", "beep_start", "true" if value else "false")
            else:
                BEEP_STOP = not BEEP_STOP
                value = BEEP_STOP
                _save_ini_setting("feedback", "beep_stop", "true" if value else "false")
            log.info(f"Beep {which} -> {'on' if value else 'off'}")
            try:
                update_history_menu()  # rebuild the menu so the tick refreshes
            except Exception:
                pass
        return _toggle

    def build_beep_menu():
        items = [
            pystray.MenuItem(f"Master (ini sound): {'on' if SOUND_FEEDBACK else 'off'}",
                             None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Beep at record start", _make_beep_toggle("start"),
                             checked=lambda item: BEEP_START, enabled=SOUND_FEEDBACK),
            pystray.MenuItem("Beep at record stop", _make_beep_toggle("stop"),
                             checked=lambda item: BEEP_STOP, enabled=SOUND_FEEDBACK),
        ]
        return items

    def build_mic_menu():
        """One entry per physical mic — deduplicated across host APIs.

        A USB mic shows up once per host API (MME names are truncated — e.g.
        "Jabra EVOLV" vs the full "Jabra EVOLVE 20 MS"), so endpoints are grouped
        by their model string and only the best (WDM-KS-first) one is kept.
        Junk endpoints (remap / primary driver / line-in) are hidden.
        """
        _junk = ("переназнач", "remap", "первичный драйвер", "primary sound",
                 "vb-audio", "cable", "virtual", "vdvad", "steam")

        def _is_line(name):
            ln = name.strip().lower()
            return ln.startswith("линия") or ln.startswith("line ")

        def _prio(i):
            try:
                n = sd.query_hostapis(sd.query_devices(i)["hostapi"])["name"]
            except Exception:
                return 99
            return {"Windows WDM-KS": 0, "Windows WASAPI": 1,
                    "Windows DirectSound": 2, "MME": 3}.get(n, 99)

        try:
            devs = sd.query_devices()
        except Exception:
            devs = []

        infos = []
        for i, d in enumerate(devs):
            if d["max_input_channels"] <= 0:
                continue
            if any(b in d["name"].lower() for b in _junk) or _is_line(d["name"]):
                continue
            infos.append([i, d["name"], _mic_model(d["name"])])

        # canonical model = the longest model string this one is a prefix of
        # (merges truncated MME names: "jabra evolv" -> "jabra evolve 20 ms")
        models = sorted({m for _, _, m in infos}, key=len, reverse=True)

        def _canon(m):
            for M in models:
                if M.startswith(m):
                    return M
            return m

        groups = {}
        for i, name, m in infos:
            groups.setdefault(_canon(m), []).append((i, name))

        reps = []
        for lst in groups.values():
            lst.sort(key=lambda t: (_prio(t[0]), t[0]))
            # best endpoint's name, cleaned: the WDM-KS hands-free name carries a
            # driver path and CRLF — saving that to the ini broke the file and
            # the menu showed "@System32\drivers\bthhfenum.sy"
            reps.append(_pretty_mic_name(lst[0][1]))
        reps.sort(key=str.lower)

        items = [pystray.MenuItem(f"Current: {mic_state['name']}", None, enabled=False)]
        if mic_state["is_default"]:
            items.append(pystray.MenuItem("System default (current)", None, enabled=False))
        else:
            items.append(pystray.MenuItem("System default", _make_ini_switch("audio", "mic", "")))
        items.append(pystray.Menu.SEPARATOR)
        for name in reps:
            if name == mic_state["name"] and not mic_state["is_default"]:
                items.append(pystray.MenuItem(name[:48] + "  (current)", None, enabled=False))
            else:
                items.append(pystray.MenuItem(name[:48], _make_ini_switch("audio", "mic", name)))
        return items

    def _release_mic(icon, item):
        """Tray → «Освободить микрофон»: close the held mic stream right now
        instead of waiting for [audio] keep_open to expire (a Bluetooth headset
        goes back to A2DP/music and other apps can use the mic again)."""
        was_open = stream_ref.get("stream") is not None or beep_out.get("stream") is not None
        try:
            if state["mode"] == "file":
                stop_file_recording("release-mic")
            elif state["mode"] in ("ptt", "continuous"):
                stop_and_transcribe()
                state["mode"] = "idle"
        except Exception:
            log.exception("Release mic: stopping the recording failed")
        close_stream()
        set_tray(False, "Ready")
        log.info("Mic released from the tray" if was_open else "Release mic: nothing was open")

    def build_menu():
        items = [
            pystray.MenuItem(f"VoiceButton — {engine.describe()} (CPU)", None, enabled=False),
            pystray.MenuItem(f"{HOTKEY.upper()} hold = talk, {CONTINUOUS_HOTKEY.upper()} = continuous", None, enabled=False),
            pystray.MenuItem(f"{HISTORY_KEY.upper()} = paste from history ({HISTORY_SIZE} last)", None, enabled=False),
            pystray.MenuItem(f"{FILE_HOTKEY.upper()} = record transcription to a file (transcribations)", None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        if history["items"]:
            sub = []
            for pos, txt in enumerate(reversed(history["items"])):
                label = txt if len(txt) <= 50 else txt[:50] + "..."
                sub.append(pystray.MenuItem(label, _make_history_paster(len(history["items"]) - 1 - pos)))
            items.append(pystray.MenuItem("History", pystray.Menu(*sub)))
            items.append(pystray.Menu.SEPARATOR)
        items += [
            pystray.MenuItem("Microphone", pystray.Menu(*build_mic_menu())),
            pystray.MenuItem("Освободить микрофон", _release_mic,
                             enabled=lambda item: stream_ref.get("stream") is not None
                             or beep_out.get("stream") is not None),
            pystray.MenuItem("Hotkeys…", _choose_hotkeys),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Beeps", pystray.Menu(*build_beep_menu())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Cache: {cache_display}", None, enabled=False),
            pystray.MenuItem(f"Log: {LOG_FILE}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", on_exit),
        ]
        return pystray.Menu(*items)

    def update_history_menu():
        if icon_ref["icon"]:
            try:
                icon_ref["icon"].menu = build_menu()
            except Exception as e:
                log.warning(f"History menu update failed: {e}")

    tooltip = f"VoiceButton — {engine.describe()} (CPU)"

    icon = pystray.Icon(
        "VoiceButton",
        mic_icon(False),
        tooltip,
        menu=build_menu(),
    )
    icon_ref["icon"] = icon

    icon.run()  # blocks — main loop


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        wavs = [a for a in sys.argv[1:] if not a.startswith("--")]
        sys.exit(run_selftest(wavs))
    # A tray-less crash used to be invisible — the app just vanished (pythonw
    # has no console). Log the traceback and show a dialog before exiting.
    try:
        main()
    except SystemExit:
        raise
    except BaseException as _fatal:
        import traceback
        log.error("FATAL: " + traceback.format_exc())
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f"VoiceButton не запустился:\n\n{_fatal}\n\nПолный лог:\n{LOG_FILE}",
                "VoiceButton — ошибка",
                0x10,
            )
        except Exception:
            pass
        raise
