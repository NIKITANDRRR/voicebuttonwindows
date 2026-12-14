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
import re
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
# Recognition engine. "auto": GigaAM on a machine without NVIDIA (it matches
# Whisper medium on Russian at ~20x lower CPU latency), Whisper on CUDA.
# "gigaam" / "whisper" force one. The CPU release build patches this to "gigaam".
ENGINE = "auto"
GIGAAM_MODEL = "gigaam-v4-e2e-rnnt"  # onnx-asr model: Russian + English, punctuation built in
GIGAAM_QUANT = "int8"       # int8 (~255 MB): bench texts identical to fp32, ~30% faster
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
SOUND_FEEDBACK = True       # beep on record start/stop
OVERLAY_ENABLED = True      # mic level bar overlay while recording

# Initial prompt gives Whisper a hint to add punctuation in Russian.
# Without it, Whisper often omits commas and periods in dictation.
INITIAL_PROMPT = "Привет, как дела? Это пример текста с запятыми, точками и вопросительными знаками."

# Domain terms the recognizer tends to mangle (company names, jargon).
# Appended to the initial prompt — fixes e.g. "Metronics" for "Метраникс".
VOCABULARY = ["Метраникс", "Метран", "ПГ Метран", "КМ", "ЧЗ", "ЧЦЗ", "ТЭО", "ТФВС", "САКВ", "САК", "ФИО", "артикул"]

