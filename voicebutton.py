"""
VoiceButton — push-to-talk transcription via F9.

Hold F9 to record, release to transcribe and paste at cursor.
F10 toggles continuous mode — keeps recording until F10 pressed again.
F8 re-pastes one of the last N dictations.

Two transcription engines:
  * vulkan — whisper.cpp (whisper-server.exe from bin/), runs on ANY GPU via
    Vulkan: AMD, Intel and NVIDIA alike. Default when the files are present.
  * fw     — faster-whisper / CTranslate2. CUDA if available, otherwise CPU int8.
    Used as a fallback when the whisper.cpp bundle is missing or fails to start.

Audio is opened lazily, right before the recording starts, and closed right
after it. On machines where the Windows audio engine (shared mode) refuses
capture — common with endpoint security suites such as Kaspersky Endpoint
Security device control — the app falls back to WASAPI exclusive mode and then
to WDM-KS (kernel streaming), which bypass that layer. Captured audio is
resampled to 16 kHz for Whisper, so the stream may run at 48 kHz.

Settings are overridden per machine by voicebutton.ini next to the exe.
"""

import atexit
import io
import json
import logging
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path

import numpy as np

# ── Config (defaults; voicebutton.ini wins) ─────────────
ENGINE = "auto"             # auto | vulkan | fw
MODEL_SIZE = "large-v3"     # fw engine only: faster-whisper-<size> folder
VULKAN_MODEL = ""           # explicit .bin path; "" = auto-pick from models/
SERVER_PORT = 8179          # whisper-server port (127.0.0.1 only)
DEVICE = "auto"             # fw engine: auto | cuda | cpu
COMPUTE_TYPE = "auto"       # fw engine: auto | int8 | float16 | float32
CPU_THREADS = 0             # 0 = auto (physical cores, max 8)
BEAM_SIZE = 5
SAMPLE_RATE = 16000         # Whisper input rate
MIC_DEVICE = None           # None = system default; else substring of the name
MIC_MODE = "auto"           # auto | shared | exclusive
KEEP_OPEN_S = 0.0           # сколько секунд держать поток открытым после записи (0 = закрыть сразу)
LANGUAGE = "ru"             # "ru" | "auto"
HOTKEY = "f9"
CONTINUOUS_HOTKEY = "f10"
HISTORY_KEY = "f8"
FILE_HOTKEY = "f11"          # запись транскрибации в файл (transcribations\transc_*.tsc)
HISTORY_SIZE = 10
SOUND_FEEDBACK = True
OVERLAY_ENABLED = True
PASTE_LOCALE = "auto"      # auto = язык из [model] language; off | ru | en | uk | de | fr
PASTE_FORMAT = "auto"      # auto = CF_HTML+текст (язык и нулевая разрядка), text = только текст
MODEL_CACHE_DIR = None      # ini-only; defaults to <exe dir>/models
# ────────────────────────────────────────────────────────

INITIAL_PROMPT = ""   # пусто по умолчанию: пример-фраза эхом лезла в распознанный текст ("привет")
VOCABULARY = ["Метраникс", "Метран", "ПГ Метран", "КМ", "ЧЗ", "ТФВС", "САКВ", "САК", "ФИО", "артикул"]

APP_VERSION = "1.2.1"
APP_BUILD = "2026-12-20 14:40"      # штамп сборки: виден в логе, трее и --probe
APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CONFIG_FILE = APP_DIR / "voicebutton.ini"
LOOPBACK = ".".join(["127", "0", "0", "1"])
try:
    LOOPBACK6 = socket.getaddrinfo("localhost", 0, socket.AF_INET6)[0][4][0]
except OSError:               # IPv6 disabled — the server then binds all interfaces
    LOOPBACK6 = ""
BIN_DIR = APP_DIR / "bin"
LOG_FILE = os.path.join(tempfile.gettempdir(), "voicebutton.log")
LOG_MAX_BYTES = 1_048_576
LOG_BACKUP_COUNT = 3

log = logging.getLogger("voicebutton")
log.setLevel(logging.INFO)

from logging.handlers import RotatingFileHandler  # noqa: E402

_handler = RotatingFileHandler(LOG_FILE, maxBytes=LOG_MAX_BYTES,
                               backupCount=LOG_BACKUP_COUNT, encoding="utf-8")
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
log.addHandler(_handler)
log.propagate = False


# ── INI ─────────────────────────────────────────────────
def _load_config_file():
    global ENGINE, MODEL_SIZE, VULKAN_MODEL, SERVER_PORT, DEVICE, COMPUTE_TYPE
    global CPU_THREADS, BEAM_SIZE, LANGUAGE, MIC_DEVICE, MIC_MODE, KEEP_OPEN_S
    global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, FILE_HOTKEY, HISTORY_SIZE
    global INITIAL_PROMPT, VOCABULARY, MODEL_CACHE_DIR, SOUND_FEEDBACK, OVERLAY_ENABLED, PASTE_LOCALE, PASTE_FORMAT
    import configparser
    p = configparser.ConfigParser()
    if not CONFIG_FILE.exists():
        return
    try:
        if not p.read(CONFIG_FILE, encoding="utf-8"):
            log.warning(f"Config unreadable: {CONFIG_FILE}")
            return
    except Exception as e:
        log.warning(f"Config parse error: {e}")
        return
    log.info(f"Config loaded: {CONFIG_FILE}")

    ENGINE = p.get("model", "engine", fallback=ENGINE).strip().lower()
    MODEL_SIZE = p.get("model", "size", fallback=MODEL_SIZE).strip()
    VULKAN_MODEL = p.get("model", "file", fallback=VULKAN_MODEL).strip()
    SERVER_PORT = p.getint("model", "port", fallback=SERVER_PORT)
    DEVICE = p.get("model", "device", fallback=DEVICE).strip().lower()
    COMPUTE_TYPE = p.get("model", "compute", fallback=COMPUTE_TYPE).strip().lower()
    CPU_THREADS = p.getint("model", "threads", fallback=CPU_THREADS)
    BEAM_SIZE = p.getint("model", "beam", fallback=BEAM_SIZE)
    _lang = p.get("model", "language", fallback=LANGUAGE).strip().lower()
    LANGUAGE = "auto" if _lang in ("", "auto") else _lang
    _cache = p.get("model", "cache_dir", fallback="").strip()
    if _cache:
        globals()["MODEL_CACHE_DIR"] = _cache

    _mic = p.get("audio", "mic", fallback="").strip()
    if _mic:
        MIC_DEVICE = _mic
    MIC_MODE = p.get("audio", "mode", fallback=MIC_MODE).strip().lower()
    try:
        KEEP_OPEN_S = max(0.0, p.getfloat("audio", "keep_open", fallback=KEEP_OPEN_S))
    except ValueError:
        log.warning("Config [audio] keep_open: не число — игнорирую")

    HOTKEY = p.get("hotkeys", "ptt", fallback=HOTKEY).strip().lower()
    CONTINUOUS_HOTKEY = p.get("hotkeys", "continuous", fallback=CONTINUOUS_HOTKEY).strip().lower()
    HISTORY_KEY = p.get("hotkeys", "history", fallback=HISTORY_KEY).strip().lower()
    FILE_HOTKEY = p.get("hotkeys", "file", fallback=FILE_HOTKEY).strip().lower()
    HISTORY_SIZE = p.getint("hotkeys", "history_size", fallback=HISTORY_SIZE)

    SOUND_FEEDBACK = p.getboolean("feedback", "sound", fallback=SOUND_FEEDBACK)
    OVERLAY_ENABLED = p.getboolean("feedback", "overlay", fallback=OVERLAY_ENABLED)
    PASTE_LOCALE = p.get("paste", "locale", fallback=PASTE_LOCALE).strip().lower()
    PASTE_FORMAT = p.get("paste", "format", fallback=PASTE_FORMAT).strip().lower()

    _prompt = p.get("prompt", "initial_prompt", fallback="").strip()
    if _prompt:
        INITIAL_PROMPT = _prompt
    _terms = p.get("prompt", "terms", fallback="").strip()
    if _terms:
        VOCABULARY = [t.strip() for t in _terms.split(",") if t.strip()]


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
            in_section = stripped.lower() == f"[{section.lower()}]"
            out.append(line)
            continue
        if (in_section and not replaced and "=" in line and not stripped.startswith("#")
                and stripped.replace(" ", "").lower().startswith(key.lower() + "=")):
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
    log.info(f"Config saved: [{section}] {key} = {value!r} -> {CONFIG_FILE.name}")


_load_config_file()

MODEL_DIR = Path(MODEL_CACHE_DIR) if MODEL_CACHE_DIR else (APP_DIR / "models")
SERVER_EXE = BIN_DIR / "whisper-server.exe"


LCID_BY_LANG = {
    "ru": 0x0419, "uk": 0x0422, "en": 0x0409, "de": 0x0407, "fr": 0x040C,
    "es": 0x040A, "it": 0x0410, "pl": 0x0415, "kk": 0x043F, "tr": 0x041F,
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


def clipboard_set_text(text, lcid=None):
    """Put text on the clipboard together with CF_LOCALE.

    Office (Word, Outlook) takes the proofing language of pasted text from the
    clipboard's CF_LOCALE entry. pyperclip sets only CF_UNICODETEXT, so Windows
    reports no locale and Outlook tags Russian dictation as English — every word
    gets a red squiggle. CF_LOCALE = 0x0419 makes Outlook insert it as Russian.
    """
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

    opened = False
    for _ in range(10):
        if u32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        return False
    try:
        u32.EmptyClipboard()
        ok = bool(u32.SetClipboardData(CF_UNICODETEXT, h_text))
        if h_loc:
            u32.SetClipboardData(CF_LOCALE, h_loc)
        return ok
    finally:
        u32.CloseClipboard()


LANG_TAG = {"ru": "ru-RU", "uk": "uk-UA", "en": "en-US", "de": "de-DE", "fr": "fr-FR",
            "es": "es-ES", "it": "it-IT", "pl": "pl-PL", "kk": "kk-KZ", "tr": "tr-TR"}

NL = chr(13) + chr(10)


def clipboard_get_text():
    """Текст из буфера (CF_UNICODETEXT) или None, если буфер занят/пуст."""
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
    opened = False
    for _ in range(10):
        if u32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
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
    an explicit language (no red squiggles) and letter-spacing 0 — corporate
    templates sometimes carry "разрядка" in the style, which made dictated lines
    look letter-spaced.
    """
    import html as _html
    esc = _html.escape(text).replace(NL, "<br>").replace(chr(10), "<br>")
    frag = '<span lang="' + lang_tag + '" style="letter-spacing:0.0pt">' + esc + "</span>"
    doc = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
           "</head><body><!--StartFragment-->" + frag + "<!--EndFragment--></body></html>")
    head_tpl = ("Version:0.9" + NL + "StartHTML:{sh:010d}" + NL + "EndHTML:{eh:010d}" + NL
                + "StartFragment:{sf:010d}" + NL + "EndFragment:{ef:010d}" + NL)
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
    """Text + language + HTML fragment. False means: caller should fall back."""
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
    h_text = _alloc((text + chr(0)).encode("utf-16-le"))
    h_html = _alloc(_html_payload(text, LANG_TAG.get(lang, "ru-RU")))
    h_loc = _alloc(lcid.to_bytes(4, "little")) if lcid else None

    opened = False
    for _ in range(10):
        if u32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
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


def build_initial_prompt():
    """Только термины, без слов-ярлыков вроде "Термины:".

    Whisper на тихой/неч ёткой речи дописывает хвост промпта: ярлык "Термины:"
    он и выдавал как "Термин/Терминакс" вместо "Метран". Голый список терминов
    помогает с САКВ/Метран, но не подсовывает модели готовое слово.
    """
    prompt = INITIAL_PROMPT.strip()
    terms = ", ".join(VOCABULARY) + "." if VOCABULARY else ""
    return " ".join(x for x in (prompt, terms) if x).strip()


def cpu_threads() -> int:
    if CPU_THREADS > 0:
        return CPU_THREADS
    try:
        import os as _os
        n = _os.cpu_count() or 4
        return max(2, min(8, n // 2))
    except Exception:
        return 4


# ── Audio: resampling ───────────────────────────────────
def _lowpass(x: np.ndarray, sr: int, cutoff_hz: float, taps: int = 255) -> np.ndarray:
    """Windowed-sinc low-pass (Kaiser), applied with 'same' padding."""
    n = np.arange(taps, dtype=np.float64) - (taps - 1) / 2.0
    fc = cutoff_hz / float(sr)
    h = 2 * fc * np.sinc(2 * fc * n)
    h *= np.kaiser(taps, 8.6)
    h /= h.sum()
    return np.convolve(x, h.astype(np.float32), mode="same")


def resample_to_16k(x: np.ndarray, sr: int) -> np.ndarray:
    """Resample mono float32 to 16 kHz: anti-alias low-pass + linear interpolation.

    For integer ratios (48 kHz, 32 kHz, 96 kHz) interpolation lands exactly on
    the decimated samples, so the result is a clean decimation.
    """
    if sr == SAMPLE_RATE or x.size == 0:
        return x.astype(np.float32, copy=False)
    if sr > SAMPLE_RATE:
        x = _lowpass(x.astype(np.float32, copy=False), sr, cutoff_hz=0.45 * SAMPLE_RATE)
    n_out = max(1, int(round(x.size * SAMPLE_RATE / float(sr))))
    t_in = np.arange(x.size, dtype=np.float64) / float(sr)
    t_out = np.arange(n_out, dtype=np.float64) / float(SAMPLE_RATE)
    return np.interp(t_out, t_in, x).astype(np.float32)


def _bind_to_job(proc):
    """Make the child die with this process (job object, KILL_ON_JOB_CLOSE).

    Without it a crash in the GUI leaves an orphaned whisper-server holding
    the model in VRAM/RAM until the next reboot.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in
                        ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                         "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC),
                        ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return
        k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))
    except Exception as e:
        log.debug(f"job object not set: {e}")


