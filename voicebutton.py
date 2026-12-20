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
MODEL_SIZE = "medium"       # tiny/base/small/medium/large-v2/large-v3
# Recognition engine. "auto": GigaAM on a machine without NVIDIA, Whisper on
# CUDA. "gigaam" / "whisper" force one (the CPU release is built with gigaam).
ENGINE = "auto"
GIGAAM_MODEL = "gigaam-v4-e2e-rnnt"  # onnx-asr model: Russian + English, punctuation built in
GIGAAM_QUANT = "int8"       # int8 (~255 MB)
DEVICE = "auto"             # "auto" (detect GPU), "cuda" or "cpu"
COMPUTE_TYPE = "auto"       # "auto" (float16 on GPU, int8 on CPU) or explicit
SAMPLE_RATE = 16000         # whisper expects 16kHz
MIC_DEVICE = None           # None = system default input (works on ANY machine), or substring match e.g. "Jabra"
LANGUAGE = "ru"             # "ru" = force Russian, "auto" = detect
BEAM_SIZE = 5               # beam search width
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

# Initial prompt gives Whisper a hint to add punctuation in Russian.
# Without it, Whisper often omits commas and periods in dictation.
INITIAL_PROMPT = "Привет, как дела? Это пример текста с запятыми, точками и вопросительными знаками."

# Domain terms the recognizer tends to mangle (company names, jargon).
# Appended to the initial prompt — fixes e.g. "Metronics" for "Метраникс".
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

# Model info — used for VRAM checks and first-run download messages.
# VRAM includes model weights + inference overhead (beam search, KV cache).
VRAM_MIN_GB = {
    "tiny": 1,
    "base": 1,
    "small": 2,
    "medium": 5,
    "large-v2": 10,
    "large-v3": 10,
}
# Approximate download size (ctranslate2 float16 format).
MODEL_DOWNLOAD_GB = {
    "tiny": 0.07,
    "base": 0.14,
    "small": 0.30,
    "medium": 1.5,
    "large-v2": 3.0,
    "large-v3": 3.0,
    "gigaam-v4-e2e-rnnt": 0.26,
}
# Where to store downloaded models. None = HuggingFace default:
#   Windows: C:\Users\<user>\.cache\huggingface\hub\
#   Linux:   ~/.cache/huggingface/hub/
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
# Optional per-machine overrides, so repo code and installed copies
# never diverge: work laptop can run small/cpu while home PC runs
# medium/cuda — same code, different ini. See voicebutton.ini.example.
CONFIG_FILE = Path(
    sys.executable if getattr(sys, "frozen", False) else __file__
).with_suffix(".ini")


def _load_config_file():
    global MODEL_SIZE, DEVICE, COMPUTE_TYPE, BEAM_SIZE, LANGUAGE, MIC_DEVICE
    global ENGINE, GIGAAM_MODEL, TERM_FIXES
    global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, HISTORY_SIZE, FILE_HOTKEY
    global INITIAL_PROMPT, VOCABULARY, MODEL_CACHE_DIR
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

    MODEL_SIZE = parser.get("model", "size", fallback=MODEL_SIZE)
    DEVICE = parser.get("model", "device", fallback=DEVICE).lower()
    COMPUTE_TYPE = parser.get("model", "compute", fallback=COMPUTE_TYPE).lower()
    _engine = parser.get("model", "engine", fallback=ENGINE).strip().lower()
    if _engine in ("auto", "gigaam", "whisper"):
        ENGINE = _engine
    else:
        log.warning(f"Unknown engine '{_engine}' in {CONFIG_FILE} — keeping '{ENGINE}'")
    GIGAAM_MODEL = parser.get("model", "gigaam", fallback=GIGAAM_MODEL).strip() or GIGAAM_MODEL
    BEAM_SIZE = parser.getint("model", "beam", fallback=BEAM_SIZE)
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

    _prompt = parser.get("prompt", "initial_prompt", fallback="").strip()
    if _prompt:
        INITIAL_PROMPT = _prompt
    _terms = parser.get("prompt", "terms", fallback="").strip()
    if _terms:
        VOCABULARY = [t.strip() for t in _terms.split(",") if t.strip()]
    _fix = parser.get("prompt", "fix", fallback="").strip()
    if _fix:
        TERM_FIXES = {**TERM_FIXES, **parse_term_fixes(_fix)}

    _cache = parser.get("model", "cache_dir", fallback="").strip()
    if _cache:
        MODEL_CACHE_DIR = _cache