# Known mishearings of domain terms, repaired after transcription (GigaAM has
# no prompt to hint terms the way Whisper does, so rare abbreviations come out
# mangled). Keys are lowercase; extend via ini [prompt] fix = wrong=Right, ...
TERM_FIXES = {
    "скв": "САКВ", "сакаве": "САКВ",
    "тфлс": "ТФВС", "тфс": "ТФВС",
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
    global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, HISTORY_SIZE, INITIAL_PROMPT, VOCABULARY, MODEL_CACHE_DIR
    global SOUND_FEEDBACK, OVERLAY_ENABLED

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
    if _mic:
        MIC_DEVICE = _mic

    HOTKEY = parser.get("hotkeys", "ptt", fallback=HOTKEY).strip().lower()
    CONTINUOUS_HOTKEY = parser.get("hotkeys", "continuous", fallback=CONTINUOUS_HOTKEY).strip().lower()
    HISTORY_KEY = parser.get("hotkeys", "history", fallback=HISTORY_KEY).strip().lower()
    HISTORY_SIZE = parser.getint("hotkeys", "history_size", fallback=HISTORY_SIZE)

    SOUND_FEEDBACK = parser.getboolean("feedback", "sound", fallback=SOUND_FEEDBACK)
    OVERLAY_ENABLED = parser.getboolean("feedback", "overlay", fallback=OVERLAY_ENABLED)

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


_WORD_SPLIT = re.compile(r"([а-яёА-ЯЁa-zA-Z0-9]+)")


def apply_term_fixes(text):
    """Restore domain terms in a transcription.

    - multi-word VOCABULARY terms: case-insensitive phrase match -> canonical
    - single-word VOCABULARY terms: exact case-insensitive word match ->
      canonical spelling ("метраникс" -> "Метраникс", "сакв" -> "САКВ")
    - TERM_FIXES: known mishearings ("скв" -> "САКВ")

    Deliberately NO fuzzy matching: "артикула" is a valid word form, not a
    misspelled "артикул", and fuzzy repair rewrites meaning.
    """
    if not text:
        return text
    for term in VOCABULARY:
        if " " in term.strip():
            text = re.sub(r"(?<!\w)" + re.escape(term.strip()) + r"(?!\w)",
                          lambda _match, canon=term: canon, text, flags=re.IGNORECASE)
    canon = {_norm_word(t): t for t in VOCABULARY if " " not in t.strip()}
    return "".join(TERM_FIXES.get(_norm_word(tok)) or canon.get(_norm_word(tok)) or tok
                   for tok in _WORD_SPLIT.split(text) if tok)


# ── Speech segmentation for GigaAM ──────────────────────

def speech_spans(audio, min_silence_ms=3000):
    """Speech spans [(start, end), ...] in samples, from Silero VAD — the model
    faster-whisper already ships. GigaAM has no VAD of its own and invents
    words on pure silence (7 s of room noise came out as "Спасибо."), so the
    recording is cut into utterances first and silence never reaches the model.
    Only pauses of 3 s or more split: GigaAM keeps a whole thought in context
    and rides out thinking pauses (2.5 s tested clean), whereas cutting at
    1 s let a breath at a chunk edge come out as "Okay.". [] = no speech.
    """
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return [(s["start"], s["end"]) for s in get_speech_timestamps(
        audio, VadOptions(min_silence_duration_ms=min_silence_ms,
                          min_speech_duration_ms=300, speech_pad_ms=150))]


def _join_utterances(parts):
    """Join utterances that were split at pauses. A pause of a second or more
    reads as a sentence boundary, so it gets a period unless the model already
    closed the sentence (matches what Whisper's VAD pipeline produces)."""
    if not parts:
        return ""
    text = parts[0]
    for part in parts[1:]:
        text += (" " if text[-1] in ".!?…" else ". ") + part
    return text


PAUSE_S = 1.0  # a silent gap this long between words reads as a sentence boundary
_PUNCT_NEXT = ",.;:!?…"


def _capitalize_token(token):
    """' мы' -> ' Мы' (GigaAM tokens are char-level with a leading space)."""
    for i, ch in enumerate(token):
        if ch.isalpha():
            return token[:i] + ch.upper() + token[i + 1:]
    return token


def punctuate_pauses(result, min_pause_s=PAUSE_S):
    """Put sentence breaks where the speaker actually stopped.

    GigaAM writes one flowing line even across a long pause ("...в работе мы
    подняли сервис"). `result` is onnx-asr's TimestampedResult (tokens with
    frame timestamps); a silent gap of min_pause_s or more becomes ". " plus a
    capital letter — unless the model already placed punctuation there, so
    "придётся, [pause] видимо" stays as is.
    """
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
            pending_cap = not capitalized.strip()  # whitespace token: keep waiting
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
        # NOTE: faster-whisper is LAZY — model.transcribe() returns a generator;
        # the encoder/decoder (and CUDA kernel init) only run when it is
        # iterated. Without the loop below this warms nothing.
        segments, _ = self.model.transcribe(
            np.zeros(SAMPLE_RATE, dtype=np.float32),
            language=LANGUAGE, beam_size=1, vad_filter=False)
        for _ in segments:  # consume the generator -> force a real forward pass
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
    """GigaAM via onnxruntime on CPU: Russian + English, punctuation built in.
    On the bench set it matched Whisper medium with ~20x less CPU time."""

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
    """ENGINE "auto" -> GigaAM on CPU, Whisper on CUDA; an explicit value wins."""
    if ENGINE == "auto":
        return "gigaam" if device == "cpu" else "whisper"
    return ENGINE


# A build whose default engine is GigaAM is the CPU release: it ships without
# the CUDA runtime, so Whisper there must stay on CPU. Captured BEFORE the ini
# is read (the ini may switch engines without changing the build).
CPU_BUILD = ENGINE == "gigaam"

_load_config_file()


# ── Helper functions ─────────────────────────────────────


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


def resolve_compute_type(device):
    # int8_float16: 3.4x faster than float16 on GTX 16xx with equal quality
    # (bench 25.11: 18s speech -> 1.7s vs 5.5s, texts identical or better)
    if COMPUTE_TYPE != "auto":
        return COMPUTE_TYPE
    return "int8_float16" if device == "cuda" else "int8"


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


def show_loading_window(model_size, downloading, download_gb=None):
    """Show a centered loading window with indeterminate progress bar.

    model_size is the display label ("Whisper medium", "GigaAM-v4-e2e-rnnt");
    download_gb overrides MODEL_DOWNLOAD_GB for labels that are not keys there.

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

    if downloading:
        dl_gb = MODEL_DOWNLOAD_GB.get(model_size, "?") if download_gb is None else download_gb
        line1 = f"Downloading {model_size} model (~{dl_gb} GB)"
        line2 = "First run only — please wait."
    else:
        line1 = f"Loading {model_size} model..."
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

    win = show_loading_window(f"Whisper {model_size}", downloading)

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

def gigaam_dir(model_name):
    """MODEL_CACHE_DIR subfolder for the GigaAM model; None = HF default cache
    (the same ~/.cache/huggingface/hub the Whisper models live in)."""
    return os.path.join(MODEL_CACHE_DIR, model_name) if MODEL_CACHE_DIR else None


def is_gigaam_cached(model_name):
    """True when the GigaAM model files are already local (cache dir or HF cache)."""
    try:
        from onnx_asr.model_specs import create_asr_resolver
        create_asr_resolver(model_name, local_dir=gigaam_dir(model_name)).resolve_model(
            quantization=GIGAAM_QUANT)
        return True
    except Exception:
        return False


def _load_gigaam(model_name):
    """onnxruntime CPU session for the GigaAM model (downloads it on first run)."""
    import onnxruntime as rt
    import onnx_asr
    so = rt.SessionOptions()
    so.log_severity_level = 3  # no ORT warnings in a windowed tray app
    so.inter_op_num_threads = 1
    kwargs = dict(quantization=GIGAAM_QUANT, sess_options=so)
    if gigaam_dir(model_name):
        kwargs["path"] = gigaam_dir(model_name)
    return onnx_asr.load_model(model_name, **kwargs)


def load_gigaam_with_ui(model_name):
    """Load GigaAM with the loading window. Same contract as load_model_with_ui:
    error dialog + sys.exit(1) on failure."""
    label = model_name.replace("gigaam", "GigaAM")
    size_gb = MODEL_DOWNLOAD_GB.get(model_name)
    downloading = not is_gigaam_cached(model_name)
    if downloading:
        log.info(f"First run — downloading {model_name} (~{size_gb} GB)...")
    else:
        log.info(f"Loading cached model '{model_name}'...")
    win = show_loading_window(label, downloading, download_gb=size_gb)
    result = {"model": None, "error": None}

    def _load():
        try:
            result["model"] = _load_gigaam(model_name)
        except Exception as e:
            result["error"] = e
            log.error(f"GigaAM load error: {e}")
        finally:
            win.after(0, win.destroy())

    threading.Thread(target=_load, daemon=True).start()
    win.mainloop()
    if result["error"] is not None:
        show_error_dialog("VoiceButton — Error",
                          f"Failed to load {model_name}:\n{result['error']}")
        sys.exit(1)
    log.info("Model loaded.")
    return result["model"]


def build_engine(device, compute_type, headless=False):
    """Load and warm up the recognition engine for this machine.

    headless=True (selftest) loads without any window and lets errors propagate;
    otherwise a load failure shows an error dialog and exits, as before.
    """
    global MODEL_SIZE
    if resolve_engine(device) == "whisper":
        if not headless and not is_model_cached(MODEL_SIZE) and not _ini_has_model_size():
            # First run on a new machine: pick a model BEFORE the default one
            # downloads (fresh machine, nothing cached, nothing chosen in ini yet).
            log.info("First run: showing model chooser (nothing cached, no ini choice).")
            chosen = show_model_chooser()
            if chosen:
                MODEL_SIZE = chosen
                try:
                    _save_ini_setting("model", "size", chosen)
                except Exception as e:
                    log.warning(f"Could not save model choice to ini: {e}")
        if headless:
            from faster_whisper import WhisperModel
            kwargs = dict(device=device, compute_type=compute_type)
            if MODEL_CACHE_DIR:
                kwargs["download_root"] = MODEL_CACHE_DIR
            model = WhisperModel(MODEL_SIZE, **kwargs)
        else:
            model = load_model_with_ui(MODEL_SIZE, device, compute_type, MODEL_CACHE_DIR)
        engine = WhisperEngine(model)
    else:
        engine = GigaAMEngine(_load_gigaam(GIGAAM_MODEL) if headless
                              else load_gigaam_with_ui(GIGAAM_MODEL))

    # Warm up so the first real dictation is not slow (first transcribe triggers
    # CUDA kernel init / lazy loading — used to cost ~10s).
    try:
        t0 = time.time()
        engine.warmup()
        log.info(f"Engine {engine.describe()} ready, warmed up in {time.time() - t0:.1f}s")
    except Exception as e:
        if headless:
            raise
        log.error(f"Warmup failed: {e}")
    return engine


# ── Microphone input (any device) ────────────────────────

def resample_to(audio, sr_in, sr_out=SAMPLE_RATE):
    """Band-limited (FFT) resampling for devices that cannot open at 16 kHz."""
    if sr_in == sr_out or len(audio) == 0:
        return audio
    n_out = int(round(len(audio) * sr_out / sr_in))
    spectrum = np.fft.rfft(audio)
    out_spec = np.zeros(n_out // 2 + 1, dtype=spectrum.dtype)
    keep = min(len(spectrum), len(out_spec))
    out_spec[:keep] = spectrum[:keep]
    return (np.fft.irfft(out_spec, n_out) * (n_out / len(audio))).astype(np.float32)


def open_input_stream(dev, callback):
    """Open a started 16 kHz mono float32 input stream on dev (None = system
    default). Returns (stream, sample_rate).

    Nearly every device accepts that directly (PortAudio converts rate and
    channels). The unusual ones get fallbacks, in order: stereo-only (2 ch,
    mixed down in the callback), no float32 (int16), no 16 kHz (native rate,
    resampled after the recording). Re-raises the last error when nothing
    opens — the caller then tries the system default instead.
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
    return resample_to(audio, sr)


def run_selftest(wav_paths, engine=None, device=None):
    """`voicebutton.exe --selftest [wav...]` — headless check of a build.

    Loads the engine exactly like startup (no windows, tray, hotkeys or
    single-instance lock, so it runs while VoiceButton itself is running),
    transcribes the WAVs or 1 s of silence, writes
    %TEMP%\\voicebutton-selftest.json and returns 0 on success. A green build
    log proves nothing about runtime DLLs (the cuBLAS lesson) — this does.
    --engine gigaam|whisper and --device cpu|cuda override the config, so one
    machine can check both paths.
    """
    global ENGINE, DEVICE
    if engine:
        ENGINE = engine
    if device:
        DEVICE = device
    out = Path(tempfile.gettempdir()) / "voicebutton-selftest.json"
    report = {"config": str(CONFIG_FILE), "ok": False, "results": []}
    try:
        device = resolve_device()
        engine = build_engine(device, resolve_compute_type(device), headless=True)
        report.update(engine=engine.describe(), device=device)
        clips = [(Path(p).name, _read_wav16(p)) for p in wav_paths]
        if not clips:
            clips = [("silence-1s", np.zeros(SAMPLE_RATE, dtype=np.float32))]
        for name, audio in clips:
            t0 = time.time()
            text = engine.transcribe(audio)
            report["results"].append({"file": name, "dur_s": round(len(audio) / SAMPLE_RATE, 2),
                                      "time_s": round(time.time() - t0, 3), "text": text})
        report["ok"] = True
    except Exception as e:
        log.exception("Selftest failed")
        report["error"] = repr(e)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    out.write_text(text, encoding="utf-8")
    if sys.stdout:  # None in the windowed exe
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        print(text + f"\nReport: {out}")
    return 0 if report["ok"] else 1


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

    # Resolve device/compute: "auto" → detect GPU, explicit config wins
    device = resolve_device()
    compute_type = resolve_compute_type(device)


    # Load the engine (first-run model chooser, VRAM check, loading window, warmup)
    engine = build_engine(device, compute_type)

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
    mic_state = {"dev": None, "name": "System default", "ok": False, "is_default": True}
    stream_ref = {"stream": None, "samplerate": SAMPLE_RATE}

    # ── State ───────────────────────────────────────────────
    recording = {"active": False, "frames": [], "lock": threading.Lock()}
    # mode: "idle" | "ptt" (push-to-talk, waiting for release) | "continuous"
    state = {"mode": "idle"}
    # Last N dictations: items (newest last), index = how far back HISTORY_KEY went
    history = {"items": [], "index": 0}
    # Mic level overlay: level fed by the audio callback, visible flag by start/stop
    overlay = {"level": 0.0, "visible": False}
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
            block = indata
            # unusual devices (see open_input_stream): int16 samples or more
            # than one channel -> mono float32; the normal path is a plain copy
            if block.dtype != np.float32:
                block = block.astype(np.float32) / 32768.0
            if block.ndim > 1 and block.shape[1] > 1:
                block = block.mean(axis=1, keepdims=True)
            recording["frames"].append(np.array(block, copy=True))
            # feed the level bar (portaudio thread: only cheap math here)
            overlay["level"] = float(np.sqrt(np.mean(block[:, 0] ** 2)))

    def play_beep(freq, dur=0.12):
        """Non-blocking beep; a worker thread so winsound never stalls the hook."""
        if not SOUND_FEEDBACK:
            return

        def _b():
            try:
                import winsound
                winsound.Beep(freq, int(dur * 1000))
            except Exception:
                pass

        threading.Thread(target=_b, daemon=True).start()

    def ensure_stream():
        """(Re)open the input stream on the best mic available RIGHT NOW.

        Called at startup and before each recording start. If the preferred
        mic (ini [audio] mic) is gone — unplugged USB, disconnected
        Bluetooth — falls back to the system default input; when it comes
        back, it is picked up again. If NO input device opens at all, the
        app stays alive and the tray tooltip says so. Never raises.
        Returns True if a working stream exists.
        """
        want, want_name = resolve_mic(MIC_DEVICE)
        # physical device the stream should be bound to right now:
        # the preferred one, or the CURRENT system default (it may have
        # been changed in Windows while the app is running)
        try:
            eff = want if want is not None else sd.default.device[0]
        except Exception:
            eff = None
        cur = stream_ref["stream"]
        if (cur is not None and mic_state["ok"] and mic_state["dev"] == eff
                and getattr(cur, "active", True)):
            return True

        # swap (or first open): preferred device first, then system default
        candidates = [want, None] if want is not None else [None]
        last_err = None
        for dev in candidates:
            try:
                s, sr = open_input_stream(dev, audio_callback)
            except Exception as e:
                last_err = e
                continue
            # success: replace the old stream
            if cur is not None:
                try:
                    cur.stop()
                    cur.close()
                except Exception:
                    pass
            stream_ref["stream"] = s
            stream_ref["samplerate"] = sr
            mic_state["ok"] = True
            if dev is None:
                mic_state["is_default"] = True
                try:
                    mic_state["dev"] = sd.default.device[0]
                    mic_state["name"] = sd.query_devices(mic_state["dev"])["name"]
                except Exception:
                    mic_state["dev"] = None
                    mic_state["name"] = "System default"
            else:
                mic_state["is_default"] = False
                mic_state["dev"] = dev
                mic_state["name"] = want_name
            if MIC_DEVICE and want is None:
                log.warning(f"Mic '{MIC_DEVICE}' not found — using system default input")
            elif mic_state["is_default"]:
                log.info(f"Mic: system default input #{mic_state['dev']} ({mic_state['name']})")
            else:
                log.info(f"Mic matched: #{mic_state['dev']} {mic_state['name']}")
            if sr != SAMPLE_RATE:
                log.info(f"Mic opened at {sr} Hz — recordings are resampled to {SAMPLE_RATE} Hz")
            return True

        # nothing opened — keep the app alive, tell the user via the tray
        mic_state["ok"] = False
        log.error(f"No working microphone found: {last_err}")
        set_tray(False, "No microphone found")
        return False

    def start_recording():
        recording["active"] = True
        recording["frames"] = []
        overlay["visible"] = True
        play_beep(880, 0.10)
        set_tray(True, "Recording...")
        log.info("● Recording...")

    def stop_and_transcribe():
        recording["active"] = False
        overlay["visible"] = False
        play_beep(440, 0.15)
        set_tray(False, "Transcribing...")
        log.info("Transcribing...")

        # This function runs inside the keyboard-hook callback thread.
        # An uncaught exception here kills that thread: the tray icon keeps
        # living but ALL hotkeys stop responding (seen in the wild: missing
        # cuBLAS DLL made the very first F9 fatal). Never let errors escape.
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
            if stream_ref["samplerate"] != SAMPLE_RATE:
                audio = resample_to(audio, stream_ref["samplerate"])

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

            t0 = time.time()
            text = engine.transcribe(audio)
            log.info(f">> {text}  [{time.time() - t0:.2f}s]")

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

    def paste_text(text):
        """Paste text at cursor position. Saves/restores clipboard."""
        import pyperclip

        try:
            saved = pyperclip.paste()
        except Exception:
            saved = None

        pyperclip.copy(text)
        time.sleep(0.05)

        try:
            keyboard.press("ctrl")
            keyboard.press("v")
            keyboard.release("v")
            keyboard.release("ctrl")
            log.info("Ctrl+V sent.")
        except Exception as e:
            log.error(f"keyboard Ctrl+V failed: {e}")
            try:
                import pyautogui
                pyautogui.hotkey("ctrl", "v")
            except Exception as e2:
                log.error(f"pyautogui fallback failed: {e2}")

        def _restore():
            time.sleep(0.3)
            try:
                if saved is not None:
                    pyperclip.copy(saved)
            except Exception:
                pass

        threading.Thread(target=_restore, daemon=True).start()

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

        W, H = 160, 12
        root = tk.Tk()
        root.overrideredirect(True)  # no title bar/border
        root.attributes("-topmost", True)
        canvas = tk.Canvas(root, width=W, height=H, bg="#1c1c1c", highlightthickness=0)
        canvas.pack()
        bar = canvas.create_rectangle(0, 0, 0, H, fill="#39d353", width=0)

        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{W}x{H}+{sw - W - 24}+{sh - H - 96}")

        shown = {"v": False}

        def tick():
            # speech rms ~0.05-0.15 -> scale x8 so normal voice fills the bar
            lvl = min(1.0, overlay["level"] * 8.0)
            w = int(W * lvl)
            canvas.coords(bar, 0, 0, w, H)
            canvas.itemconfigure(bar, fill="#f85149" if lvl >= 0.98 else "#39d353")
            if overlay["visible"] and not shown["v"]:
                root.deiconify()
                root.attributes("-topmost", True)
                shown["v"] = True
            elif not overlay["visible"] and shown["v"]:
                root.withdraw()
                shown["v"] = False
            root.after(50, tick)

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

    # ── Start audio stream ──────────────────────────────────
    # Opens the best mic available right now; re-checked before every
    # recording (see ensure_stream). Failure here does NOT kill the app.
    ensure_stream()

    # Bind hotkeys
    keyboard.on_press_key(HOTKEY, on_press, suppress=False)
    keyboard.on_release_key(HOTKEY, on_release, suppress=False)
    keyboard.on_press_key(CONTINUOUS_HOTKEY, on_continuous, suppress=False)
    keyboard.on_press_key(HISTORY_KEY, on_history, suppress=False)

    log.info(f"Ready. Hold {HOTKEY.upper()} to record, {CONTINUOUS_HOTKEY.upper()} toggles continuous, "
             f"{HISTORY_KEY.upper()} pastes history.")

    # ── Tray menu ───────────────────────────────────────────
    # Find model cache path for info display
    cache_display = MODEL_CACHE_DIR or str(Path.home() / ".cache" / "huggingface" / "hub")

    def on_exit(icon, item):
        log.info("Exiting...")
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
            subprocess.Popen([sys.executable], creationflags=flags)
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

    def _toggle_beeps(icon, item):
        """Checkbox: instantly mute/unmute record beeps; persists to ini (no restart)."""
        global SOUND_FEEDBACK
        SOUND_FEEDBACK = not SOUND_FEEDBACK
        log.info(f"Sound feedback toggled: {'ON' if SOUND_FEEDBACK else 'OFF'}")
        try:
            _save_ini_setting("feedback", "sound", "true" if SOUND_FEEDBACK else "false")
        except Exception as e:
            log.error(f"Config save failed: {e}")
        try:
            icon.menu = build_menu()
        except Exception:
            pass

    def build_engine_menu():
        """Engine submenu: what is running now + switch to the other one (restarts)."""
        where = "CPU" if engine.kind == "gigaam" else device.upper()
        items = [pystray.MenuItem(f"Current: {engine.describe()} ({where})", None, enabled=False)]
        offers = (
            ("gigaam", f"GigaAM {GIGAAM_MODEL.split('-e2e')[0].replace('gigaam-', 'v')}"
                       " — Russian + English, CPU, fastest"),
            ("whisper", "Whisper — any language, GPU or CPU"),
        )
        for kind, label in offers:
            items.append(pystray.MenuItem(label + ("  (current)" if kind == engine.kind else ""),
                                          _make_ini_switch("model", "engine", kind),
                                          enabled=kind != engine.kind))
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
        """Items for the Microphone submenu: current device + pick from the list."""
        items = [pystray.MenuItem(f"Current: {mic_state['name']}", None, enabled=False)]
        if mic_state["is_default"]:
            items.append(pystray.MenuItem("System default (current)", None, enabled=False))
        else:
            items.append(pystray.MenuItem("System default", _make_ini_switch("audio", "mic", "")))
        items.append(pystray.Menu.SEPARATOR)
        try:
            devs = sd.query_devices()
        except Exception:
            devs = []
        for i, d in enumerate(devs):
            if d["max_input_channels"] <= 0:
                continue
            name = d["name"]
            # mark by NAME: device indices shift when mics are unplugged
            if name == mic_state["name"] and not mic_state["is_default"]:
                items.append(pystray.MenuItem(name[:48] + "  (current)", None, enabled=False))
            else:
                items.append(pystray.MenuItem(name[:48], _make_ini_switch("audio", "mic", name)))
        return items

    def build_menu():
        items = [
            pystray.MenuItem("VoiceButton", None, enabled=False),
            pystray.MenuItem(f"{HOTKEY.upper()} hold = talk, {CONTINUOUS_HOTKEY.upper()} = continuous", None, enabled=False),
            pystray.MenuItem(f"{HISTORY_KEY.upper()} = paste from history ({HISTORY_SIZE} last)", None, enabled=False),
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
        if engine.kind == "whisper":  # model picker is Whisper-only; GigaAM has one model
            items.append(pystray.MenuItem("Model", pystray.Menu(*build_model_menu())))
        items += [
            pystray.MenuItem("Microphone", pystray.Menu(*build_mic_menu())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Beeps (start/stop)", _toggle_beeps,
                             checked=lambda item: SOUND_FEEDBACK),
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
        sys.exit(run_selftest(wavs, engine=_opt("--engine"), device=_opt("--device")))
    main()