def _is_junk_input(name: str) -> bool:
    low = name.lower()
    return any(s in low for s in ("переназначение", "stereo mix", "стерео микшер",
                                  "what u hear", "input ()", "первичный драйвер",
                                  "primary sound capture"))


def _looks_like_bt_hfp(name: str) -> bool:
    """Bluetooth «Hands-Free» эндпоинт: на время записи гарнитура уходит в режим звонка."""
    low = (name or "").lower()
    return any(s in low for s in ("hands-free", "hands free", "handsfree",
                                  "головной телефон", "bthhfenum"))


def _pretty_mic_name(name: str) -> str:
    """Человеческое имя для меню: WDM-KS отдаёт «Головной телефон (@System32\\...;(Baseus …))»."""
    if "bthhfenum" in (name or "").lower():
        tail = (name or "").rsplit(";", 1)[-1].strip()
        tail = tail.strip("()")
        if tail:
            return f"Hands-Free ({tail})"
    return name


def _free_port(preferred: int, host: str = "") -> int:
    """whisper-server binds without SO_REUSEADDR, so a port left in TIME_WAIT
    by a previous run fails to bind — step forward until one is free."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    for p in range(preferred, preferred + 25):
        s = socket.socket(family)
        try:
            s.bind((host or ("::" if family == socket.AF_INET6 else "0.0.0.0"), p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    return preferred


# ── Audio input ─────────────────────────────────────────
class AudioInput:
    """Opens the best available microphone, on demand.

    Tries, per device: WASAPI exclusive 48k → WDM-KS 48k → WASAPI shared →
    MME/default, each at a rate the device actually supports. The winning
    combination is cached and tried first next time.
    """

    def __init__(self, mic_pref, mode="auto"):
        self.pref = mic_pref
        self.mode = mode
        self.frames = []
        self.level = 0.0
        self.recording = False
        self.stream = None
        self.sr = None
        self.info = {"name": "—", "dev": None, "api": None, "sr": None, "ok": False, "err": ""}
        self._lock = threading.Lock()
        self._good = None            # (dev, api, sr, exclusive_tag)
        self._attempts_log = []
        self._first_cb = threading.Event()   # пришёл хотя бы один колбэк с данными
        self._gen = 0                        # поколение записи (для закрытия по простою)

    # ── device inventory ────────────────────────────────
    @staticmethod
    def devices():
        import sounddevice as sd
        out = []
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] <= 0:
                continue
            api = sd.query_hostapis(d["hostapi"])["name"]
            out.append({"dev": i, "name": d["name"], "api": api,
                        "ch": d["max_input_channels"], "sr": int(d["default_samplerate"])})
        return out

    @staticmethod
    def unique_names(devs=None):
        """Device names without host-API duplicates; WASAPI spelling preferred.

        MME обрезает имя устройства до 31 символа («Головной телефон (Baseus Bowie »),
        и такой обрезок — не та же строка, что полное имя WASAPI. Поэтому сначала
        выбрасываем записи, чьё имя — строгий префикс другого имени (это тот же
        микрофон в MME), потом дедуплицируем по точному имени.
        """
        devs = devs if devs is not None else AudioInput.devices()
        rank = {"Windows WASAPI": 0, "Windows WDM-KS": 1, "MME": 2, "Windows DirectSound": 3}
        real = [d for d in devs if not _is_junk_input(d["name"])]
        names = [d["name"].strip().lower() for d in real]
        kept = []
        for d in real:
            key = d["name"].strip().lower()
            if any(other != key and other.startswith(key) for other in names):
                continue              # обрезок MME (31 символ) — тот же микрофон
            kept.append(d)
        best = {}
        for d in kept:
            key = d["name"].strip().lower()
            if key not in best or rank.get(d["api"], 9) < rank.get(best[key]["api"], 9):
                best[key] = d
        return [best[k] for k in best]

    def _attempts_for(self, d):
        """(dev, api, sr, tag) attempts for ONE device, cheapest-first."""
        out = []
        api = d["api"]
        if self.mode in ("auto", "exclusive"):
            if api == "Windows WASAPI":
                out += [(d["dev"], api, 48000, "wasapi-exclusive"),
                        (d["dev"], api, d["sr"], "wasapi-exclusive")]
            elif api == "Windows WDM-KS":
                out += [(d["dev"], api, 48000, "wdmks"),
                        (d["dev"], api, d["sr"], "wdmks")]
        if self.mode in ("auto", "shared"):
            out.append((d["dev"], api, d["sr"], "shared"))
        out.append((d["dev"], api, d["sr"], "default"))
        return out

    def _candidates(self):
        """Ordered (dev, api, sr, tag) attempts: preferred mic → defaults → all."""
        import sounddevice as sd
        devs = self.devices()
        rank = {"Windows WASAPI": 0, "Windows WDM-KS": 1, "MME": 2, "Windows DirectSound": 3}
        pref = (self.pref or "").strip().lower()

        groups = []
        if pref:
            hits = sorted([d for d in devs if pref in d["name"].lower()],
                          key=lambda d: rank.get(d["api"], 9))
            if hits:
                groups.append(hits)
            else:
                log.warning(f"Mic '{self.pref}' not found — falling back to the system default")

        defaults = []
        for api in sd.query_hostapis():
            d_in = api.get("default_input_device", -1)
            d = next((x for x in devs if x["dev"] == d_in), None) if isinstance(d_in, int) and d_in >= 0 else None
            if d and not _is_junk_input(d["name"]):
                defaults.append(d)
        if defaults:
            groups.append(sorted(defaults, key=lambda d: rank.get(d["api"], 9)))

        # last resort: every remaining real input
        groups.append([d for d in sorted(devs, key=lambda d: rank.get(d["api"], 9))
                       if not _is_junk_input(d["name"])])

        order, seen = [], set()
        for group in groups:
            for d in group:
                for a in self._attempts_for(d):
                    if a not in seen:
                        seen.add(a)
                        order.append(a)
        return order

    @staticmethod
    def _settings_for(tag, api):
        """WASAPI-specific stream options only for WASAPI devices."""
        if "WASAPI" not in api:
            return None
        import sounddevice as sd
        if tag == "wasapi-exclusive":
            return sd.WasapiSettings(exclusive=True)
        if tag == "shared":
            return sd.WasapiSettings(exclusive=False)
        return None

    def _open(self, dev, api, sr, tag):
        import sounddevice as sd
        self.stream = sd.InputStream(
            device=dev, channels=1, samplerate=sr, dtype="float32",
            callback=self._callback, blocksize=int(sr * 0.1),
            extra_settings=self._settings_for(tag, api),
        )
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        if not self.recording:
            return
        with self._lock:
            self.frames.append(indata[:, 0].copy())
        self._first_cb.set()
        block = indata[:, 0]
        self.level = float(np.sqrt(np.mean(block ** 2)))

    def open(self) -> bool:
        """Open the input on the first working (device, api, rate, mode) combo.

        Two passes: the second one re-initialises PortAudio first. On this
        machine an endpoint can answer 'Invalid device' right after a stream was
        closed by another (or a previous) instance, and a fresh PortAudio
        initialisation clears that state; without it the first F9 after a
        restart died with no microphone at all.
        """
        if self.stream is not None:
            return True
        attempts = []
        if self._good:
            attempts.append(self._good)
        attempts += [a for a in self._candidates() if a != self._good]

        errors = []
        for attempt_pass in (0, 1):
            for dev, api, sr, tag in attempts:
                try:
                    self._open(dev, api, sr, tag)
                except Exception as e:
                    errors.append(f"#{dev} {api} {tag} {sr}Hz: {str(e).splitlines()[0][:90]}")
                    self.stream = None
                    continue
                self.sr = sr
                self._good = (dev, api, sr, tag)
                name = next((d["name"] for d in self.devices() if d["dev"] == dev), f"#{dev}")
                if attempt_pass:
                    log.info("Mic recovered after PortAudio re-init")
                self.info = {"name": name, "dev": dev, "api": api, "sr": sr, "ok": True, "err": "", "tag": tag}
                log.info(f"Mic opened: #{dev} {name!r} via {api} {tag} @ {sr} Hz")
                if _looks_like_bt_hfp(name):
                    log.warning("Микрофон — Bluetooth Hands-Free: на время записи гарнитура "
                                "переключается в режим звонка (шум в наушниках, звук/музыка глохнут), "
                                "а звук с неё идёт с задержкой 0.7–2.5 с. Лучше выбрать не-Bluetooth "
                                "микрофон; либо [audio] keep_open = 15 — не дёргать профиль на каждое нажатие")
                return True
            # second pass: re-create the PortAudio instance, then retry
            log.warning("No device on the first pass — re-initialising PortAudio and retrying")
            try:
                import sounddevice as sd
                sd._terminate()
                time.sleep(0.25)
                sd._initialize()
                time.sleep(0.25)
            except Exception as e:
                log.warning(f"PortAudio re-init failed: {e}")
                break

        self.info = {"name": "—", "dev": None, "api": None, "sr": None, "ok": False,
                     "err": errors[0] if errors else "no input devices"}
        self._attempts_log = errors
        log.error("No working microphone: " + " | ".join(errors[:6]))
        return False

    def start(self, lead_ms: int = 0) -> bool:
        """Начать запись.

        lead_ms оставлен для совместимости и больше не используется: раньше
        после 60 мс стирались уже пришедшие кадры (терялся первый блок).
        Теперь пишется всё с первого колбэка устройства.
        """
        if self.stream is None and not self.open():
            return False
        self._first_cb.clear()
        with self._lock:
            self.frames = []
            self._gen += 1
        self.level = 0.0
        self.recording = True
        return True

    def wait_first(self, timeout: float = 2.0):
        """Ждать первый колбэк с данными; вернуть, сколько секунд ждали (None — не дождались)."""
        t0 = time.time()
        if not self._first_cb.wait(max(0.0, timeout)):
            return None
        return time.time() - t0

    def stop(self, keep_open_s: float = 0.0) -> np.ndarray:
        """Stop capturing, return 16 kHz mono float32."""
        self.recording = False
        with self._lock:
            frames = self.frames[:]
            self.frames = []
        audio = np.concatenate(frames, axis=0) if frames else np.zeros(0, dtype=np.float32)
        audio = audio.astype(np.float32).flatten()
        sr = self.sr or SAMPLE_RATE
        audio = resample_to_16k(audio, sr)
        if keep_open_s <= 0:
            self.close()
        return audio

    def close_idle(self, gen: int) -> bool:
        """Закрыть поток после простоя (keep_open), если запись не возобновилась."""
        if gen == self._gen and not self.recording:
            self.close()
            return True
        return False

    def drain(self) -> np.ndarray:
        """Отдать накопленные кадры, не останавливая запись (16 кГц моно float32)."""
        with self._lock:
            frames = self.frames[:]
            self.frames = []
        audio = np.concatenate(frames, axis=0) if frames else np.zeros(0, dtype=np.float32)
        audio = audio.astype(np.float32).flatten()
        if audio.size == 0:
            return audio
        return resample_to_16k(audio, self.sr or SAMPLE_RATE)

    def close(self):
        self._gen += 1
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass

    def reset(self):
        """Forget the cached device and release it (used when the user picks a mic)."""
        self.close()
        self._good = None


# ── Audio on a dedicated COM-initialised thread ─────────
class ThreadedAudio:
    """All PortAudio calls run on one thread that initialised COM.

    WASAPI activates devices through COM, and sounddevice initialises COM only
    on the thread that first touches it (the main one). Opening a stream from a
    keyboard-hook thread therefore fails with PaErrorCode -9996 "Invalid device"
    — and worse, the failed attempt leaves the endpoint unusable for the rest of
    the process, so every later F9 dies with "no microphone".
    """

    def __init__(self, mic_pref, mode="auto"):
        self._pref = mic_pref
        self._mode = mode
        self._q = queue.Queue()
        self._ready = threading.Event()
        self._idle_token = 0
        self.inner = None
        threading.Thread(target=self._loop, daemon=True, name="vb-audio").start()
        self._ready.wait(15)

    def _loop(self):
        try:
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
        except Exception as e:
            log.warning(f"CoInitializeEx failed: {e}")
        try:
            self.inner = AudioInput(self._pref, self._mode)
        except Exception:
            log.exception("AudioInput construction failed")
        self._ready.set()
        while True:
            fn, box = self._q.get()
            try:
                box["result"] = fn(self.inner)
            except BaseException as e:  # noqa: BLE001 — surface to the caller
                box["error"] = e
            finally:
                box["evt"].set()

    def call(self, fn, timeout=120):
        if self.inner is None:
            raise RuntimeError("audio thread не запустился")
        box = {"evt": threading.Event()}
        self._q.put((fn, box))
        if not box["evt"].wait(timeout):
            raise TimeoutError("audio thread занят")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    # ── facade ──────────────────────────────────────────
    def _cancel_idle(self):
        self._idle_token += 1

    def open(self):
        self._cancel_idle()
        return self.call(lambda a: a.open())

    def start(self, lead_ms=0):
        self._cancel_idle()
        return self.call(lambda a: a.start(lead_ms))

    def stop(self, keep_open_s: float = 0.0):
        data = self.call(lambda a: a.stop(keep_open_s))
        if keep_open_s and keep_open_s > 0:
            try:
                gen = self.call(lambda a: a._gen, timeout=15)
                self._schedule_idle_close(float(keep_open_s), gen)
            except Exception:
                pass
        return data

    def _schedule_idle_close(self, delay: float, gen: int):
        """Закрыть микрофон через delay секунд простоя (keep_open): не дёргать устройство на каждый F9."""
        self._cancel_idle()
        token = self._idle_token

        def _worker():
            time.sleep(delay)
            if token != self._idle_token:
                return
            try:
                self.call(lambda a: a.close_idle(gen), timeout=15)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True, name="vb-idle-close").start()

    def wait_first(self, timeout: float = 2.0):
        inner = self.inner
        if inner is None:
            return None
        return inner.wait_first(timeout)

    def drain(self):
        return self.call(lambda a: a.drain())

    def close(self):
        self._cancel_idle()
        try:
            self.call(lambda a: a.close(), timeout=15)
        except Exception:
            pass

    def reset(self):
        self._cancel_idle()
        try:
            self.call(lambda a: a.reset(), timeout=15)
        except Exception:
            pass

    @property
    def info(self):
        return self.inner.info if self.inner is not None else {"name": "—", "ok": False}

    @property
    def level(self):
        return self.inner.level if self.inner is not None else 0.0

    @property
    def pref(self):
        return self.inner.pref if self.inner is not None else self._pref

    @pref.setter
    def pref(self, value):
        self._pref = value
        try:
            self.call(lambda a: setattr(a, "pref", value), timeout=10)
        except Exception:
            pass


# ── Engines ─────────────────────────────────────────────
class FwEngine:
    label = "faster-whisper (CPU/CUDA)"

    def __init__(self, size, device, compute, threads):
        self.size, self.device, self.compute, self.threads = size, device, compute, threads
        self.model = None

    def resolve_model(self):
        local = MODEL_DIR / f"faster-whisper-{self.size}"
        if (local / "model.bin").exists():
            return str(local)
        alt = MODEL_DIR / self.size
        if (alt / "model.bin").exists():
            return str(alt)
        return self.size  # let faster-whisper use the HF cache (may download)

    def load(self):
        from faster_whisper import WhisperModel
        path = self.resolve_model()
        if not Path(path).exists():
            raise RuntimeError(
                "модель faster-whisper не найдена: " + str(path) + chr(10)
                + "Положите папку faster-whisper-<size> рядом с exe (models" + chr(92) + ") — "
                + "приложение не скачивает модели само.")
        log.info(f"[fw] loading {path} on {self.device} ({self.compute}), threads={self.threads}")
        # local_files_only: никогда не тянуть гигабайты из интернета в фоне
        self.model = WhisperModel(path, device=self.device, compute_type=self.compute,
                                  cpu_threads=self.threads, local_files_only=True,
                                  download_root=str(MODEL_DIR))

    def warmup(self):
        try:
            t0 = time.time()
            segs, _ = self.model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32),
                                            language=None if LANGUAGE == "auto" else LANGUAGE,
                                            beam_size=1, vad_filter=False)
            for _ in segs:
                pass
            log.info(f"[fw] warmup {time.time() - t0:.1f}s")
        except Exception as e:
            log.error(f"[fw] warmup failed: {e}")

    def transcribe(self, audio, prompt):
        segs, _ = self.model.transcribe(
            audio, language=None if LANGUAGE == "auto" else LANGUAGE,
            beam_size=BEAM_SIZE, vad_filter=True, initial_prompt=prompt,
            vad_parameters=dict(min_silence_duration_ms=300, speech_pad_ms=200),
        )
        return " ".join(s.text.strip() for s in segs).strip()

    def close(self):
        self.model = None


class GigaamEngine:
    """GigaAM v4 (Сбер/Salute) — RNN-T в ONNX, работает на CPU через onnxruntime.

    Русская речь: сам расставляет знаки и регистр (e2e-голова), промпт не нужен.
    На 26 с речи уходит ~0.9 с на 8 ядрах — быстрее whisper на Vulkan.
    """

    label = "GigaAM v4 · ONNX"
    supports_prompt = False

    def __init__(self, model_dir, threads=0):
        self.model_dir = Path(model_dir)
        self.threads = threads or (os.cpu_count() or 4)
        self.model = None
        self.size = "gigaam-v4"

    def load(self):
        import onnx_asr
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = self.threads
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.log_severity_level = 3
        avail = ort.get_available_providers()
        providers = [p for p in ("DmlExecutionProvider", "CUDAExecutionProvider") if p in avail]
        providers.append("CPUExecutionProvider")
        t0 = time.time()
        log.info(f"[gigaam] loading {self.model_dir} threads={self.threads} providers={providers}")
        self.model = onnx_asr.load_model(path=str(self.model_dir), quantization="int8",
                                         sess_options=so, providers=providers)
        log.info(f"[gigaam] loaded in {time.time() - t0:.1f}s")

    def warmup(self):
        try:
            t0 = time.time()
            self.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), "")
            log.info(f"[gigaam] warmup {time.time() - t0:.1f}s")
        except Exception as e:
            log.error(f"[gigaam] warmup failed: {e}")

    def transcribe(self, audio, prompt=""):
        audio = np.asarray(audio, dtype=np.float32)
        text = self.model.recognize(audio, sample_rate=SAMPLE_RATE)
        return (text or "").strip()

    def close(self):
        self.model = None

    def stop(self):
        self.model = None


class VulkanEngine:
    """whisper.cpp whisper-server.exe over local HTTP (Vulkan GPU backend)."""

    label = "whisper.cpp (Vulkan GPU)"

    def __init__(self, model_path, port, threads):
        self.model_path = Path(model_path)
        self.port = port
        self.threads = threads
        self.host = LOOPBACK
        self.proc = None
        self._log_thread = None

    # ── server lifecycle ────────────────────────────────
    def _pump(self, pipe):
        try:
            for raw in iter(pipe.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    log.debug(f"[server] {line}")
        except Exception:
            pass

    def load(self):
        if not SERVER_EXE.exists():
            raise RuntimeError(f"не найден {SERVER_EXE}")
        if not self.model_path.exists():
            raise RuntimeError(f"не найдена модель {self.model_path}")
        # cpp-httplib refuses to bind a specific IPv4 loopback address on this
        # stack ("couldn't bind to server socket") but binds ::1 and 0.0.0.0.
        # ::1 keeps the port off the LAN, so it is tried first.
        errors = []
        for host in (LOOPBACK6, "0.0.0.0"):
            self.port = _free_port(self.port, host)
            try:
                self._spawn(host, self.port)
                self.host = host
                log.info(f"[vulkan] listening on {host}:{self.port}")
                return
            except Exception as e:
                errors.append(f"{host}:{self.port} -> {e}")
                self.stop()
        raise RuntimeError("whisper-server не запустился: " + " | ".join(errors))

    def _spawn(self, host, port):
        cmd = [str(SERVER_EXE), "-m", str(self.model_path),
               "--host", host, "--port", str(port),
               "-t", str(self.threads), "-bs", str(BEAM_SIZE),
               "-l", "auto" if LANGUAGE == "auto" else LANGUAGE,
               "-sns", "-nth", "0.6", "-nt"]
        vad = pick_vad_model()
        if vad is not None:
            # Silero VAD drops non-speech chunks: without it a prompt-heavy
            # decode hallucinates words out of room noise.
            cmd += ["--vad", "-vm", str(vad)]
        # NOTE: the initial prompt is NOT passed on the command line — Windows
        # converts non-ASCII argv unpredictably and a mangled Cyrillic prompt
        # makes the decoder emit garbage. It travels as a UTF-8 multipart field.
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        log.info(f"[vulkan] {SERVER_EXE.name} -m {self.model_path.name} --host {host} --port {port}")
        self.proc = subprocess.Popen(cmd, cwd=str(APP_DIR), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=flags)
        _bind_to_job(self.proc)
        self._log_thread = threading.Thread(target=self._pump, args=(self.proc.stdout,), daemon=True)
        self._log_thread.start()
        atexit.register(self.stop)
        self._wait_ready(host)

    @property
    def connect_host(self):
        return LOOPBACK6 if ":" in self.host else LOOPBACK

    def _wait_ready(self, host, timeout=60):
        connect_host = LOOPBACK6 if ":" in host else LOOPBACK
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(f"whisper-server завершился с кодом {self.proc.returncode}")
            try:
                with socket.create_connection((connect_host, self.port), timeout=0.4):
                    log.info(f"[vulkan] server ready in {time.time() - t0:.1f}s")
                    return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError(f"whisper-server не открыл порт {self.port} за {timeout}s")

    def stop(self):
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass

    # ── inference ───────────────────────────────────────
    def _wav_bytes(self, audio):
        # Выравниваем громкость: тихие записи с петлички/массива whisper квантует
        # в кашу ("Термин" вместо "Метран"), громкие и так в порядке.
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        # только если это похоже на речь, а не на щелчок: усиление не больше 8x
        if peak > 1e-3 and rms > 0.003:
            audio = audio * min(0.9 / peak, 8.0)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    def _post(self, audio, prompt=None, timeout=180):
        boundary = "----voicebutton" + uuid.uuid4().hex
        fields = {
            "temperature": "0.0",
            "temperature_inc": "0.2",
            "response_format": "json",
        }
        if LANGUAGE != "auto":
            fields["language"] = LANGUAGE
        if prompt:
            fields["prompt"] = prompt
        body = io.BytesIO()
        for k, v in fields.items():
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\n"
                   f"Content-Type: audio/wav\r\n\r\n".encode())
        body.write(self._wav_bytes(audio))
        body.write(f"\r\n--{boundary}--\r\n".encode())
        host = self.connect_host
        url_host = f"[{host}]" if ":" in host else host
        req = urllib.request.Request(
            f"http://{url_host}:{self.port}/inference", data=body.getvalue(), method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read().decode("utf-8", "replace")
        try:
            return (json.loads(payload) or {}).get("text", "").strip()
        except json.JSONDecodeError:
            return payload.strip()

    def transcribe(self, audio, prompt):
        try:
            return self._post(audio, prompt)
        except Exception as e:
            log.warning(f"[vulkan] request failed ({e}) — restarting server once")
            self.stop()
            self.load()
            return self._post(audio, prompt)

    def close(self):
        self.stop()

    def warmup(self):
        try:
            t0 = time.time()
            self.transcribe(np.zeros(int(SAMPLE_RATE * 0.7), dtype=np.float32), None)
            log.info(f"[vulkan] warmup {time.time() - t0:.1f}s")
        except Exception as e:
            log.error(f"[vulkan] warmup failed: {e}")


# ── Model discovery ─────────────────────────────────────
GGML_PREFERENCE = ["ggml-large-v3-turbo-q5_0.bin", "ggml-large-v3-turbo.bin",
                   "ggml-large-v3-q5_0.bin", "ggml-large-v3.bin",
                   "ggml-medium-q5_0.bin", "ggml-medium.bin",
                   "ggml-small-q5_0.bin", "ggml-small.bin",
                   "ggml-base.bin", "ggml-tiny.bin"]


def find_ggml_models():
    if not MODEL_DIR.exists():
        return []
    return sorted([p for p in MODEL_DIR.glob("ggml-*.bin") if "silero" not in p.name.lower()],
                  key=lambda p: p.name)


def pick_vad_model():
    """Silero VAD model for whisper.cpp, if present next to the ggml models."""
    models = sorted(MODEL_DIR.glob("ggml-silero*.bin")) if MODEL_DIR.exists() else []
    return models[0] if models else None


def pick_vulkan_model():
    if VULKAN_MODEL:
        p = Path(VULKAN_MODEL)
        if not p.is_absolute():
            for base in (Path(MODEL_DIR), APP_DIR):
                if (base / p).exists():
                    return base / p
            p = APP_DIR / p
        if p.exists():
            return p
        log.warning(f"[vulkan] configured model file not found: {p}")
    have = {p.name.lower(): p for p in find_ggml_models()}
    for name in GGML_PREFERENCE:
        if name in have:
            return have[name]
    models = find_ggml_models()
    if models:
        return models[0]
    return None


def find_fw_models():
    if not MODEL_DIR.exists():
        return []
    return sorted([p for p in MODEL_DIR.iterdir() if p.is_dir() and (p / "model.bin").exists()],
                  key=lambda p: p.name)


GIGAAM_SUBDIR = "gigaam-v4"
GIGAAM_FILES = ("config.json", "v4_rnnt_encoder.int8.onnx",
                "v4_rnnt_e2e_decoder.int8.onnx", "v4_rnnt_e2e_joint.int8.onnx",
                "v4_rnnt_e2e_vocab.txt")


def find_gigaam_model():
    """Папка models\\gigaam-v4 с ONNX-экспортом GigaAM v4 (RNN-T, e2e-голова)."""
    d = MODEL_DIR / GIGAAM_SUBDIR
    return d if all((d / n).exists() for n in GIGAAM_FILES) else None


# ── Hardware info ───────────────────────────────────────
def detect_cuda():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _registry_gpus():
    """Видеокарты из ключа класса Display — без PowerShell (≈1 мс вместо 2.5 с).

    Читаем то же, что раньше читал HW_PS_SCRIPT: DriverDesc и
    HardwareInformation.qwMemorySize (REG_QWORD), отбрасывая Mirror/Virtual/Basic.
    """
    if sys.platform != "win32":
        return []
    import re
    import winreg
    out = []
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                    i += 1
                except OSError:
                    break
                try:
                    with winreg.OpenKey(k, sub) as sk:
                        try:
                            desc = str(winreg.QueryValueEx(sk, "DriverDesc")[0])
                        except OSError:
                            continue
                        if re.search(r"Mirror|Basic Display|Remote|Virtual", desc, re.I):
                            continue
                        vram = 0
                        try:
                            v = winreg.QueryValueEx(sk, "HardwareInformation.qwMemorySize")[0]
                            if isinstance(v, int):
                                vram = v // (1024 * 1024)
                            elif isinstance(v, (bytes, bytearray)) and len(v) >= 4:
                                vram = int.from_bytes(v[:8], "little") // (1024 * 1024)
                        except OSError:
                            pass
                        out.append({"name": desc, "vram_mb": int(vram)})
                except OSError:
                    continue
    except OSError:
        pass
    return out


def _ram_gb():
    """Сколько ОЗУ в машине, ГБ (GlobalMemoryStatusEx, без CIM/PowerShell)."""
    try:
        import ctypes

        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = _MS()
        m.dwLength = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return int(m.ullTotalPhys // (1024 ** 3))
    except Exception:
        pass
    return None


def vram_mb():
    try:
        kwargs = {"capture_output": True, "text": True, "timeout": 8}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.total",
                            "--format=csv,noheader,nounits"], **kwargs)
        if r.returncode == 0 and r.stdout.strip():
            return int(r.stdout.strip().splitlines()[0])
    except Exception:
        pass
    return None


TIER_ORDER = ["large-v3", "medium", "small", "base"]

TIER_INFO = {
    "large-v3": {
        "title": "large-v3 (turbo)",
        "ggml": ["ggml-large-v3-turbo-q5_0.bin", "ggml-large-v3-turbo.bin",
                 "ggml-large-v3-q5_0.bin", "ggml-large-v3.bin"],
        "fw": ["large-v3-turbo", "large-v3"],
        "for": "дискретная GPU от 6 ГБ VRAM или iGPU с 16 ГБ RAM",
    },
    "medium": {
        "title": "medium",
        "ggml": ["ggml-medium-q5_0.bin", "ggml-medium.bin"],
        "fw": ["medium"],
        "for": "GPU 3–6 ГБ VRAM или iGPU с 8 ГБ RAM",
    },
    "small": {
        "title": "small",
        "ggml": ["ggml-small-q5_1.bin", "ggml-small-q8_0.bin", "ggml-small.bin"],
        "fw": ["small"],
        "for": "слабая GPU, 4–8 ГБ RAM",
    },
    "base": {
        "title": "base",
        "ggml": ["ggml-base.bin"],
        "fw": ["base"],
        "for": "только процессор, мало памяти",
    },
}


def _is_integrated_gpu(name):
    low = (name or "").lower()
    if any(k in low for k in ("rtx", "gtx", "radeon pro", "quadro", "tesla", "arc a", "arc b", " rx ", "rx 6", "rx 7", "rx 9")):
        return False
    return any(k in low for k in ("graphics", "iris", "uhd", "vega", "780m", "760m", "680m", "660m", "radeon(tm)"))


class Hardware:
    """What this machine can run and which model tier fits it."""

    def __init__(self):
        self.gpus = []
        self.ram_gb = None
        self.cores = cpu_threads()
        self.cuda = False
        self.cuda_vram_mb = None
        self.has_server = SERVER_EXE.exists()
        self._detect()

    # ── detection ───────────────────────────────────────
    def _detect(self):
        if sys.platform == "win32":
            self.gpus = _registry_gpus()
            self.ram_gb = _ram_gb()

        self.cuda = detect_cuda()
        if self.cuda:
            nv = [g["vram_mb"] for g in self.gpus if "nvidia" in g["name"].lower()]
            self.cuda_vram_mb = max(nv) if nv and max(nv) > 0 else vram_mb()

    # ── classification ──────────────────────────────────
    @property
    def gpu_name(self):
        return self.gpus[0]["name"] if self.gpus else "—"

    @property
    def gpu_vram_mb(self):
        return max([g["vram_mb"] for g in self.gpus], default=0)

    @property
    def integrated(self):
        return bool(self.gpus) and all(_is_integrated_gpu(g["name"]) for g in self.gpus)

    @property
    def vulkan(self):
        """Vulkan is usable when a GPU is present and the loader is installed."""
        if not self.gpus or not self.has_server:
            return False
        if sys.platform == "win32":
            return Path(os.environ.get("SystemRoot", r"C:\Windows")).joinpath(
                "System32", "vulkan-1.dll").exists()
        return True

    def describe(self):
        if self.cuda:
            v = f", {self.cuda_vram_mb / 1024:.0f} ГБ VRAM" if self.cuda_vram_mb else ""
            return f"NVIDIA CUDA: {self.gpu_name}{v}"
        if self.gpus and self.vulkan:
            v = "" if self.integrated or not self.gpu_vram_mb else f", {self.gpu_vram_mb / 1024:.0f} ГБ VRAM"
            kind = "iGPU" if self.integrated else "GPU"
            return f"{kind} (Vulkan): {self.gpu_name}{v}, {self.ram_gb or '?'} ГБ RAM"
        if self.gpus:
            # GPU есть, но движок GPU недоступен: нет bin\whisper-server.exe или vulkan-1.dll
            return (f"процессор ({self.cores} ядер, {self.ram_gb or '?'} ГБ RAM); "
                    f"GPU {self.gpu_name} без Vulkan-движка")
        return f"только процессор ({self.cores} ядер, {self.ram_gb or '?'} ГБ RAM)"

    # ── model choice ────────────────────────────────────
    def recommend(self):
        """(tier, reason) — which model tier fits this hardware."""
        if self.cuda:
            v = self.cuda_vram_mb or 0
            if v >= 9000:
                return "large-v3", f"CUDA, {v / 1024:.0f} ГБ VRAM"
            if v >= 4500:
                return "medium", f"CUDA, {v / 1024:.0f} ГБ VRAM"
            if v >= 2000:
                return "small", f"CUDA, {v / 1024:.0f} ГБ VRAM"
            return "base", f"CUDA, {v / 1024:.0f} ГБ VRAM"
        if self.vulkan:
            if self.integrated:
                ram = self.ram_gb or 0
                if ram >= 16:
                    return "large-v3", f"встроенная GPU ({self.gpu_name}) без своей VRAM, {ram} ГБ RAM"
                if ram >= 8:
                    return "medium", f"встроенная GPU, {ram} ГБ RAM"
                return "small", f"встроенная GPU, {ram} ГБ RAM"
            v = self.gpu_vram_mb
            if v >= 6000:
                return "large-v3", f"GPU {self.gpu_name}, {v / 1024:.0f} ГБ VRAM"
            if v >= 3000:
                return "medium", f"GPU {self.gpu_name}, {v / 1024:.0f} ГБ VRAM"
            return "small", f"GPU {self.gpu_name}, {v / 1024:.0f} ГБ VRAM"
        if self.cores >= 8:
            return "small", f"без GPU, {self.cores} ядер — распознавание на CPU"
        return "base", f"без GPU, {self.cores} ядер — распознавание на CPU"


def tier_available(tier):
    """Is this tier installed for at least one engine? Returns (ggml_path, fw_dir) or Nones."""
    info = TIER_INFO[tier]
    ggml = None
    for name in info["ggml"]:
        p = MODEL_DIR / name
        if p.exists():
            ggml = p
            break
    fw = None
    for size in info["fw"]:
        for cand in (MODEL_DIR / f"faster-whisper-{size}", MODEL_DIR / size):
            if (cand / "model.bin").exists():
                fw = cand
                break
        if fw:
            break
    return ggml, fw


def best_installed_tier(recommended, engine):
    """Nearest installed tier for the engine: recommended, else a smaller one, else any."""
    start = TIER_ORDER.index(recommended)
    order = TIER_ORDER[start:] + list(reversed(TIER_ORDER[:start]))
    for tier in order:
        ggml, fw = tier_available(tier)
        if (engine == "vulkan" and ggml) or (engine != "vulkan" and fw):
            return tier
    return None


def cuda_runtime_ok():
    """True when cuBLAS/cuDART can actually be loaded (ctranslate2 loads them lazily).

    CUDA users either have the CUDA toolkit on PATH or drop the three DLLs into
    bin/cuda. Without this check the app would pick CUDA on an NVIDIA box, start
    fine, and only die on the first dictation with "Library cublas64_12.dll is
    not found" — the classic cuBLAS trap.
    """
    if sys.platform != "win32":
        return True
    extra = BIN_DIR / "cuda"
    if extra.is_dir():
        try:
            os.add_dll_directory(str(extra))
        except Exception:
            pass
    import ctypes
    for dll in ("cublas64_12.dll", "cudart64_12.dll"):
        try:
            ctypes.WinDLL(dll)
        except OSError:
            log.info(f"[cuda] {dll} not found — CUDA engine unavailable, using Vulkan/CPU")
            return False
    return True


def choose_engine(hw):
    """Resolve ENGINE: auto → CUDA if the box has one and a ct2 model, else Vulkan, else CPU."""
    forced = ENGINE
    if forced in ("cuda", "vulkan", "fw", "gigaam"):
        if forced == "gigaam" and find_gigaam_model() is None:
            log.warning("[engine] gigaam requested but models\\gigaam-v4 missing — auto")
        elif forced == "cuda" and not hw.cuda:
            log.warning("[engine] cuda requested but no CUDA device — falling back to auto")
        elif forced == "vulkan" and not hw.has_server:
            log.warning("[engine] vulkan requested but bin\\whisper-server.exe missing — auto")
        else:
            return forced
    # Без GPU GigaAM заметно быстрее whisper на процессоре — берём его, если стоит.
    if (not hw.cuda and not hw.vulkan and find_gigaam_model() is not None
            and LANGUAGE in ("ru", "auto")):
        return "gigaam"
    rec, _ = hw.recommend()
    if hw.cuda and cuda_runtime_ok() and best_installed_tier(rec, "fw"):
        return "cuda"
    if hw.vulkan and best_installed_tier(rec, "vulkan"):
        return "vulkan"
    if best_installed_tier(rec, "fw"):
        return "fw"                      # CPU: faster-whisper int8
    if hw.has_server and best_installed_tier(rec, "vulkan"):
        return "vulkan"                  # CPU через whisper.cpp, если ct2-модели нет
    return "fw"


def save_tier_choice(tier, kind):
    """Persist the chosen tier for the chosen engine family."""
    if kind == "gigaam":
        _save_ini_setting("model", "engine", "gigaam")
        return True
    ggml, fw = tier_available(tier)
    if kind == "vulkan" and ggml is not None:
        _save_ini_setting("model", "engine", "vulkan")
        _save_ini_setting("model", "file", ggml.name)
        return True
    if fw is not None:
        _save_ini_setting("model", "engine", "cuda" if hardware().cuda else "fw")
        _save_ini_setting("model", "size", fw.name.replace("faster-whisper-", ""))
        _save_ini_setting("model", "file", "")
        return True
    return False


def show_model_chooser(hw):
    """First-run dialog: hardware, recommendation, and the models actually installed."""
    import tkinter as tk
    from tkinter import ttk

    rec, reason = hw.recommend()
    rows = []
    if find_gigaam_model() is not None:
        rows.append(("gigaam", "GigaAM v4 (ONNX, CPU)", "%.0f МБ" % (
            (MODEL_DIR / GIGAAM_SUBDIR / "v4_rnnt_encoder.int8.onnx").stat().st_size / 1e6)))
    for tier in TIER_ORDER:
        ggml, fw = tier_available(tier)
        if ggml is None and fw is None:
            continue
        engines = []
        if ggml is not None:
            engines.append("Vulkan/CPU")
        if fw is not None:
            engines.append("CUDA/CPU")
        size = f"{ggml.stat().st_size / 1e6:.0f} МБ" if ggml is not None else ""
        rows.append((tier, ", ".join(engines), size))
    if not rows:
        show_info_dialog("VoiceButton — нет моделей",
                         f"В папке {MODEL_DIR} нет ни одной модели.\n"
                         "Положите туда ggml-*.bin (whisper.cpp) или папку faster-whisper-<size>.",
                         error=True)
        return None

    root = tk.Tk()
    root.title("VoiceButton — выбор модели")
    root.resizable(False, False)
    tk.Label(root, text="Выбор модели распознавания", font=("Segoe UI", 12, "bold")).pack(pady=(14, 2))
    tk.Label(root, text=f"Железо: {hw.describe()}", font=("Segoe UI", 9)).pack()
    tk.Label(root, text=f"Рекомендуется: {rec} ({reason})", font=("Segoe UI", 9), fg="gray").pack(pady=(0, 8))

    var = tk.StringVar(value=rec if any(r[0] == rec for r in rows) else rows[0][0])
    frame = tk.Frame(root)
    frame.pack(fill="x", padx=16)
    for tier, engines, size in rows:
        mark = "  ★ рекомендуется" if tier == rec else ""
        tk.Radiobutton(frame, text=f"{tier}{mark}  —  {engines}, {size}",
                       variable=var, value=tier, anchor="w", justify="left").pack(fill="x", pady=1)

    choice = {"tier": None, "kind": None}

    def _ok():
        tier = var.get()
        if tier == "gigaam":
            choice["kind"] = "gigaam"
            choice["tier"] = tier
            root.destroy()
            return
        ggml, fw = tier_available(tier)
        if hw.cuda and fw is not None:
            choice["kind"] = "fw"
        elif ggml is not None:
            choice["kind"] = "vulkan"
        else:
            choice["kind"] = "fw"
        choice["tier"] = tier
        root.destroy()

    btns = tk.Frame(root)
    btns.pack(pady=10)
    ttk.Button(btns, text="OK", command=_ok).pack(side="left", padx=6)
    ttk.Button(btns, text="По умолчанию", command=root.destroy).pack(side="left", padx=6)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return (choice["tier"], choice["kind"]) if choice["tier"] else None


# ── Misc helpers ────────────────────────────────────────
def show_info_dialog(title, message, error=False):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        (messagebox.showerror if error else messagebox.showinfo)(title, message)
        root.destroy()
    except Exception:
        log.error(f"{title}: {message}")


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
    """Tk keysym → имя клавиши для библиотеки keyboard ('F9' → 'f9')."""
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
    """Собрать 'ctrl+shift+f9' в каноническом порядке модификаторов."""
    ordered = [m for m in MOD_ORDER if m in mods]
    return "+".join(ordered + [key])


def tsc_file_name(now=None):
    """transc_%time%_%data%.tsc → transc_231512_12122026.tsc (HHMMSS_DDMMYYYY)."""
    return "transc_" + time.strftime("%H%M%S_%d%m%Y", now or time.localtime()) + ".tsc"


def _flush_segment(f, seg, transcribe):
    """Распознать сегмент и дописать строку в .tsc (тишину пропускаем)."""
    try:
        if float(np.abs(seg).max()) < 0.005:
            return
        t0 = time.time()
        text = (transcribe(seg) or "").strip()
        log.info(f"[file] seg {seg.size / SAMPLE_RATE:.1f}s -> {time.time() - t0:.2f}s: {text[:100]!r}")
        if text:
            f.write(text + chr(10))
            f.flush()
    except Exception:
        log.exception("[file] не удалось записать сегмент")


def file_recording_worker(path, stop_evt, get_audio, is_paused, transcribe,
                          min_flush=1.2, max_seg=18.0, tail_s=0.45, sample_rate=16000):
    """Пишет распознанный текст в .tsc, пока не выставлен stop_evt.

    get_audio() отдаёт очередную порцию 16 кГц моно и очищает буфер;
    is_paused() → True: порции выбрасываются (пауза), файл остаётся открыт;
    сегмент сбрасывается на паузе в речи (тихий хвост 0.45 с) или по max_seg.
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


def bind_combo_hotkey(name, on_down, on_up=None):
    """Повесить сочетание (ctrl+shift+f9) с собственным учётом удержания.

    add_hotkey(trigger_on_release=True) из библиотеки keyboard для сочетаний не
    срабатывал при отпускании — запись в режиме «держать» не останавливалась.
    Здесь состояние ведём сами: нажато = основная клавиша нажата при зажатых
    модификаторах; отпущено = отпущена основная клавиша или любой модификатор.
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
    log.info(f"hotkey combo: {name} (key={key}, mods={mods})")
    return st


def show_hotkey_dialog(current, selftest=None):
    """Выбор горячих клавиш: нажать на поле → нажать клавишу (можно с Ctrl/Shift/Alt).

    Возвращает {'ptt','continuous','history'} или None. Одно действие — одна
    клавиша или сочетание (например ctrl+shift+f9).
    """
    import tkinter as tk

    rows = [("ptt", "Говорить (удерживать)"),
            ("continuous", "Непрерывная запись (вкл/выкл)"),
            ("history", "Вставить из истории"),
            ("file", "Запись в файл (старт/стоп)")]
    picked = dict(current)
    waiting = {"slot": None}
    held = set()
    result = {"value": None}

    root = tk.Tk()
    root.title("VoiceButton — горячие клавиши")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    tk.Label(root, text="Горячие клавиши", font=("Segoe UI", 12, "bold")).pack(pady=(14, 2))
    tk.Label(root, text="Нажмите на поле, затем клавишу — можно с Ctrl, Shift или Alt (Ctrl+Shift+F9).",
             font=("Segoe UI", 9), fg="gray").pack(pady=(0, 8))

    frame = tk.Frame(root)
    frame.pack(fill="x", padx=16)
    buttons = {}

    def refresh():
        for slot, _ in rows:
            if waiting["slot"] == slot:
                mods = [m for m in MOD_ORDER if m in held]
                txt = ("+".join(mods + ["…"]) if mods else "нажмите клавишу…").upper()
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
        tk.Label(row, text=title, width=28, anchor="w").pack(side="left")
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
            err.config(text="Эта клавиша не подходит — нужна F1–F12, Pause, Insert, буква…")
            return "break"
        combo = _combo_str(held, name)
        slot = waiting["slot"]
        if combo in {v for k, v in picked.items() if k != slot}:
            err.config(text=f"{combo.upper()} уже занято другой функцией")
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
            err.config(text="Клавиши не должны повторяться")
            return
        result["value"] = dict(picked)
        root.destroy()

    btns = tk.Frame(root)
    btns.pack(pady=12)
    tk.Button(btns, text="Сохранить", width=12, command=ok).pack(side="left", padx=4)
    tk.Button(btns, text="Отмена", width=12, command=lambda: root.destroy()).pack(side="left", padx=4)

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")

    if selftest:                      # для автотеста: (slot, [keysym, ...])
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


def acquire_single_instance_lock():
    if sys.platform != "win32":
        return True
    import ctypes
    ERROR_ALREADY_EXISTS = 183
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW(None, False, "VoiceButton_SingleInstance")
    return k32.GetLastError() != ERROR_ALREADY_EXISTS


def restart_self(icon=None):
    """Spawn a fresh instance and exit.

    PyInstaller one-file apps pass _PYI_* / _MEIPASS2 to children, which makes
    the new process reuse the parent's _MEI temp dir; the parent then deletes
    that dir on exit and the child dies with 'couldn't read file ..._tcl_data
    /auto.tcl'. Scrubbing those variables forces a clean self-extraction.
    """
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("_PYI_") and k not in ("_MEIPASS2", "_MEIPASS")}
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:
        subprocess.Popen([sys.executable], env=env, cwd=str(APP_DIR),
                         creationflags=flags, close_fds=True)
    except Exception as e:
        log.error(f"Restart failed: {e}")
        return False
    log.info("Restarting with a clean environment...")
    return True


# ── Probe / selftest (headless) ─────────────────────────
def run_probe(wav_path=None, record_s=0.0):
    """CLI diagnostics: devices, open attempts, engine + optional transcription.

    Also writes the same report to probe-result.txt next to the app — needed
    because the packaged exe is a windowed build with no stdout.
    """
    out = []

    def say(line=""):
        print(line)
        out.append(str(line))

    say(f"VoiceButton probe {APP_VERSION} (build {APP_BUILD}) | app_dir={APP_DIR}")
    say(f"engine={ENGINE} model_size={MODEL_SIZE} model_dir={MODEL_DIR}")
    say(f"whisper-server={SERVER_EXE} exists={SERVER_EXE.exists()}")
    say(f"ggml models: {[p.name for p in find_ggml_models()]}")
    hw = hardware()
    rec, reason = hw.recommend()
    say(f"hardware: {hw.describe()}")
    say(f"recommended: {rec} ({reason})")
    say(f"engine(auto): {choose_engine(hw)}")
    say(f"fw models: {[p.name for p in find_fw_models()]}")
    devs = AudioInput.devices()
    say(f"\n=== inputs ({len(devs)}) ===")
    for d in devs:
        say(f"  #{d['dev']:<3} {d['api']:<20} ch={d['ch']} sr={d['sr']} | {d['name']}")
    say(f"\n=== preferred mic: {MIC_DEVICE!r} mode={MIC_MODE} ===")
    ai = AudioInput(MIC_DEVICE, MIC_MODE)
    ok = ai.open()
    say(f"  open: {'OK' if ok else 'FAIL'}  {ai.info}")
    if ok:
        secs = record_s or 1.5
        say(f"  recording {secs:.1f} s...")
        ai.start()
        waited = ai.wait_first(max(1.0, secs))
        if waited is None:
            say("  ! данных с микрофона нет (устройство не отдало ни одного блока)")
        elif waited > 0.25:
            say(f"  (первый звук через {waited:.2f} с)")
        time.sleep(secs)
        audio = ai.stop()
        if audio.size:
            say(f"  captured {audio.size / SAMPLE_RATE:.2f}s @16k  rms={float(np.sqrt(np.mean(audio**2))):.4f}"
                f" peak={float(np.abs(audio).max()):.4f}")
        else:
            say("  captured 0.00s @16k  (пусто)")
        if record_s:
            wav_path = str(APP_DIR / "probe-record.wav")
            with wave.open(wav_path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SAMPLE_RATE)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
            say(f"  saved {wav_path}")
    else:
        for line in ai._attempts_log[:10]:
            say("   - " + line)
    if not wav_path:
        say("\n(no --wav/--record given: engine test skipped)")
        _write_probe(out)
        return 0 if ok else 1

    if not find_ggml_models() and not find_fw_models():
        say(f"\nВ {MODEL_DIR} нет моделей — положите ggml-*.bin или папку faster-whisper-<size>.")
        _write_probe(out)
        return 1

    engine = build_engine()
    say(f"\n=== engine: {engine.label} ===")
    t0 = time.time()
    try:
        engine.load()
    except Exception as e:
        say(f"  LOAD FAILED: {e}")
        _write_probe(out)
        return 1
    say(f"  load {time.time() - t0:.1f}s")
    with wave.open(wav_path, "rb") as w:
        if w.getnchannels() != 1:
            raise SystemExit("probe wav must be mono")
        sr = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    data = resample_to_16k(data, sr)
    say(f"  wav {data.size / SAMPLE_RATE:.1f}s")
    t0 = time.time()
    text = engine.transcribe(data, build_initial_prompt())
    say(f"  transcribe {time.time() - t0:.2f}s")
    say(f"  >> {text}")
    engine.close()
    _write_probe(out)
    return 0


def _write_probe(lines):
    try:
        (APP_DIR / "probe-result.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


_HW = {"hw": None}


def hardware():
    """Cached hardware profile (one WMI/nvidia-smi probe per process)."""
    if _HW["hw"] is None:
        _HW["hw"] = Hardware()
        log.info(f"hardware: {_HW['hw'].describe()}")
    return _HW["hw"]


def build_engine(prefer_ui=True, force_kind=None):
    """Construct the engine for this machine (does not load the model).

    force_kind overrides the automatic choice — used as a second attempt when
    the preferred engine fails to start on an unknown machine.

    NVIDIA + ct2 model  -> faster-whisper CUDA
    Vulkan GPU + ggml   -> whisper.cpp (Vulkan)
    otherwise           -> faster-whisper CPU int8, whisper.cpp as last resort
    """
    hw = hardware()
    kind = force_kind or choose_engine(hw)
    rec, reason = hw.recommend()
    want_vulkan = kind == "vulkan"

    tier = best_installed_tier(rec, "vulkan" if want_vulkan else "fw") or rec
    ggml, fw_dir = tier_available(tier)
    log.info(f"[engine] kind={kind} tier={tier} reason={reason} "
             f"ggml={getattr(ggml, 'name', None)} fw={getattr(fw_dir, 'name', None)}")

    if kind == "gigaam":
        gdir = find_gigaam_model()
        if gdir is not None:
            eng = GigaamEngine(gdir, cpu_threads())
            log.info(f"[engine] gigaam dir={gdir}")
            return eng
        log.warning("[engine] gigaam model missing — откат на whisper")

    if want_vulkan and SERVER_EXE.exists() and ggml is not None:
        eng = VulkanEngine(ggml, SERVER_PORT, cpu_threads())
        eng.label = f"whisper.cpp Vulkan · {tier}"
        return eng

    if kind == "cuda" and fw_dir is not None:
        size = fw_dir.name.replace("faster-whisper-", "")
        compute = "int8_float16" if COMPUTE_TYPE == "auto" else COMPUTE_TYPE
        eng = FwEngine(size, "cuda", compute, cpu_threads())
        eng.label = f"faster-whisper CUDA · {size}"
        return eng

    if fw_dir is not None:
        size = fw_dir.name.replace("faster-whisper-", "")
        compute = "int8" if COMPUTE_TYPE == "auto" else COMPUTE_TYPE
        eng = FwEngine(size, "cpu", compute, cpu_threads())
        eng.label = f"faster-whisper CPU · {size}"
        return eng

    if SERVER_EXE.exists() and ggml is not None:
        eng = VulkanEngine(ggml, SERVER_PORT, cpu_threads())
        eng.label = f"whisper.cpp CPU · {tier}"
        return eng

    # nothing installed — let faster-whisper report the download attempt
    eng = FwEngine(MODEL_SIZE, "cpu", "int8", cpu_threads())
    eng.label = f"faster-whisper CPU · {MODEL_SIZE}"
    return eng


def engine_kind():
    return choose_engine(hardware())


# ── Main app ────────────────────────────────────────────
def main():
    import ctypes
    import keyboard
    import pystray
    from PIL import Image, ImageDraw

    if not acquire_single_instance_lock():
        log.info("Another instance is running — exiting.")
        ctypes.windll.user32.MessageBoxW(
            0, "VoiceButton уже запущен — ищите значок микрофона в трее.\n"
               "Второй экземпляр не запущен, иначе каждая диктовка вставлялась бы дважды.",
            "VoiceButton", 0x40)
        sys.exit(0)

    if sys.platform == "win32":
        if ctypes.windll.shell32.IsUserAnAdmin() == 0:
            log.warning("Not running as Administrator — the keyboard hook may not reach elevated windows")

    log.info(f"=== VoiceButton {APP_VERSION} (build {APP_BUILD}) start ===")
    if sys.platform == "win32":
        for d in (BIN_DIR, BIN_DIR / "cuda"):
            if d.is_dir():
                try:
                    os.add_dll_directory(str(d))
                except Exception:
                    pass
    log.info(f"app_dir={APP_DIR} frozen={getattr(sys, 'frozen', False)}")

    audio = ThreadedAudio(MIC_DEVICE, MIC_MODE)

    # ── hardware + first-run model choice ───────────────
    hw = hardware()
    rec, reason = hw.recommend()
    log.info(f"recommended model: {rec} ({reason})")
    if not CONFIG_FILE.exists():
        picked = show_model_chooser(hw)
        if picked:
            save_tier_choice(*picked)
            _load_config_file()

    # ── engine ──────────────────────────────────────────
    engine = build_engine()
    log.info(f"engine: {engine.label}")

    # Микрофон здесь больше не открываем: на старте это лишний раз дёргало
    # Bluetooth-гарнитуру (переключение профиля) и добавляло задержку.
    # Поток откроется на первом F9.

    # Loading window (tkinter) while the model loads
    loading = {"win": None}
    if True:
        try:
            import tkinter as tk
            from tkinter import ttk
            win = tk.Tk()
            win.title("VoiceButton")
            win.geometry("460x140")
            win.resizable(False, False)
            win.update_idletasks()
            x = (win.winfo_screenwidth() - 460) // 2
            y = (win.winfo_screenheight() - 140) // 2
            win.geometry(f"+{x}+{y}")
            tk.Label(win, text=f"Загрузка: {engine.label}", font=("Segoe UI", 11, "bold")).pack(pady=(24, 4))
            tk.Label(win, text=str(getattr(engine, 'model_path', MODEL_DIR)), font=("Segoe UI", 8),
                     fg="gray").pack()
            bar = ttk.Progressbar(win, mode="indeterminate", length=400)
            bar.pack(pady=14)
            bar.start(12)
            win.update()
            loading["win"] = win
        except Exception as e:
            log.warning(f"Loading window unavailable: {e}")

    load_err = {"e": None}

    def _load():
        try:
            engine.load()
            engine.warmup()
        except Exception as e:
            log.exception("Engine load failed")
            load_err["e"] = e
        finally:
            if loading["win"] is not None:
                try:
                    loading["win"].after(0, loading["win"].destroy)
                except Exception:
                    pass

    threading.Thread(target=_load, daemon=True).start()
    if loading["win"] is not None:
        try:
            loading["win"].mainloop()
        except Exception:
            pass

    if load_err["e"] is not None:
        # Second chance with the other engine family: on an unknown machine the
        # whisper.cpp binary may be unable to run (illegal instruction on a CPU
        # without AVX-512) or Vulkan may be broken — the other engine often works.
        alt_kind = "fw" if engine_kind() == "vulkan" else "vulkan"
        alt = None
        try:
            alt = build_engine(force_kind=alt_kind)
        except Exception as e:
            log.warning(f"alternative engine ({alt_kind}) unavailable: {e}")
        if alt is not None and alt.label != engine.label:
            log.warning(f"'{engine.label}' failed -> trying '{alt.label}'")
            try:
                alt.load()
                alt.warmup()
                note = str(load_err["e"])
                engine = alt
                load_err["e"] = None
                log.info(f"engine switched to {engine.label}")
                show_info_dialog(
                    "VoiceButton — движок переключён",
                    f"Движок по умолчанию не запустился на этой машине:\n{note}\n\n"
                    f"Работаю на {engine.label}.\n"
                    f"Причину можно посмотреть в логе: {LOG_FILE}")
            except Exception as e:
                log.exception(f"fallback engine {alt.label} also failed: {e}")

    if load_err["e"] is not None:
        show_info_dialog(
            "VoiceButton — ошибка загрузки движка",
            f"{engine.label}\n\n{load_err['e']}\n\nПодробности: {LOG_FILE}", error=True)
        sys.exit(1)

    # ── state ───────────────────────────────────────────
    recording = {"active": False}
    state = {"mode": "idle"}
    history = {"items": [], "index": 0}
    overlay = {"level": 0.0, "visible": False, "file": False, "paused": False}
    file_rec = {"active": False, "paused": False, "path": None, "stop": None, "thread": None}
    icon_ref = {"icon": None}

    def mic_icon(is_recording=False):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        color = (255, 80, 80, 255) if is_recording else (100, 200, 100, 255)
        d.rounded_rectangle([24, 8, 40, 32], radius=8, fill=color)
        d.arc([16, 20, 48, 50], start=0, end=180, fill=color, width=3)
        d.line([32, 48, 32, 56], fill=color, width=3)
        d.line([24, 56, 40, 56], fill=color, width=3)
        return img

    def set_tray(recording_active, text):
        if icon_ref["icon"]:
            try:
                icon_ref["icon"].icon = mic_icon(recording_active)
                icon_ref["icon"].title = f"VoiceButton — {text}"
            except Exception:
                pass

    def notify(text, title="VoiceButton"):
        log.info(f"notify: {text}")
        try:
            if icon_ref["icon"]:
                icon_ref["icon"].notify(text, title)
        except Exception:
            pass

    def play_beep(freq, dur=0.12):
        if not SOUND_FEEDBACK:
            return

        def _b():
            try:
                import winsound
                winsound.Beep(freq, int(dur * 1000))
            except Exception:
                pass

        threading.Thread(target=_b, daemon=True).start()

    # ── recording ───────────────────────────────────────
    cue = {"gen": 0}          # поколение подсказки «старт» (отменяется на стопе)

    def start_recording(mode):
        if not audio.open():
            notify("Микрофон не открывается. Подробности — в логе: " + LOG_FILE)
            set_tray(False, "Нет микрофона")
            return False
        if not audio.start(lead_ms=0):
            notify("Не удалось начать запись с микрофона")
            return False
        recording["active"] = True
        overlay["visible"] = True
        set_tray(True, "Запись...")
        state["mode"] = mode
        log.info(f"● Recording ({mode}) from {audio.info['name']!r} via {audio.info.get('api')}")
        cue["gen"] += 1
        my_gen = cue["gen"]

        def _cue():
            # Пищим, только когда звук реально пошёл: у Bluetooth-гарнитуры
            # (Hands-Free) поток открывается мгновенно, а первые данные приходят
            # через 0.7–2.5 с — раньше бип звучал в пустоту.
            waited = audio.wait_first(timeout=3.0)
            if cue["gen"] != my_gen or not recording["active"]:
                return
            if waited is not None and waited > 0.25:
                log.info(f"mic: звук пошёл через {waited:.2f} с (медленный старт устройства)")
            play_beep(880, 0.10)

        threading.Thread(target=_cue, daemon=True, name="vb-cue").start()
        return True

    def stop_and_transcribe():
        recording["active"] = False
        overlay["visible"] = False
        cue["gen"] += 1
        play_beep(440, 0.15)
        set_tray(False, "Распознавание...")
        try:
            audio_data = audio.stop(keep_open_s=KEEP_OPEN_S)
            dur = audio_data.size / SAMPLE_RATE
            if dur < 0.3:
                log.info("Too short, ignoring.")
                set_tray(False, "Готов")
                return
            peak = float(np.abs(audio_data).max())
            rms = float(np.sqrt(np.mean(audio_data ** 2)))
            log.info(f"dur={dur:.1f}s peak={peak:.4f} rms={rms:.4f}")
            if peak < 0.005:
                log.warning("Audio is SILENT — wrong mic or muted")
                notify("Записана тишина: выбранный микрофон молчит")
                set_tray(False, "Готов")
                return
            t0 = time.time()
            text = engine.transcribe(audio_data, build_initial_prompt())
            log.info(f"transcribed in {time.time() - t0:.2f}s: {text[:120]!r}")
            if text:
                history["items"].append(text)
                history["items"] = history["items"][-HISTORY_SIZE:]
                history["index"] = 0
                update_history_menu()
                paste_text(text)
            else:
                log.info("(no speech detected)")
            set_tray(False, "Готов")
        except Exception:
            log.exception("Transcription failed — hotkeys kept alive")
            set_tray(False, "Ошибка (см. лог)")

    # ── запись транскрибации в файл (transcribations\transc_*.tsc) ──
    def _drain_audio():
        try:
            return audio.drain()
        except Exception:
            log.exception("drain failed")
            return np.zeros(0, dtype=np.float32)

    def start_file_recording():
        if state["mode"] != "idle":
            return False
        if not audio.open():
            notify("Микрофон не открывается. Подробности — в логе: " + LOG_FILE)
            set_tray(False, "Нет микрофона")
            return False
        if not audio.start(lead_ms=0):
            notify("Не удалось начать запись с микрофона")
            return False
        try:
            folder = APP_DIR / "transcribations"
            folder.mkdir(exist_ok=True)
            path = folder / tsc_file_name()
        except Exception:
            log.exception("[file] не создать файл в transcribations")
            try:
                audio.stop()
            except Exception:
                pass
            notify("Не удалось создать файл в папке transcribations")
            return False
        stop_evt = threading.Event()
        file_rec.update(active=True, paused=False, path=str(path), stop=stop_evt, thread=None)
        recording["active"] = True
        state["mode"] = "file"
        overlay.update(visible=True, file=True, paused=False)
        play_beep(880, 0.10)
        set_tray(True, "Запись в файл...")
        log.info(f"● Recording (file) from {audio.info['name']!r} -> {path}")
        t = threading.Thread(target=file_recording_worker, daemon=True, name="vb-file",
                             args=(str(path), stop_evt, _drain_audio,
                                   lambda: bool(file_rec["paused"]),
                                   lambda seg: engine.transcribe(seg, build_initial_prompt())))
        file_rec["thread"] = t
        t.start()
        return True

    def stop_file_recording(reason="stop"):
        if state["mode"] != "file":
            return
        path = file_rec.get("path")
        stop_evt, t = file_rec.get("stop"), file_rec.get("thread")
        if stop_evt:
            stop_evt.set()
        if t is not None:
            t.join(timeout=30)
        try:
            audio.stop(keep_open_s=KEEP_OPEN_S)
        except Exception:
            pass
        recording["active"] = False
        file_rec.update(active=False, paused=False, thread=None, stop=None)
        state["mode"] = "idle"
        overlay.update(visible=False, file=False, paused=False)
        play_beep(440, 0.15)
        set_tray(False, "Готов")
        log.info(f"[file] запись остановлена ({reason}), файл закрыт: {path}")

    def toggle_file_pause():
        if state["mode"] != "file" or not file_rec["active"]:
            return
        file_rec["paused"] = not file_rec["paused"]
        overlay["paused"] = file_rec["paused"]
        log.info(f"[file] пауза {'вкл' if file_rec['paused'] else 'выкл'}")

    def on_file_hotkey(event=None):
        try:
            if state["mode"] == "file":
                stop_file_recording("hotkey")
            elif state["mode"] == "idle":
                start_file_recording()
        except Exception:
            log.exception("on_file_hotkey")

    def paste_text(text):
        import pyperclip
        try:
            saved = pyperclip.paste()
        except Exception:
            saved = None
        lcid = paste_lcid()
        copied = False
        path = "none"
        try:
            if (PASTE_FORMAT or "auto") != "text":
                copied = clipboard_set_rich(text, lcid, PASTE_FORMAT)
                if copied:
                    path = "html+text"
            if not copied:
                copied = bool(lcid) and clipboard_set_text(text, lcid)
                if copied:
                    path = "text+locale"
            if not copied:
                pyperclip.copy(text)
                copied = True
                path = "pyperclip"
                if lcid:
                    log.warning("clipboard locale not set — pasted text may be spell-checked as English")
        except Exception as e:
            log.error(f"clipboard copy failed: {e}")
        # Проверяем, что в буфере действительно наш текст: если буфер занят
        # другим процессом, Ctrl+V вставил бы чужое содержимое.
        got = clipboard_get_text() if copied else None
        if got is None or got.strip() != text.strip():
            log.error("paste aborted: clipboard is locked or holds foreign text "
                      f"(got {0 if got is None else len(got)} chars, want {len(text)})")
            play_beep(220, 0.25)
            notify("Буфер обмена занят другим приложением — текст не вставлен")
            set_tray(True, "Буфер обмена занят")
            return False
        log.info(f"paste: via {path} (format={PASTE_FORMAT}), {len(text)} chars, lcid={lcid}")
        time.sleep(0.05)
        try:
            keyboard.press("ctrl")
            keyboard.press("v")
            keyboard.release("v")
            keyboard.release("ctrl")
        except Exception as e:
            log.error(f"Ctrl+V failed: {e}")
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

    # ── hotkeys ─────────────────────────────────────────
    def on_press(event=None):
        try:
            if state["mode"] == "continuous":
                stop_and_transcribe()
                state["mode"] = "idle"
                return
            if state["mode"] == "idle":
                start_recording("ptt")
        except Exception:
            log.exception("on_press")

    def on_release(event=None):
        try:
            if state["mode"] == "ptt":
                state["mode"] = "idle"
                stop_and_transcribe()
        except Exception:
            log.exception("on_release")

    def on_continuous(event=None):
        try:
            if state["mode"] == "continuous":
                stop_and_transcribe()
                state["mode"] = "idle"
            elif state["mode"] == "idle":
                if start_recording("continuous"):
                    log.info("Continuous mode on")
        except Exception:
            log.exception("on_continuous")

    def on_history(event=None):
        items = history["items"]
        if not items:
            return
        i = history["index"] % len(items)
        paste_text(items[len(items) - 1 - i])
        history["index"] = i + 1

    # ── overlay ─────────────────────────────────────────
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
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        canvas = tk.Canvas(root, width=BAR_W, height=BAR_H, bg="#1c1c1c", highlightthickness=0)
        canvas.pack()

        bar = canvas.create_rectangle(0, 0, 0, BAR_H, fill="#39d353", width=0)

        # кнопка 1: двойная иконка Play ▶ и Pause ‖ (активен значок текущего состояния)
        pp_bg = canvas.create_rectangle(x_pp, 0, x_pp + BTN_W, BTN_H, fill="#2d333b", width=0, state="hidden")
        play = canvas.create_polygon(x_pp + 6, cy - 5, x_pp + 6, cy + 5, x_pp + 15, cy,
                                     fill="#6e7681", width=0, state="hidden")
        pb1 = canvas.create_rectangle(x_pp + 21, cy - 5, x_pp + 24, cy + 5,
                                      fill="#6e7681", width=0, state="hidden")
        pb2 = canvas.create_rectangle(x_pp + 27, cy - 5, x_pp + 30, cy + 5,
                                      fill="#6e7681", width=0, state="hidden")
        # кнопка 2: красный Stop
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
                stop_file_recording("кнопка Stop")

        canvas.bind("<Button-1>", on_click)

        def tick():
            lvl = min(1.0, audio.level * 8.0)
            want = bool(overlay.get("file"))
            if want != ui["file"]:
                apply_mode(want)
            if ui["file"]:
                canvas.coords(bar, BAR_X, BAR_Y, BAR_X + int(BAR_W * lvl), BAR_Y + BAR_H)
                paused = bool(overlay.get("paused"))
                canvas.itemconfigure(play, fill="#ffffff" if not paused else "#6e7681")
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

    if OVERLAY_ENABLED:
        threading.Thread(target=lambda: overlay_loop(), daemon=True).start()

    # ── tray menu ───────────────────────────────────────
    def _switch_mic(name):
        def _do(icon, item):
            global MIC_DEVICE
            MIC_DEVICE = name
            audio.pref = name
            audio.reset()
            try:
                _save_ini_setting("audio", "mic", name)
            except Exception as e:
                log.error(f"Mic save failed: {e}")
            ok = audio.open()
            if ok:
                audio.close()
                notify(f"Микрофон: {audio.info['name']}")
                set_tray(False, "Готов")
            else:
                notify(f"Микрофон недоступен: {name}\n{audio.info.get('err', '')}")
                set_tray(False, "Микрофон недоступен")
            try:
                icon.menu = build_menu()
            except Exception:
                pass
        return _do

    def _switch_vulkan_model(path):
        def _do(icon, item):
            try:
                _save_ini_setting("model", "engine", "vulkan")
                _save_ini_setting("model", "file", Path(path).name)
            except Exception as e:
                log.error(f"Model save failed: {e}")
            if restart_self():
                on_exit(icon, None)
        return _do

    def _switch_gigaam():
        def _do(icon, item):
            try:
                _save_ini_setting("model", "engine", "gigaam")
            except Exception as e:
                log.error(f"Model save failed: {e}")
            if restart_self():
                on_exit(icon, None)
        return _do

    def _switch_fw_model(size):
        def _do(icon, item):
            try:
                _save_ini_setting("model", "size", size)
                _save_ini_setting("model", "engine", "cuda" if hardware().cuda else "fw")
                _save_ini_setting("model", "file", "")
            except Exception as e:
                log.error(f"Model save failed: {e}")
            if restart_self():
                on_exit(icon, None)
        return _do

    def _toggle_beeps(icon, item):
        global SOUND_FEEDBACK
        SOUND_FEEDBACK = not SOUND_FEEDBACK
        try:
            _save_ini_setting("feedback", "sound", "true" if SOUND_FEEDBACK else "false")
        except Exception:
            pass
        try:
            icon.menu = build_menu()
        except Exception:
            pass

    def _open_log(icon, item):
        try:
            os.startfile(LOG_FILE)  # noqa: S606
        except Exception:
            pass

    def build_mic_menu():
        cur_name = audio.info["name"] if audio.info.get("ok") else (MIC_DEVICE or "системный (по умолчанию)")
        items = [pystray.MenuItem(f"Текущий: {cur_name[:44]}", None, enabled=False),
                 pystray.MenuItem(f"Режим: {MIC_MODE} ({audio.info.get('tag', '-')})", None, enabled=False),
                 pystray.Menu.SEPARATOR]
        if MIC_DEVICE:
            items.append(pystray.MenuItem("Системный (по умолчанию)",
                                          _switch_mic(""), checked=lambda item: False))
        else:
            items.append(pystray.MenuItem("Системный (по умолчанию)", None, enabled=False, checked=lambda item: True))
        items.append(pystray.Menu.SEPARATOR)
        try:
            devs = AudioInput.unique_names()
        except Exception:
            devs = []
        for d in devs:
            pretty = _pretty_mic_name(d["name"])
            label = pretty if len(pretty) <= 56 else pretty[:56] + "…"
            is_cur = (MIC_DEVICE or "").lower() in d["name"].lower() and bool(MIC_DEVICE)
            items.append(pystray.MenuItem(label, _switch_mic(d["name"]) if not is_cur else None,
                                          enabled=not is_cur, checked=lambda item: is_cur))
        return items

    def build_model_menu():
        hw = hardware()
        rec, reason = hw.recommend()
        items = [
            pystray.MenuItem(f"Движок: {engine.label}", None, enabled=False),
            pystray.MenuItem(f"Железо: {hw.describe()}", None, enabled=False),
            pystray.MenuItem(f"Рекомендуется: {rec} — {reason}", None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        cur_ggml = getattr(engine, "model_path", None)
        cur_fw = getattr(engine, "size", None)
        cur_gigaam = isinstance(engine, GigaamEngine)

        if find_gigaam_model() is not None:
            items.append(pystray.MenuItem("GigaAM v4 — русский, со знаками (ONNX)",
                                          None if cur_gigaam else _switch_gigaam(),
                                          checked=lambda item, c=cur_gigaam: c,
                                          enabled=not cur_gigaam))
            items.append(pystray.Menu.SEPARATOR)

        ggml = find_ggml_models()
        if ggml:
            items.append(pystray.MenuItem("whisper.cpp — Vulkan (AMD/Intel/NVIDIA) или CPU",
                                          None, enabled=False))
            for p in ggml:
                label = p.name.replace("ggml-", "").replace(".bin", "")
                is_cur = cur_ggml is not None and Path(p) == Path(cur_ggml)
                items.append(pystray.MenuItem(f"  {label}",
                                              None if is_cur else _switch_vulkan_model(p),
                                              checked=lambda item, c=is_cur: c,
                                              enabled=not is_cur))
        fw = find_fw_models()
        if fw:
            items.append(pystray.Menu.SEPARATOR)
            items.append(pystray.MenuItem("faster-whisper — CUDA (NVIDIA) или CPU",
                                          None, enabled=False))
            for p in fw:
                size = p.name.replace("faster-whisper-", "")
                is_cur = (cur_fw or "") == size
                items.append(pystray.MenuItem(f"  {size}",
                                              None if is_cur else _switch_fw_model(size),
                                              checked=lambda item, c=is_cur: c,
                                              enabled=not is_cur))
        items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(f"Папка моделей: {MODEL_DIR}", None, enabled=False))
        return items

    def build_menu():
        items = [
            pystray.MenuItem("VoiceButton", None, enabled=False),
            pystray.MenuItem(f"Версия {APP_VERSION} ({APP_BUILD})", None, enabled=False),
            pystray.MenuItem(f"{HOTKEY.upper()} — говорить, {CONTINUOUS_HOTKEY.upper()} — непрерывно", None, enabled=False),
            pystray.MenuItem(f"{HISTORY_KEY.upper()} — вставить из истории ({len(history['items'])})", None, enabled=False),
            pystray.MenuItem(f"{FILE_HOTKEY.upper()} — запись транскрибации в файл", None, enabled=False),
            pystray.MenuItem("Горячие клавиши…", _choose_hotkeys),
            pystray.Menu.SEPARATOR,
        ]
        if history["items"]:
            sub = [pystray.MenuItem(t if len(t) <= 50 else t[:50] + "...",
                                    (lambda idx: (lambda icon, item: paste_text(history["items"][idx])))(
                                        len(history["items"]) - 1 - pos))
                   for pos, t in enumerate(reversed(history["items"]))]
            items += [pystray.MenuItem("История", pystray.Menu(*sub)), pystray.Menu.SEPARATOR]
        items += [
            pystray.MenuItem("Модель", pystray.Menu(*build_model_menu())),
            pystray.MenuItem("Микрофон", pystray.Menu(*build_mic_menu())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Звук (пищалки)", _toggle_beeps, checked=lambda item: SOUND_FEEDBACK),
            pystray.MenuItem("Открыть лог", _open_log),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda icon, item: on_exit(icon, item)),
        ]
        return pystray.Menu(*items)

    def update_history_menu():
        if icon_ref["icon"]:
            try:
                icon_ref["icon"].menu = build_menu()
            except Exception:
                pass

    def on_exit(icon, item):
        log.info("Exiting...")
        try:
            if state["mode"] == "file":
                stop_file_recording("exit")
        except Exception:
            pass
        try:
            audio.close()
        except Exception:
            pass
        try:
            engine.close()
        except Exception:
            pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        try:
            if icon:
                icon.stop()
        except Exception:
            pass

    def register_hotkeys():
        """Перевесить хуки на текущие HOTKEY/CONTINUOUS_HOTKEY/HISTORY_KEY."""
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        def _bind(name, down, up=None):
            if "+" in name:
                try:
                    bind_combo_hotkey(name, down, up)
                except Exception as e:
                    log.error(f"hotkey '{name}' не зарегистрирован: {e}")
                return
            try:
                keyboard.on_press_key(name, down, suppress=False)
                if up:
                    keyboard.on_release_key(name, up, suppress=False)
            except Exception as e:
                log.error(f"hotkey '{name}' не зарегистрирован: {e}")

        _bind(HOTKEY, on_press, on_release)
        _bind(CONTINUOUS_HOTKEY, on_continuous)
        _bind(HISTORY_KEY, on_history)
        _bind(FILE_HOTKEY, on_file_hotkey)

    def _choose_hotkeys(icon, item):
        def _ask():
            global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, FILE_HOTKEY
            try:
                keyboard.unhook_all()   # чтобы нажатие клавиши не запускало запись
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
                    log.info(f"hotkeys changed: {HOTKEY} / {CONTINUOUS_HOTKEY} / {HISTORY_KEY} / {FILE_HOTKEY}")
            except Exception:
                log.exception("hotkey dialog failed")
            register_hotkeys()
            try:
                if icon_ref["icon"]:
                    icon_ref["icon"].menu = build_menu()
            except Exception:
                pass
        threading.Thread(target=_ask, daemon=True).start()

    if "--file-test" in sys.argv:
        secs = 5.0
        try:
            secs = float(sys.argv[sys.argv.index("--file-test") + 1])
        except Exception:
            pass
        ok = start_file_recording()
        time.sleep(secs)
        stop_file_recording("file-test")
        fpath = file_rec.get("path")
        content = ""
        if fpath and Path(fpath).exists():
            content = Path(fpath).read_text(encoding="utf-8")
        log.info(f"[file-test] ok={ok} path={fpath} chars={len(content)} text={content[:100]!r}")
        sys.exit(0 if ok else 2)

    register_hotkeys()

    tip = f"VoiceButton — {engine.label}"
    icon = pystray.Icon("VoiceButton", mic_icon(False), tip, menu=build_menu())
    icon_ref["icon"] = icon
    log.info(f"Ready. {HOTKEY.upper()} hold / {CONTINUOUS_HOTKEY.upper()} continuous / "
             f"{HISTORY_KEY.upper()} history / {FILE_HOTKEY.upper()} file")
    icon.run()
    log.info("Tray stopped — exit")


def run_clipboard_test():
    """Put a sample phrase on the clipboard exactly as dictation does.

    Lets the user tell a clipboard/Office problem apart from a recognition
    problem: paste it into Outlook manually and look at the underlining.
    """
    text = ("Проверка вставки. Если этот текст в Outlook подчёркнут красным — "
            "дело в буфере обмена, а не в распознавании речи.")
    lcid = paste_lcid()
    ok = False
    try:
        ok = bool(lcid) and clipboard_set_text(text, lcid)
        if not ok:
            import pyperclip
            pyperclip.copy(text)
    except Exception as e:
        log.error(f"clipboard test failed: {e}")
    lcid_txt = f"0x{lcid:04X}" if lcid else "не задан ([paste] locale = off)"
    log.info(f"clipboard test: set={ok} lcid={lcid_txt}")
    msg = chr(10).join([
        "Текст помещён в буфер обмена.",
        "",
        "1. Откройте новое письмо в Outlook и нажмите Ctrl+V.",
        "2. Если подчёркнуто красным — проблема в буфере/Office.",
        "3. Если нет — буфер в порядке, дело в распознавании.",
        "",
        f"LCID: {lcid_txt}",
    ])
    show_info_dialog("VoiceButton — тест буфера обмена", msg)


if __name__ == "__main__":
    if "--clipboard-test" in sys.argv:
        run_clipboard_test()
        sys.exit(0)
    if "--probe" in sys.argv:
        wav = None
        rec = 0.0
        if "--wav" in sys.argv:
            wav = sys.argv[sys.argv.index("--wav") + 1]
        if "--record" in sys.argv:
            rec = float(sys.argv[sys.argv.index("--record") + 1])
        sys.exit(run_probe(wav, rec))
    main()