def build_initial_prompt():
    """Punctuation sample + domain terms, within Whisper's ~224-token prompt budget."""
    prompt = INITIAL_PROMPT.strip()
    if VOCABULARY:
        prompt += " Термины: " + ", ".join(VOCABULARY) + "."
    return prompt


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


# ── Speech segmentation for GigaAM ──────────────────────

def speech_spans(audio, min_silence_ms=3000):
    """Speech spans [(start, end), ...] in samples, from Silero VAD (shipped
    with faster-whisper). GigaAM invents words on pure silence, so silence
    never reaches the model. Only pauses >= 3 s split: GigaAM keeps a whole
    thought in context and rides out thinking pauses."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return [(s["start"], s["end"]) for s in get_speech_timestamps(
        audio, VadOptions(min_silence_duration_ms=min_silence_ms,
                          min_speech_duration_ms=300, speech_pad_ms=150))]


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


# ── Recognition engines ─────────────────────────────────

class WhisperEngine:
    """faster-whisper: CUDA (int8_float16) or CPU (int8), any language."""

    kind = "whisper"

    def __init__(self, model):
        self.model = model

    def describe(self):
        return f"Whisper {MODEL_SIZE}"

    def warmup(self):
        # faster-whisper is LAZY — iterate the generator to force a forward pass.
        segments, _ = self.model.transcribe(
            np.zeros(SAMPLE_RATE, dtype=np.float32),
            language=LANGUAGE, beam_size=1, vad_filter=False)
        for _ in segments:
            pass

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(
            audio,
            language=LANGUAGE,
            beam_size=BEAM_SIZE,
            vad_filter=True,
            initial_prompt=build_initial_prompt(),
            vad_parameters=dict(
                min_silence_duration_ms=300,
                speech_pad_ms=200,
            ),
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


class GigaAMEngine:
    """GigaAM via onnxruntime on CPU: Russian + English, punctuation built in."""

    kind = "gigaam"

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


def resolve_engine(device):
    """ENGINE 'auto' -> GigaAM on CPU, Whisper on CUDA; explicit value wins."""
    if ENGINE == "auto":
        return "gigaam" if device == "cpu" else "whisper"
    return ENGINE


# A build whose default engine is GigaAM is the CPU release: it ships without
# the CUDA runtime, so Whisper there must stay on CPU. Captured BEFORE the ini
# is read (the ini may switch engines without changing the build).
CPU_BUILD = ENGINE == "gigaam"

_load_config_file()


# ── Helper functions ─────────────────────────────────────


def resample_to(audio, src_rate, dst_rate=SAMPLE_RATE):
    """Resample mono float32 audio (no scipy in the venv).

    LOCAL (30.11): the built-in HD Audio mic refuses 16 kHz in every host API
    (MME error 11 / WASAPI "Invalid sample rate"), so we record at the device's
    native rate and band-limit down to 16 kHz here. FFT keeps the spectrum below
    the new Nyquist, which is what Whisper expects.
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


def detect_device():
    """Auto-detect best device. Returns (device, compute_type).

    Checks if CUDA is available via ctranslate2 (the backend faster-whisper uses).
    Falls back to CPU if no NVIDIA driver/CUDA toolkit is installed.
    """
    try:
        import ctranslate2
        cuda_count = ctranslate2.get_cuda_device_count()
        if cuda_count > 0:
            log.info(f"CUDA detected ({cuda_count} device(s)) — using GPU")
            return ("cuda", "float16")
        else:
            log.warning("No CUDA device found via ctranslate2 — falling back to CPU")
            return ("cpu", "int8")
    except Exception as e:
        log.warning(f"CUDA check failed ({e}) — falling back to CPU")
        return ("cpu", "int8")


def resolve_device():
    """DEVICE config -> "cuda" / "cpu". The CPU release ships without the CUDA
    runtime, so it never picks CUDA even on a machine that has an NVIDIA GPU."""
    if DEVICE != "auto":
        log.info(f"Device from config: {DEVICE}")
        return DEVICE
    if CPU_BUILD:
        log.info("CPU build — device forced to cpu")
        return "cpu"
    return detect_device()[0]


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


def get_vram_mb():
    """Get GPU VRAM in MB via nvidia-smi. Returns None if unavailable."""
    try:
        kwargs = {"capture_output": True, "text": True, "timeout": 5}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            **kwargs,
        )
        if result.returncode == 0 and result.stdout.strip():
            return int(result.stdout.strip().split("\n")[0])
    except Exception:
        pass
    return None


def recommend_model():
    """Pick a Whisper size that fits the local hardware. Returns (size, reason)."""
    vram = get_vram_mb()
    if vram is None:
        return ("small", "no NVIDIA GPU — small on CPU int8")
    gb = vram / 1024
    if gb >= 10:
        return ("large-v3", f"{gb:.0f} GB VRAM — large-v3 fits")
    if gb >= 5:
        return ("medium", f"{gb:.0f} GB VRAM — medium fits")
    if gb >= 2.5:
        return ("small", f"{gb:.0f} GB VRAM — small fits")
    return ("base", f"{gb:.0f} GB VRAM — base fits")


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


def _ini_has_model_size():
    """True if voicebutton.ini has an active (uncommented) model size — i.e. the user already picked one."""
    try:
        import configparser
        parser = configparser.ConfigParser()
        if not CONFIG_FILE.exists() or not parser.read(CONFIG_FILE, encoding="utf-8"):
            return False
        return parser.has_option("model", "size")
    except Exception:
        return False


def show_model_chooser():
    """First-run model picker with GPU advice. Returns chosen size or None (keep default).

    Shown BEFORE the default model downloads, so a fresh machine with a weak GPU
    doesn't pull 1.5 GB of medium first.
    """
    import tkinter as tk
    from tkinter import ttk

    rec, reason = recommend_model()
    vram = get_vram_mb()
    sizes = ("tiny", "base", "small", "medium", "large-v2", "large-v3")

    root = tk.Tk()
    root.title("VoiceButton — choose model")
    W, H = 480, 330
    root.resizable(False, False)
    root.update_idletasks()
    x = (root.winfo_screenwidth() - W) // 2
    y = (root.winfo_screenheight() - H) // 2
    root.geometry(f"{W}x{H}+{x}+{y}")

    tk.Label(root, text="Choose a Whisper model", font=("Segoe UI", 12, "bold")).pack(pady=(14, 4))
    tk.Label(root, text=f"Your hardware: {reason}", font=("Segoe UI", 10), fg="gray").pack()

    choice = {"size": None}
    var = tk.StringVar(value=rec)

    frame = tk.Frame(root)
    frame.pack(pady=8, fill="x")
    for s in sizes:
        need = VRAM_MIN_GB.get(s, 0)
        ok = vram is None or vram >= need * 1024
        mark = "  ★ recommended" if s == rec else ""
        label = f"{s}{mark}   — {need} GB VRAM, ~{MODEL_DOWNLOAD_GB.get(s, '?')} GB download"
        rb = tk.Radiobutton(
            frame, text=label, variable=var, value=s,
            state=tk.NORMAL if ok else tk.DISABLED,
            anchor="w", justify="left",
        )
        rb.pack(fill="x", padx=14, pady=1)

    def _ok():
        choice["size"] = var.get()
        root.destroy()

    def _default():
        root.destroy()  # keep code default

    btns = tk.Frame(root)
    btns.pack(pady=(2, 12))
    ttk.Button(btns, text="OK", command=_ok).pack(side="left", padx=6)
    ttk.Button(btns, text="Use default", command=_default).pack(side="left", padx=6)

    root.protocol("WM_DELETE_WINDOW", _default)
    root.mainloop()
    return choice["size"]


def is_model_cached(model_size):
    """Check if the Whisper model is already downloaded."""
    cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
    if not cache_dir.exists():
        return False
    pattern = f"faster-whisper-{model_size}"
    for d in cache_dir.iterdir():
        if pattern in d.name.lower():
            # Verify actual model files exist (not just a partial download)
            if list(d.rglob("model.bin")) or list(d.rglob("*.safetensors")):
                return True
    return False


def show_error_dialog(title, message):
    """Show a tkinter error dialog."""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, message)
    root.destroy()


def show_loading_window(model_size, downloading, engine="Whisper", label=None):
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

    eng = f"{engine} " if engine else ""
    shown = label or f"{eng}{model_size}"
    if downloading:
        dl_gb = MODEL_DOWNLOAD_GB.get(model_size, "?")
        try:
            dl_txt = (f"~{dl_gb} GB ≈ {int(round(float(dl_gb) * 1024))} MB"
                      if float(dl_gb) < 1 else f"~{dl_gb} GB")
        except (TypeError, ValueError):
            dl_txt = f"~{dl_gb} GB"
        line1 = f"Downloading {shown} model ({dl_txt})"
        line2 = "First run only — please wait."
    else:
        line1 = f"Loading {shown} model..."
        line2 = ""

    lbl1 = tk.Label(root, text=line1, font=("Segoe UI", 12, "bold"))
    lbl1.pack(pady=(30, 5))
    if line2:
        lbl2 = tk.Label(root, text=line2, font=("Segoe UI", 10), fg="gray")
        lbl2.pack(pady=(0, 15))
    else:
        lbl2 = tk.Label(root, text="", font=("Segoe UI", 10))
        lbl2.pack(pady=(0, 15))

    progress = ttk.Progressbar(root, mode="indeterminate", length=360)
    progress.pack(pady=(0, 20))
    progress.start(12)

    root.update()
    return root


def load_model_with_ui(model_size, device, compute_type, download_root):
    """Load Whisper model with VRAM check + loading window.

    Shows an error dialog and calls sys.exit(1) on failure.
    """
    # ── Step 1: VRAM check ──
    if device == "cuda":
        vram = get_vram_mb()
        required_gb = VRAM_MIN_GB.get(model_size, 0)
        if vram is not None and vram < required_gb * 1024:
            vram_gb = vram / 1024
            show_error_dialog(
                "VoiceButton — Not Enough VRAM",
                f"Whisper {model_size} requires ~{required_gb} GB VRAM.\n"
                f"Your GPU has {vram_gb:.0f} GB.\n\n"
                f"Pick a smaller model: tray menu → Model → choose one\n"
                f"marked ★ (recommended for your GPU).",
            )
            log.error(f"VRAM check failed: {vram_gb:.1f} GB < {required_gb} GB required")
            sys.exit(1)
        elif vram is not None:
            log.info(f"VRAM check OK: {vram / 1024:.1f} GB available, {required_gb} GB required")
        else:
            log.warning("Could not query VRAM — proceeding without check")

    # ── Step 2: Check if model needs downloading ──
    downloading = not is_model_cached(model_size)

    # ── Step 3: Show loading window ──
    if downloading:
        log.info(f"First run — downloading model '{model_size}' (~{MODEL_DOWNLOAD_GB.get(model_size, '?')} GB)...")
    else:
        log.info(f"Loading cached model '{model_size}'...")

    win = show_loading_window(model_size, downloading)

    # ── Step 4: Load in background thread ──
    result = {"model": None, "error": None}

    def _load():
        try:
            kwargs = dict(device=device, compute_type=compute_type)
            if download_root:
                kwargs["download_root"] = download_root
            result["model"] = __import__("faster_whisper").WhisperModel(model_size, **kwargs)
        except Exception as e:
            result["error"] = e
            log.error(f"Model load error: {e}")
        finally:
            win.after(0, win.destroy)

    threading.Thread(target=_load, daemon=True).start()
    win.mainloop()  # blocks until window is destroyed

    # ── Step 5: Check result ──
    if result["error"]:
        err_str = str(result["error"])
        show_error_dialog(
            "VoiceButton — Error",
            f"Failed to load Whisper {model_size}:\n{err_str}",
        )
        sys.exit(1)

    log.info("Model loaded.")
    return result["model"]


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
    if MODEL_CACHE_DIR and gigaam_dir(model_name):
        cands.append(gigaam_dir(model_name))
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


def run_selftest(wav_paths, engine_override=None, device_override=None):
    """`voicebutton-cpu.exe --selftest [wav...]` — headless engine check.

    Loads the engine like startup (no windows, tray, hotkeys or single-instance
    lock, so it also runs while the app is running), transcribes the WAVs or
    1 s of silence, writes %TEMP%\\voicebutton-selftest.json and returns 0 on
    success. --engine gigaam|whisper and --device cpu|cuda override the config.
    """
    global ENGINE, DEVICE
    if engine_override:
        ENGINE = engine_override
    if device_override:
        DEVICE = device_override
    out = Path(tempfile.gettempdir()) / "voicebutton-selftest.json"
    report = {"config": str(CONFIG_FILE), "ok": False, "results": []}
    try:
        device = resolve_device()
        kind = resolve_engine(device)
        if kind == "whisper":
            from faster_whisper import WhisperModel
            kwargs = dict(device=device,
                          compute_type="int8_float16" if device == "cuda" else "int8")
            if MODEL_CACHE_DIR:
                kwargs["download_root"] = MODEL_CACHE_DIR
            eng = WhisperEngine(WhisperModel(MODEL_SIZE, **kwargs))
        else:
            eng = GigaAMEngine(_load_gigaam(GIGAAM_MODEL))
        report.update(engine=eng.describe(), device=device)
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
    global MODEL_SIZE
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

    # Resolve device/compute: "auto" → detect GPU, explicit config wins
    device = resolve_device()
    if COMPUTE_TYPE == "auto":
        # int8_float16: 3.4x faster than float16 on GTX 16xx with equal quality
        # (bench 25.11: 18s speech -> 1.7s vs 5.5s, texts identical or better)
        compute_type = "int8_float16" if device == "cuda" else "int8"
    else:
        compute_type = COMPUTE_TYPE

    # Choose and load the engine. GigaAM on CPU (unless forced to Whisper);
    # Whisper on CUDA (or when forced via [model] engine = whisper).
    engine_kind = resolve_engine(device)
    if engine_kind == "whisper":
        # First run on a new machine: pick a model BEFORE the default one
        # downloads (fresh machine, nothing cached, nothing chosen in ini yet).
        if not is_model_cached(MODEL_SIZE) and not _ini_has_model_size():
            log.info("First run: showing model chooser (nothing cached, no ini choice).")
            chosen = show_model_chooser()
            if chosen:
                MODEL_SIZE = chosen
                try:
                    _save_ini_setting("model", "size", chosen)
                except Exception as e:
                    log.warning(f"Could not save model choice to ini: {e}")
        # Load model (with VRAM check + loading window)
        model = load_model_with_ui(MODEL_SIZE, device, compute_type, MODEL_CACHE_DIR)
        engine = WhisperEngine(model)
    else:
        engine = GigaAMEngine(load_gigaam_with_ui(GIGAAM_MODEL))

    # Warm up so the first real dictation is not slow (first transcribe
    # triggers CUDA kernel init / lazy loading — used to cost ~10s).
    try:
        t0 = time.time()
        engine.warmup()
        log.info(f"Engine {engine.describe()} ready, warmed up in {time.time() - t0:.1f}s")
    except Exception as e:
        log.error(f"Warmup failed: {e}")

    # Show notification if running on CPU (no NVIDIA driver)
    if device == "cpu":
        cpu_nag = True
    else:
        cpu_nag = False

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

    def play_beep(freq, dur=0.12, kind=None):
        """Non-blocking beep; a worker thread so winsound never stalls the hook.

        kind: "start" | "stop" | None — start/stop can be switched off on their
        own (tray → Beeps, or [feedback] beep_start / beep_stop in the ini).
        """
        enabled = SOUND_FEEDBACK and (BEEP_START if kind == "start" else
                                      BEEP_STOP if kind == "stop" else True)
        if not enabled:
            log.info(f"Beep ({kind or 'generic'}) is off — skipped")
            return

        def _b():
            try:
                import winsound
                winsound.Beep(freq, int(dur * 1000))
            except Exception:
                pass

        threading.Thread(target=_b, daemon=True).start()

    def _rates_for(dev):
        """Sample rates to try for a device, best first: 16 kHz (what Whisper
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

    def ensure_stream():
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

        _skip = ("переназнач", "remap", "vb-audio", "cable", "virtual", "steam")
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
                        if d["max_input_channels"] > 0:
                            dflt_pref = [(dflt, d["name"])]
                except Exception:
                    dflt_pref = []
        others = [(i, n) for (i, n) in inputs
                  if i not in [p[0] for p in pref] and i not in [p[0] for p in dflt_pref]]
        others.sort(key=lambda t: (_api_prio(t[0]), t[0]))

        cands = pref + dflt_pref + [(None, "System default")] + others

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
    def _arm_start_cue():
        """Beep "start" once the first audio block actually arrives.

        A Bluetooth Hands-Free mic opens its stream instantly but delivers the
        first samples 0.7-2.5 s later; an immediate beep sounds into the void
        and the first word is lost. The cue thread also logs the delay.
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
            play_beep(880, 0.10, "start")

        threading.Thread(target=_cue, daemon=True, name="vb-start-cue").start()

    def start_recording():
        recording["first"].clear()
        recording["frames"] = []
        recording["active"] = True
        overlay["visible"] = True
        set_tray(True, "Recording...")
        log.info("● Recording...")
        _arm_start_cue()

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
            # bring it down to Whisper's 16 kHz before transcribing.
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
        _arm_start_cue()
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
            if not ensure_stream():
                return  # no mic at all — tray already says so
            start_recording()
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
                if not ensure_stream():
                    return
                start_recording()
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
        def _wrapped(event):
            try:
                log.info(f"[hotkey] {name}")
                fn(event)
            except Exception as e:
                log.error(f"Hotkey handler {name} failed: {e}", exc_info=True)
        return _wrapped

    keyboard.on_press_key(HOTKEY, _safe_hotkey("ptt-press", on_press), suppress=False)
    keyboard.on_release_key(HOTKEY, _safe_hotkey("ptt-release", on_release), suppress=False)
    keyboard.on_press_key(CONTINUOUS_HOTKEY, _safe_hotkey("continuous", on_continuous), suppress=False)
    keyboard.on_press_key(HISTORY_KEY, _safe_hotkey("history", on_history), suppress=False)
    keyboard.on_press_key(FILE_HOTKEY, _safe_hotkey("file", on_file_hotkey), suppress=False)

    log.info(f"Ready. Hold {HOTKEY.upper()} to record, {CONTINUOUS_HOTKEY.upper()} toggles continuous, "
             f"{HISTORY_KEY.upper()} pastes history, {FILE_HOTKEY.upper()} records to a .tsc file.")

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

    def _make_model_switch(size):
        def _switch(icon, item):
            if size == MODEL_SIZE:
                return
            log.info(f"Model switch: {MODEL_SIZE} -> {size}")
            _make_ini_switch("model", "size", size)(icon, item)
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

    def build_model_menu():
        """Items for the Model submenu: GPU advice + model picker."""
        rec, reason = recommend_model()
        vram = get_vram_mb()
        items = [
            pystray.MenuItem(f"Current: Whisper {MODEL_SIZE} ({device})", None, enabled=False),
            pystray.MenuItem(f"GPU: {reason}", None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        for size in ("tiny", "base", "small", "medium", "large-v2", "large-v3"):
            need = VRAM_MIN_GB.get(size, 0)
            ok = vram is None or vram >= need * 1024
            mark = "  ★" if size == rec else ""
            label = f"{size}{mark}  ({need} GB VRAM, ~{MODEL_DOWNLOAD_GB.get(size, '?')} GB download)"
            if not ok:
                label += "  — not enough VRAM"
            items.append(pystray.MenuItem(label, _make_model_switch(size), enabled=ok and size != MODEL_SIZE))
        return items

    def build_mic_menu():
        """One entry per physical mic — deduplicated across host APIs.

        A USB mic shows up once per host API (MME names are truncated — e.g.
        "Jabra EVOLV" vs the full "Jabra EVOLVE 20 MS"), so endpoints are grouped
        by their model string and only the best (WDM-KS-first) one is kept.
        Junk endpoints (remap / primary driver / line-in) are hidden.
        """
        _junk = ("переназнач", "remap", "первичный драйвер", "primary sound",
                 "vb-audio", "cable", "virtual", "steam")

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

    def build_engine_menu():
        """Items for the Engine submenu (switch saves to ini and restarts)."""
        items = [
            pystray.MenuItem(f"Current: {engine.describe()} ({device})", None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        for kind, label in (("gigaam", "GigaAM-v4 (CPU)"),
                            ("whisper", f"Whisper {MODEL_SIZE}")):
            if engine.kind == kind:
                items.append(pystray.MenuItem(label + "  (current)", None, enabled=False))
            else:
                items.append(pystray.MenuItem(label, _make_ini_switch("model", "engine", kind)))
        return items

    def build_menu():
        items = [
            pystray.MenuItem("VoiceButton", None, enabled=False),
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
        items.append(pystray.MenuItem("Engine", pystray.Menu(*build_engine_menu())))
        if engine.kind == "whisper":  # Whisper model picker; GigaAM has one model
            items.append(pystray.MenuItem("Model", pystray.Menu(*build_model_menu())))
        items += [
            pystray.MenuItem("Microphone", pystray.Menu(*build_mic_menu())),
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

    tooltip = "VoiceButton — Ready"
    if engine.kind == "gigaam":
        tooltip = f"VoiceButton — {engine.describe()} (CPU)"
    elif cpu_nag:
        tooltip = "VoiceButton — CPU mode (no GPU)"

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
        args = sys.argv[1:]

        def _opt(flag):
            i = args.index(flag) if flag in args else -1
            return args[i + 1] if 0 <= i < len(args) - 1 else None

        valued = {i + d for f in ("--engine", "--device") if f in args
                  for i, d in ((args.index(f), 0), (args.index(f), 1))}
        wavs = [a for i, a in enumerate(args) if not a.startswith("--") and i not in valued]
        sys.exit(run_selftest(wavs, engine_override=_opt("--engine"),
                              device_override=_opt("--device")))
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
