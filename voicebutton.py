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
import queue
import logging
import gc
import tempfile
from pathlib import Path
import numpy as np

# ── Config ──────────────────────────────────────────────
MODEL_SIZE = "medium"       # tiny/base/small/medium/large-v2/large-v3
# Recognition engine. "auto": GigaAM on a machine without NVIDIA, Whisper on
# CUDA. "gigaam" / "whisper" force one (the CPU release is built with gigaam).
ENGINE = "auto"
# True only in the Lite build (build_releases.py patches it): just the button —
# F9 dictation + F10 continuous + mic choice. No file/meeting/online capture, no
# history, help, hotkey dialog; faster-whisper, PyAV and pyaudiowpatch are left
# out of that bundle. With False nothing below changes.
LITE = False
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
SOUND_FEEDBACK = True       # master switch: any beep at all
BEEP_START = True           # beep when recording starts   (local option)
BEEP_STOP = True            # beep when recording stops    (local option)
OVERLAY_ENABLED = True      # mic level bar overlay while recording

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
APP_VERSION = "1.7.4"
# ── Build-time overrides (H28) ──────────────────────────
# build_releases.py never edits this file: it writes a generated module
# voicebutton_buildcfg.py next to it (git-ignored) with the values for ONE
# variant, and deletes it when done. A plain source run simply has no module.
try:
    import voicebutton_buildcfg as _bcfg
except Exception:
    _bcfg = None
if _bcfg is not None:
    MODEL_SIZE = getattr(_bcfg, "MODEL_SIZE", MODEL_SIZE)
    ENGINE = getattr(_bcfg, "ENGINE", ENGINE)
    LITE = getattr(_bcfg, "LITE", LITE)
    APP_VERSION = getattr(_bcfg, "APP_VERSION", APP_VERSION)
LOG_TEXTS = False          # write dictation texts into the log (privacy: off by default)
LOG_WINDOW_TITLES = False  # write the foreground window title (client/e-mail subj.) into the log (privacy: off)
MEETING_DIR = os.path.join(Path.home(), "Documents", "VoiceButton", "Meetings")
MEETING_HOTKEY = ""        # meeting record toggle key; empty = tray only
ONLINE_HOTKEY = ""         # online meeting (system sound + mic) toggle key; empty = tray only
HELP_HOTKEY = ""           # open the Help window; empty = tray only
RELEASES_URL = "https://github.com/NIKITANDRRR/voicebuttonwindows/releases"
DOCS_URL = "https://github.com/NIKITANDRRR/voicebuttonwindows"  # README (RU/EN), setup guides
CHANNEL_URL = "https://t.me/shtuki_delaem"  # «Мы там штуки делаем» — канал автора
# Autostart with Windows = one value under HKCU (no admin needed). The value's
# presence IS the state, so the tray checkbox has nothing else to keep in sync.
AUTOSTART_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "VoiceButton"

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

# ── UI language (RU / EN) ──────────────────────────────
# Russian is the source of truth for UI strings; _EN holds the English
# translations and T(s) returns the one for the active language.
UI_LANGUAGE = "auto"   # "auto" = follow the Windows display language; "ru"/"en" force one
_UI = "ru"             # resolved language, set after the config is loaded

_EN = {
    # tray / menu
    "Справка": "Help",
    "История": "History",
    "Движок": "Engine",
    "Модель": "Model",
    "Микрофон": "Microphone",
    "Сигналы": "Beeps",
    "Язык": "Language",
    "Выход": "Exit",
    "Распознать файл…": "Transcribe file…",
    "■ Остановить запись": "■ Stop recording",
    "Записать встречу": "Record meeting",
    "■ Остановить онлайн-встречу": "■ Stop online meeting",
    "Записать онлайн-встречу": "Record online meeting",
    "Открыть папку с расшифровками": "Open transcripts folder",
    "Открыть папку с журналом": "Open log folder",
    "Запускать с Windows": "Start with Windows",
    "Открыть настройки (voicebutton.ini)": "Open settings (voicebutton.ini)",
    "Перезапустить": "Restart",
    "О программе…": "About…",
    "Канал автора": "Author's channel",
    "Закрыть": "Close",
    "Текст не вставлен: окно сменилось. Текст в истории — {K}.":
        "Not pasted: the window changed. The text is in history — {K}.",
    "Ошибка записи встречи: файл может быть неполным ({e})":
        "Meeting recording error: the file may be incomplete ({e})",
    "Ошибка записи онлайн-встречи: файл может быть неполным ({e})":
        "Online meeting recording error: the file may be incomplete ({e})",
    "Нельзя менять клавиши во время записи — остановите её сначала":
        "Cannot change hotkeys during a recording — stop it first",
    "Не удалось начать запись встречи: {e}":
        "Could not start the meeting recording: {e}",
    "Страница релизов": "Releases page",
    "Папка расшифровок": "Transcripts folder",
    # hotkey dialog
    "Горячие клавиши…": "Hotkeys…",
    "VoiceButton — горячие клавиши": "VoiceButton — hotkeys",
    "Горячие клавиши": "Hotkeys",
    "Щёлкните по полю и нажмите клавишу — Ctrl, Shift или Alt можно удерживать (Ctrl+Shift+F9).":
        "Click a field, then press a key — Ctrl, Shift or Alt may be held (Ctrl+Shift+F9).",
    "Удерживать: диктовка": "Hold to talk",
    "Вставить из истории": "Paste from history",
    "Запись встречи": "Record meeting",
    "Запись онлайн-встречи": "Record online meeting",
    "нажмите клавишу...": "press a key...",
    "Эта клавиша не поддерживается — F1–F12, Pause, Insert, буква...":
        "This key is not supported — F1–F12, Pause, Insert, a letter...",
    "{k} уже занято другой командой": "{k} is already used by another action",
    "Клавиши должны быть разными": "The keys must be different",
    "Клавиша диктовки не может быть пустой": "The dictation key cannot be empty",
    "Сохранить": "Save",
    "Отмена": "Cancel",
    "Документация": "Documentation",
    # words
    "вкл": "on",
    "выкл": "off",
    "да": "yes",
    "нет": "no",
    "(текущий)": "(current)",
    "только из трея": "from the tray menu",
    "из меню трея": "from the tray menu",
    "клавиша {k}": "key {k}",
    " (бета)": " (beta)",
    # templates
    "Системный по умолчанию": "System default",
    "Системный по умолчанию — {name}": "System default — {name}",
    "Текущий: {name}": "Current: {name}",
    "Общий сигнал": "All beeps",
    "Нет доступа к микрофону — проверьте разрешения Windows":
        "No microphone access — check the Windows privacy settings",
    "VoiceButton запущен — значок в области уведомлений (возможно, в скрытых). Зажмите {K} и говорите.":
        "VoiceButton is running — its icon is in the notification area (possibly hidden). Hold {K} and speak.",
    "VoiceButton — работаю на процессоре": "VoiceButton — running on the CPU",
    "Whisper {size} требует ~{gb} ГБ видеопамяти, у видеокарты {have:.0f} ГБ.\n"
    "Распознавание будет идти на процессоре — медленнее.\n\n"
    "Совет: трей → Модель → модель поменьше (отмечена ★).":
        "Whisper {size} needs ~{gb} GB of VRAM, your GPU has {have:.0f} GB.\n"
        "Recognition will run on the CPU — slower.\n\n"
        "Tip: tray → Model → a smaller model (marked ★).",
    "Whisper не запустился на видеокарте:\n{err}\n\n"
    "Работаю на процессоре — медленнее. Обновите драйвер NVIDIA.":
        "Whisper failed to start on the GPU:\n{err}\n\n"
        "Running on the CPU — slower. Update the NVIDIA driver.",
    "Сигнал начала записи": "Beep at record start",
    "Сигнал окончания записи": "Beep at record stop",
    "{K} — удерживать: диктовка, {C} — непрерывный": "{K} hold = talk, {C} = continuous",
    "{K} — вставить из истории (последние {N})": "{K} = paste from history ({N} last)",
    " — не хватает видеопамяти": " — not enough VRAM",
    # tray tooltip states
    "Готов": "Ready",
    "Идёт запись…": "Recording…",
    "Идёт распознавание…": "Transcribing…",
    "Микрофон не найден": "No microphone found",
    "Ошибка (см. журнал)": "Error (see log)",
    "● Запись встречи…": "● Meeting recording…",
    "Идёт распознавание встречи…": "Transcribing meeting…",
    "● Онлайн-встреча…": "● Online meeting…",
    "Идёт распознавание онлайн-встречи…": "Transcribing online meeting…",
    "Режим CPU (нет GPU)": "CPU mode (no GPU)",
    # notifications
    "Похоже, не тот микрофон — выберите его в меню «Микрофон»": "Wrong microphone? Pick yours under Microphone",
    "Встреча распознана — текст в папке Meetings (трей → Открыть папку с расшифровками)": "Meeting transcribed — text in the Meetings folder (tray → Open transcripts folder)",
    "Захват системного звука недоступен: нет библиотеки PyAudioWPatch": "System audio capture unavailable: PyAudioWPatch library missing",
    "Не удалось начать онлайн-встречу: {e}": "Could not start the online meeting: {e}",
    "Речь не найдена": "No speech found",
    "Они": "They",
    "Я": "Me",
    "Онлайн-встреча распознана: {n} реплик — текст в папке Meetings": "Online meeting transcribed: {n} lines — text in the Meetings folder",
    "Распознавание онлайн-встречи не удалось — подробности в журнале": "Online meeting transcription failed — see the log",
    "Не удалось изменить автозапуск (запись в реестр недоступна)": "Could not change autostart (registry key unavailable)",
    # F1 transcribe window
    "VoiceButton — Распознать файл": "VoiceButton — Transcribe file",
    "Выберите аудиозапись": "Choose an audio file",
    "Сохранено: {p}": "Saved: {p}",
    "Остановлено пользователем.": "Stopped by user.",
    "Распознаю: {p}": "Transcribing: {p}",
    "Текст сохранён рядом: {p}": "Text saved next to: {p}",
    "ОШИБКА: {e}": "ERROR: {e}",
    "Готово.": "Done.",
    "Выбрать файлы…": "Choose files…",
    "Распознать": "Transcribe",
    "Пропустить остальные": "Skip the rest",
    "Очистить": "Clear",
    "Сохранить как…": "Save as…",
    "Все файлы": "All files",
    # model chooser / loading / download windows
    "VoiceButton — выберите модель": "VoiceButton — choose model",
    "Выберите модель Whisper": "Choose a Whisper model",
    "Ваше оборудование: {reason}": "Your hardware: {reason}",
    "★ рекомендуется": "★ recommended",
    "По умолчанию": "Use default",
    "Загрузка модели {shown} ({size})": "Downloading {shown} model ({size})",
    "Первый запуск — подождите.": "First run only — please wait.",
    "Загрузка модели {shown}…": "Loading {shown} model…",
    "Загрузка модели {label}": "Downloading {label} model",
    "Подключение к huggingface.co…": "Connecting to huggingface.co…",
    "Только первый запуск — модель ~0.25 ГБ, сохраняется для будущих запусков.": "First run only — the model is ~0.25 GB and is saved for future runs.",
    "Нет данных {n} с — проверьте сеть/прокси": "No data for {n} s — check network/proxy",
    "Файл {i}/{n}: {name} · прошло {t} с": "File {i}/{n}: {name} · elapsed {t} s",
    # error dialogs
    "VoiceButton — ошибка загрузки": "VoiceButton — Download failed",
    "Не удалось скачать {label}:\n{err}\n\nПроверьте доступ к huggingface.co (сеть/прокси).\nЖурнал: {log}": "Could not download {label}:\n{err}\n\nCheck network/proxy access to huggingface.co.\nLog: {log}",
    "VoiceButton — ошибка": "VoiceButton — Error",
    "Движок не запустился:\n{err}": "Engine failed to start:\n{err}",
    "Не удалось загрузить Whisper {size}:\n{err}": "Failed to load Whisper {size}:\n{err}",
    "Не удалось загрузить {model}:\n{err}": "Failed to load {model}:\n{err}",
    "VoiceButton — не хватает видеопамяти": "VoiceButton — Not Enough VRAM",
    "Whisper {size} требует ~{gb} ГБ видеопамяти.\nУ вашей видеокарты {have:.0f} ГБ.\n\nВыберите модель поменьше: трей → Модель → отмеченную ★\n(рекомендована для вашей видеокарты).": "Whisper {size} requires ~{gb} GB VRAM.\nYour GPU has {have:.0f} GB.\n\nPick a smaller model: tray menu → Model → choose one\nmarked ★ (recommended for your GPU).",
    # single-instance / fatal dialogs
    "VoiceButton уже запущен — ищите зелёный значок микрофона в трее.\nЭто окно сейчас закроется, второй экземпляр запущен не будет (иначе каждая диктовка вставлялась бы дважды).": "VoiceButton is already running — look for the green microphone icon in the tray.\nThis window will close and no second copy will start (otherwise every dictation would paste twice).",
    "VoiceButton не запустился:\n\n{err}\n\nПолный лог:\n{log}": "VoiceButton failed to start:\n\n{err}\n\nFull log:\n{log}",
    # settings header written to a fresh ini
    "; VoiceButton — настройки этой машины (пример: voicebutton.ini.example).\n; Удалите файл, чтобы вернуть значения по умолчанию.\n; Правки действуют после перезапуска: трей → Перезапустить.\n": "; VoiceButton — settings for this machine (example: voicebutton.ini.example).\n; Delete the file to return to the defaults.\n; Edits apply after a restart: tray → Restart.\n",
    # progress-window titles
    "VoiceButton — распознавание встречи": "VoiceButton — transcribing meeting",
    "VoiceButton — распознавание онлайн-встречи": "VoiceButton — transcribing online meeting",
    # about window
    "О программе — VoiceButton": "About — VoiceButton",
    "Справка — VoiceButton": "Help — VoiceButton",
    "Голосовой ввод: держите клавишу, говорите, отпустите — текст вставится в окно.": "Voice input: hold the key, speak, release — the text pastes into the window.",
    "Движок: {v}": "Engine: {v}",
    "Микрофон: {v}": "Microphone: {v}",
    "Клавиши: {v}": "Keys: {v}",
    "говорить (удерживать)": "hold to talk",
    "непрерывный режим": "continuous mode",
    "вставить из истории": "paste from history",
    "Встреча: {v} · онлайн-встреча: {w}": "Meeting: {v} · online meeting: {w}",
    "Запуск с Windows: {v} (переключается в меню трея)": "Start with Windows: {v} (toggle in the tray menu)",
    "Настройки: {v}": "Settings: {v}",
    "Журнал: {v}": "Log: {v}",
    "Расшифровки встреч: {v}": "Meeting transcripts: {v}",
    "Модели: {v}": "Models: {v}",
    # VRAM advice (recommend_model reasons)
    "нет NVIDIA GPU — small на CPU (int8)": "no NVIDIA GPU — small on CPU int8",
    "{gb:.0f} GB VRAM — large-v3 поместится": "{gb:.0f} GB VRAM — large-v3 fits",
    "{gb:.0f} GB VRAM — medium поместится": "{gb:.0f} GB VRAM — medium fits",
    "{gb:.0f} GB VRAM — small поместится": "{gb:.0f} GB VRAM — small fits",
    "{gb:.0f} GB VRAM — base поместится": "{gb:.0f} GB VRAM — base fits",
}


def _system_ui_is_english():
    try:
        import ctypes
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return (langid & 0x3FF) == 0x09  # primary language 0x09 = English
    except Exception:
        return False


def _system_ui_is_russian():
    try:
        import ctypes
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return (langid & 0x3FF) == 0x19  # primary language 0x19 = Russian
    except Exception:
        return False


def resolve_ui_language():
    if UI_LANGUAGE == "en":
        return "en"
    if UI_LANGUAGE == "ru":
        return "ru"
    # R6 (22.12): a German/Chinese/etc. Windows must not get a Russian menu —
    # Russian only when Windows itself is Russian, English for everyone else.
    return "ru" if _system_ui_is_russian() else "en"


def T(s):
    """UI string for the active language (Russian passes through unchanged)."""
    return _EN.get(s, s) if _UI == "en" else s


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
    # H21: the level must be in the line — the release gate (and a human reading
    # the journal) could not tell an error from an info line without it.
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(fh)

# ── External config file (voicebutton.ini) ───────────────
# Optional per-machine overrides, so repo code and installed copies
# never diverge: work laptop can run small/cpu while home PC runs
# medium/cuda — same code, different ini. See voicebutton.ini.example.
CONFIG_FILE = Path(
    sys.executable if getattr(sys, "frozen", False) else __file__
).with_suffix(".ini")
# README and voicebutton.ini.example said "voicebutton.ini": accept it as a
# fallback when the per-exe name (voicebutton-cpu.ini …) does not exist.
if not CONFIG_FILE.exists() and CONFIG_FILE.with_name("voicebutton.ini").exists():
    CONFIG_FILE = CONFIG_FILE.with_name("voicebutton.ini")


def _load_config_file():
    global MODEL_SIZE, DEVICE, COMPUTE_TYPE, BEAM_SIZE, LANGUAGE, MIC_DEVICE
    global ENGINE, GIGAAM_MODEL, TERM_FIXES
    global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, HISTORY_SIZE, INITIAL_PROMPT, VOCABULARY, MODEL_CACHE_DIR
    global SOUND_FEEDBACK, OVERLAY_ENABLED, BEEP_START, BEEP_STOP
    global LOG_TEXTS, LOG_WINDOW_TITLES, MEETING_DIR, MEETING_HOTKEY, ONLINE_HOTKEY, HELP_HOTKEY, UI_LANGUAGE
    global PASTE_LOCALE, PASTE_FORMAT

    import configparser
    parser = configparser.ConfigParser(interpolation=None)  # literal %USERPROFILE% etc.
    if not CONFIG_FILE.exists():
        return
    if not parser.read(CONFIG_FILE, encoding="utf-8"):
        log.warning(f"Config file unreadable: {CONFIG_FILE}")
        return
    log.info(f"Config loaded: {CONFIG_FILE}")

    try:
        MODEL_SIZE = parser.get("model", "size", fallback=MODEL_SIZE)
        DEVICE = parser.get("model", "device", fallback=DEVICE).lower()
        COMPUTE_TYPE = parser.get("model", "compute", fallback=COMPUTE_TYPE).lower()
        _engine = parser.get("model", "engine", fallback=ENGINE).strip().lower()
        if _engine in ("auto", "gigaam", "whisper"):
            ENGINE = _engine
        else:
            log.warning(f"Unknown engine '{_engine}' in {CONFIG_FILE} — keeping '{ENGINE}'")
        GIGAAM_MODEL = parser.get("model", "gigaam", fallback=GIGAAM_MODEL).strip() or GIGAAM_MODEL
        BEAM_SIZE = max(1, parser.getint("model", "beam", fallback=BEAM_SIZE))
        _lang = parser.get("model", "language", fallback=LANGUAGE).strip().lower()
        LANGUAGE = None if _lang in ("", "auto") else _lang

        _mic = parser.get("audio", "mic", fallback="").strip()
        MIC_DEVICE = _mic if _mic else None

        HOTKEY = parser.get("hotkeys", "ptt", fallback=HOTKEY).strip().lower()
        CONTINUOUS_HOTKEY = parser.get("hotkeys", "continuous", fallback=CONTINUOUS_HOTKEY).strip().lower()
        HISTORY_KEY = parser.get("hotkeys", "history", fallback=HISTORY_KEY).strip().lower()
        HISTORY_SIZE = max(1, parser.getint("hotkeys", "history_size", fallback=HISTORY_SIZE))
        MEETING_HOTKEY = parser.get("hotkeys", "meeting", fallback=MEETING_HOTKEY).strip().lower()
        ONLINE_HOTKEY = parser.get("hotkeys", "online", fallback=ONLINE_HOTKEY).strip().lower()
        HELP_HOTKEY = parser.get("hotkeys", "help", fallback=HELP_HOTKEY).strip().lower()
        _ui = parser.get("ui", "language", fallback=UI_LANGUAGE).strip().lower()
        PASTE_LOCALE = parser.get("paste", "locale", fallback=PASTE_LOCALE).strip().lower()
        PASTE_FORMAT = parser.get("paste", "format", fallback=PASTE_FORMAT).strip().lower()
        if _ui in ("auto", "ru", "en"):
            UI_LANGUAGE = _ui

        SOUND_FEEDBACK = parser.getboolean("feedback", "sound", fallback=SOUND_FEEDBACK)
        # Per-beep switches: default to the master value, so old ini files keep working.
        BEEP_START = parser.getboolean("feedback", "beep_start", fallback=SOUND_FEEDBACK)
        BEEP_STOP = parser.getboolean("feedback", "beep_stop", fallback=SOUND_FEEDBACK)
        OVERLAY_ENABLED = parser.getboolean("feedback", "overlay", fallback=OVERLAY_ENABLED)
        LOG_TEXTS = parser.getboolean("log", "texts", fallback=LOG_TEXTS)
        LOG_WINDOW_TITLES = parser.getboolean("log", "titles", fallback=LOG_WINDOW_TITLES)
        _mdir = parser.get("meetings", "dir", fallback="").strip()
        if _mdir:
            MEETING_DIR = os.path.expandvars(os.path.expanduser(_mdir))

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
            # a relative cache_dir is relative to the ini/exe folder, so the whole
            # folder (exe + ini + model\) can be moved or handed to another PC
            if not os.path.isabs(_cache):
                _cache = os.path.normpath(os.path.join(str(CONFIG_FILE.parent), _cache))
            MODEL_CACHE_DIR = _cache
    except Exception as e:
        # A malformed value (e.g. beam = abc) must not kill the app at import
        # time: log it and keep the code defaults for the rest.
        log.warning(f"Config {CONFIG_FILE} invalid ({e}) — remaining settings keep defaults")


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


# ── Speech segmentation for GigaAM (Silero VAD via onnxruntime) ──
# GigaAM invents words on pure silence (7 s of room noise -> "Спасибо."), so
# silence never reaches the model. The VAD is Silero v6 (MIT, snakers4/silero-vad)
# — the same silero_vad_v6.onnx that ships inside faster-whisper — run directly
# in our existing onnxruntime stack, so segmentation does not depend on
# faster-whisper. Only pauses >= 3 s split: GigaAM keeps a whole thought in
# context and rides out thinking pauses. Ported from yakosh-pro's PR #2 (MIT).

_VAD_SESSION = None


def _vad_model_path():
    """silero_vad_v6.onnx: the onefile bundle (faster_whisper\\assets), the installed
    faster-whisper package, or a vendored assets/ folder."""
    cands = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cands.append(Path(base) / "faster_whisper" / "assets" / "silero_vad_v6.onnx")
        cands.append(Path(base) / "assets" / "silero_vad_v6.onnx")
    try:
        import faster_whisper
        cands.append(Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx")
    except Exception:
        pass
    cands.append(Path(__file__).resolve().parent / "assets" / "silero_vad_v6.onnx")
    for c in cands:
        if c.is_file():
            return c
    return cands[0]


def _vad_session():
    """Lazy onnxruntime session for the 1.2 MB Silero VAD model."""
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


# ── Long-form transcription (F1/F3: files and meetings) ──

def _quiet_cut(audio, start, max_s):
    # Cut point for a speech span longer than max_s: the quietest 50 ms in the
    # last 2 s of the allowed window, so a sentence is not split mid-word.
    end_hi = start + max_s
    win = int(SAMPLE_RATE * 2)
    lo = max(start, end_hi - win)
    seg = audio[lo:end_hi]
    hop = int(SAMPLE_RATE * 0.05)
    best, best_rms = lo, float("inf")
    for i in range(0, max(len(seg) - hop, 1), hop):
        rms = float(np.mean(seg[i:i + hop] ** 2))
        if rms < best_rms:
            best_rms, best = rms, lo + i
    return max(best, start + int(SAMPLE_RATE * 0.5))


def _split_span(audio, s, e, max_s, overlap=0):
    """One VAD span -> pieces of at most max_s samples, cut at the quietest point.
    overlap>0 starts the next piece that many samples earlier (H25: a word on the
    cut is then seen whole by one of the two pieces; _dedupe_overlap drops the
    repeated words when the texts are joined)."""
    out = []
    s, e = int(s), int(e)
    while e - s > max_s:
        cut = _quiet_cut(audio, s, max_s)
        out.append((s, cut))
        nxt = cut - int(overlap)
        s = nxt if nxt > s else cut
    out.append((s, e))
    return out


SPAN_OVERLAP = int(SAMPLE_RATE * 0.3)


def _dedupe_overlap(prev, nxt, max_words=8):
    """Drop words at the start of `nxt` that repeat the tail of `prev`
    (overlapping pieces, H25). Case and punctuation are ignored for the compare."""
    pw, nw = (prev or "").split(), (nxt or "").split()
    if not pw or not nw:
        return nxt

    def _n(w):
        return w.strip(".,;:!?…—-\"'«»()").lower()

    for k in range(min(max_words, len(pw), len(nw)), 0, -1):
        if [_n(w) for w in pw[-k:]] == [_n(w) for w in nw[:k]]:
            return " ".join(nw[k:])
    return nxt


def transcribe_piece(engine, audio):
    """A piece that ALREADY came out of the VAD (H25): engines with
    transcribe_ready() skip their second VAD pass; others fall back to transcribe()."""
    fn = getattr(engine, "transcribe_ready", None)
    if fn is None:
        return engine.transcribe(audio)
    text = fn(audio) or ""
    if getattr(engine, "kind", "") == "gigaam":
        text = apply_term_fixes(text)
    return text


def transcribe_long(audio, sr, engine, progress=None):
    # Long audio -> {"text", "segments"}. VAD spans are hard-split to <= 28 s
    # pieces (300 s in one pass = 14 GB, and RTF gets worse), then joined.
    audio = np.asarray(audio, dtype=np.float32).flatten()
    if sr != SAMPLE_RATE and len(audio):
        audio = resample_to(audio, sr, SAMPLE_RATE)
    spans = speech_spans(audio)
    if not spans:
        return {"text": "", "segments": []}
    max_s = int(SAMPLE_RATE * 28)
    pieces = []
    for s, e in spans:
        pieces.extend(_split_span(audio, s, e, max_s, overlap=SPAN_OVERLAP))
    out_text, segs = [], []
    total = max(1, len(pieces))
    prev = ""
    for i, (s, e) in enumerate(pieces):
        if progress:
            progress(i, total, f"{i + 1}/{total}")
        text = (transcribe_piece(engine, audio[s:e]) or "").strip()
        if text and prev:
            text = _dedupe_overlap(prev, text)
        if text:
            out_text.append(text)
            prev = text
            segs.append({"start": round(s / SAMPLE_RATE, 2),
                         "end": round(e / SAMPLE_RATE, 2), "text": text})
    if progress:
        progress(total, total, "")
    return {"text": _join_utterances(out_text), "segments": segs}


def interleave_tracks(remote_segs, local_segs, label_remote="Они", label_local="Я"):
    """Two per-track segment lists ({start, end, text}, seconds from one shared
    t0) -> one time-ordered dialogue [{'t', 'who', 'text'}]. This is the F2
    substitute for diarization: the remote side is whatever played through the
    speakers (loopback), the local side is the own mic. Empty texts are dropped;
    the sort is stable, so on equal starts the remote side comes first."""
    rows = []
    for segs, who in ((remote_segs, label_remote), (local_segs, label_local)):
        for s in segs or []:
            text = (s.get("text") or "").strip()
            if text:
                rows.append({"t": float(s.get("start") or 0.0), "who": who, "text": text})
    rows.sort(key=lambda r: r["t"])
    return rows


def format_dialogue(rows):
    """[{'t', 'who', 'text'}] -> '[HH:MM:SS] Кто: текст' lines."""
    lines = []
    for r in rows:
        t = int(r["t"])
        lines.append(f"[{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}] {r['who']}: {r['text']}")
    return "\n".join(lines)


def load_audio(path):
    # Any audio file (wav via the built-in reader, mp3/m4a/ogg/... via the PyAV
    # decoder that ships with faster-whisper) -> (float32 mono @ 16 kHz, 16000).
    p = str(path)
    if p.lower().endswith(".wav"):
        return _read_wav16(p), SAMPLE_RATE
    if LITE:
        raise RuntimeError("The Lite build reads .wav files only (no mp3/m4a decoder inside).")
    from faster_whisper.audio import decode_audio
    return decode_audio(p, sampling_rate=SAMPLE_RATE), SAMPLE_RATE


def _free_output_path(path):
    """Never clobber a file the user already has: name.txt -> name (2).txt ..."""
    p = Path(path)
    if not p.exists():
        return p
    for n in range(2, 1000):
        cand = p.with_name(f"{p.stem} ({n}){p.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError(str(p))


def _write_text_atomic(path, text):
    """Sibling .tmp + os.replace: a crash/interrupt never leaves a half-written file."""
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def _open_new_wav(path):
    """wave writer on a file created EXCLUSIVELY ('xb'): two recordings started
    in the same second must not silently overwrite each other. Returns (wf, fh);
    close BOTH — wave does not close a file object it did not open itself."""
    import wave as _wave
    fh = open(path, "xb")
    try:
        w = _wave.open(fh, "wb")
    except Exception:
        fh.close()
        raise
    return w, fh


MEETING_DIR_FALLBACK = None   # set once when Windows refuses writes to MEETING_DIR


def _meeting_dir():
    """A writable meetings folder: MEETING_DIR, or %LOCALAPPDATA%\\VoiceButton\\Meetings
    when Windows (Controlled Folder Access / ransomware protection) refuses writes to
    Documents. Probed with a real write, so a blocked folder is caught before recording."""
    global MEETING_DIR_FALLBACK
    if MEETING_DIR_FALLBACK:
        return MEETING_DIR_FALLBACK
    d = Path(MEETING_DIR)
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".vb-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return str(d)
    except Exception as e:
        fb = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VoiceButton" / "Meetings"
        fb.mkdir(parents=True, exist_ok=True)
        MEETING_DIR_FALLBACK = str(fb)
        log.warning(f"Cannot write to {d} ({e}) — meetings go to {fb}")
        return MEETING_DIR_FALLBACK


def _tk_cleanup(func):
    """Wrap a function that creates its own tk.Tk() window.

    A closed Tk window leaves its Tcl interpreter inside a reference cycle.
    Python's cyclic GC may then free it in ANOTHER thread, and Tcl aborts the
    process: "Tcl_AsyncDelete: async handler deleted by the wrong thread"
    (CPython gh-83274). On Windows that is an Application Error in tcl86t.dll
    (0x80000003 / 0xc000041d) with nothing in voicebutton.log — seen 23.12.26:
    «Записать встречу» → stop (the progress window) and «Распознать файл…».
    So collect right here, in the thread that owned the window: by the time the
    wrapper calls gc.collect() the window function's locals (all the widgets)
    are already gone.
    """
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        finally:
            gc.collect()

    return wrapper


@_tk_cleanup
def _run_with_progress(title, work):
    # Run work(progress_cb) in a worker thread with a small topmost progress
    # window; progress_cb(done, total, msg) feeds the bar. Returns the result.
    import tkinter as tk
    from tkinter import ttk
    result = {"done": False, "value": None, "error": None}
    latest = {}

    def _worker():
        try:
            result["value"] = work(
                lambda done, total, msg="": latest.update(done=done, total=total, msg=msg))
        except Exception as e:
            result["error"] = e
        result["done"] = True

    root = tk.Tk()
    root.title(title)
    root.attributes("-topmost", True)
    bar = ttk.Progressbar(root, maximum=1.0, length=380)
    bar.pack(padx=16, pady=(16, 4))
    lbl = tk.Label(root, text="")
    lbl.pack(padx=16, pady=(0, 14))

    def _hide():
        # Closing the progress window must not abandon the job: hide it and
        # let the worker finish — the result is still saved and returned
        # (before: mainloop ended -> result None -> the caller crashed).
        root.withdraw()
    root.protocol("WM_DELETE_WINDOW", _hide)

    def _poll():
        if latest.get("done") is not None:
            bar["maximum"] = max(latest.get("total", 1), 1)
            bar["value"] = latest["done"]
            lbl["text"] = latest.get("msg", "")
            latest.clear()
        if result["done"]:
            root.destroy()
            return
        root.after(100, _poll)

    threading.Thread(target=_worker, daemon=True).start()
    root.after(100, _poll)
    root.mainloop()
    if result["error"]:
        raise result["error"]
    return result["value"]


def _help_blocks(text):
    """Lightweight markup for the help window -> [(tag, line)].
    '## x' = section header (bold), '• x' = bullet, blank = spacer, else paragraph."""
    out = []
    for line in text.split("\n"):
        if line.startswith("## "):
            out.append(("h", line[3:].strip()))
        elif line.startswith("• "):
            out.append(("b", line[2:].strip()))
        elif not line.strip():
            out.append(("", ""))
        else:
            out.append(("p", line))
    return out


@_tk_cleanup
def show_text_window(title, text, buttons=(), geometry="760x600", auto_close_ms=None):
    """Read-only text window with '## header' / '• bullet' markup, extra action
    buttons on the left and «Закрыть» on the right. Blocking (mainloop) — call
    it from its own thread, like the F1 window. auto_close_ms is for previews."""
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title(title)
    root.geometry(geometry)
    root.attributes("-topmost", True)
    body = tk.Frame(root)
    body.pack(fill="both", expand=True, padx=14, pady=(12, 6))
    sb = ttk.Scrollbar(body, orient="vertical")
    sb.pack(side="right", fill="y")
    txt = tk.Text(body, wrap="word", relief="flat", bg=body.cget("bg"), padx=6, pady=4,
                  yscrollcommand=sb.set)
    txt.pack(fill="both", expand=True)
    sb.config(command=txt.yview)
    txt.tag_configure("h", font=("Segoe UI", 11, "bold"), spacing1=10, spacing3=3)
    txt.tag_configure("b", lmargin1=16, lmargin2=16)
    txt.insert("end", "\n")  # Tk ignores spacing1 on the first line: give the first header its air
    for tag, line in _help_blocks(text):
        if tag == "h":
            txt.insert("end", line + "\n", "h")
        elif tag == "b":
            txt.insert("end", "• " + line + "\n", "b")
        elif tag == "":
            txt.insert("end", "\n")
        else:
            txt.insert("end", line + "\n")
    txt.config(state="disabled")
    bar = tk.Frame(root)
    bar.pack(fill="x", padx=14, pady=(4, 12))
    for label, cmd in buttons:
        ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=(0, 8))
    ttk.Button(bar, text=T("Закрыть"), command=root.destroy).pack(side="right")
    if auto_close_ms:
        root.after(auto_close_ms, root.destroy)
    root.mainloop()


def open_transcribe_window(engine):
    # F1: pick audio files, transcribe them, save the text where the user wants.
    threading.Thread(target=_transcribe_window, args=(engine,), daemon=True).start()


@_tk_cleanup
def _transcribe_window(engine):
    import tkinter as tk
    from tkinter import filedialog, ttk

    root = tk.Tk()
    root.title(T("VoiceButton — Распознать файл"))
    root.geometry("820x620")
    root.attributes("-topmost", True)
    root.after(700, lambda: root.attributes("-topmost", False))
    root.lift()
    root.focus_force()
    tk.Frame(root).pack(fill="x", padx=12, pady=8)
    files = []
    lb = tk.Listbox(root)
    lb.pack(fill="both", expand=True, padx=12, pady=(0, 8))
    bar = ttk.Progressbar(root, maximum=1.0)
    bar.pack(fill="x", padx=12, pady=(0, 4))
    status = tk.Label(root, text="", anchor="w")
    status.pack(fill="x", padx=12, pady=(0, 8))
    text = tk.Text(root, wrap="word", height=14)
    text.pack(fill="both", expand=True, padx=12, pady=(0, 12))
    btns = tk.Frame(root)
    btns.pack(fill="x", padx=12, pady=(0, 12))

    def _add():
        for p in filedialog.askopenfilenames(
                title=T("Выберите аудиозапись"),
                filetypes=[("Audio", "*.wav *.mp3 *.m4a *.ogg *.flac *.aac *.opus *.webm"),
                           (T("Все файлы"), "*.*")]):
            if p and p not in files:
                files.append(p)
                lb.insert("end", p)

    def _clear():
        files.clear()
        lb.delete(0, "end")
        text.delete("1.0", "end")

    def _save_as():
        content = text.get("1.0", "end").strip()
        if not content:
            return
        p = filedialog.asksaveasfilename(defaultextension=".txt",
                                         filetypes=[("Text", "*.txt")])
        if p:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(content)
            status["text"] = T("Сохранено: {p}").format(p=p)

    state = {"running": False, "cancel": False}

    def _run():
        if state["running"] or not files:
            return
        state["running"] = True
        state["cancel"] = False
        text.delete("1.0", "end")
        queue = []

        def _worker():
            for p in list(files):
                if state["cancel"]:
                    queue.append(("status", T("Остановлено пользователем.")))
                    break
                queue.append(("status", T("Распознаю: {p}").format(p=p)))
                def _prog(done, total, msg=""):
                    queue.append(("prog", done, total, msg))
                try:
                    audio, sr = load_audio(p)
                    res = transcribe_long(audio, sr, engine, _prog)
                except Exception as e:
                    queue.append(("err", p, str(e)))
                    continue
                target = Path(p).with_suffix(".txt")
                if target.resolve() == Path(p).resolve():
                    target = target.with_name(target.stem + "-transcript.txt")
                target = _free_output_path(target)
                try:
                    _write_text_atomic(target, res["text"])
                    queue.append(("text", p, res["text"], str(target)))
                except Exception as e:
                    queue.append(("err", p, str(e)))
            queue.append(("done",))

        threading.Thread(target=_worker, daemon=True).start()

        def _poll():
            while queue:
                item = queue.pop(0)
                kind = item[0]
                if kind == "prog":
                    bar["maximum"] = max(item[2], 1)
                    bar["value"] = item[1]
                    status["text"] = item[3]
                elif kind == "status":
                    status["text"] = item[1]
                elif kind == "text":
                    text.insert("end", f"=== {item[1]} ===\n{item[2]}\n\n")
                    status["text"] = T("Текст сохранён рядом: {p}").format(p=item[3])
                elif kind == "err":
                    text.insert("end", f"=== {item[1]} ===\n{T('ОШИБКА: {e}').format(e=item[2])}\n\n")
                elif kind == "done":
                    state["running"] = False
                    status["text"] = T("Готово.")
                    return
            root.after(100, _poll)

        _poll()

    tk.Button(btns, text=T("Выбрать файлы…"), command=_add).pack(side="left", padx=4)
    tk.Button(btns, text=T("Распознать"), command=_run).pack(side="left", padx=4)
    tk.Button(btns, text=T("Пропустить остальные"),
              command=lambda: state.update(cancel=True)).pack(side="left", padx=4)
    tk.Button(btns, text=T("Очистить"), command=_clear).pack(side="left", padx=4)
    tk.Button(btns, text=T("Сохранить как…"), command=_save_as).pack(side="left", padx=4)
    root.mainloop()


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

    def transcribe_ready(self, audio):
        """A piece that already came out of the VAD (H25): vad_filter=False —
        the second VAD pass is skipped (it only cost time and ate boundary speech)."""
        segments, _ = self.model.transcribe(
            audio,
            language=LANGUAGE,
            beam_size=BEAM_SIZE,
            vad_filter=False,
            initial_prompt=build_initial_prompt(),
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

    def transcribe_ready(self, audio):
        """One VAD-prepared speech piece (H25): no second speech_spans pass."""
        return punctuate_pauses(self.model_ts.recognize(audio, sample_rate=SAMPLE_RATE))

    def transcribe(self, audio):
        # Long spans are hard-split at <= 28 s exactly like transcribe_long:
        # a 300 s single pass costs ~14 GB (docs/plans/2026-12-16-plan.md).
        max_s = int(SAMPLE_RATE * 28)
        parts = []
        for s, e in speech_spans(audio):
            for a, b in _split_span(audio, s, e, max_s, overlap=SPAN_OVERLAP):
                p = self.transcribe_ready(audio[a:b])
                if p:
                    if parts:
                        p = _dedupe_overlap(parts[-1], p)
                    if p:
                        parts.append(p)
        return apply_term_fixes(_join_utterances(parts))


def resolve_engine(device):
    """ENGINE 'auto' -> GigaAM on CPU, Whisper on CUDA; explicit value wins."""
    if LITE:
        return "gigaam"     # the Lite bundle carries no faster-whisper at all
    if ENGINE == "auto":
        return "gigaam" if device == "cpu" else "whisper"
    return ENGINE


def warm_engine_with_fallback(kind, device, compute_type, load):
    """Load + warm the engine in one place (H20).

    load(kind, device, compute_type) -> (engine, device_used). A CUDA failure on
    load OR on the first real call (warmup: cuBLAS is initialised lazily) rebuilds
    the engine on CPU int8; a CPU failure is raised for the caller to report."""
    engine, dev_used = load(kind, device, compute_type)
    try:
        engine.warmup()
        return engine, dev_used
    except Exception as e:
        if dev_used != "cuda":
            log.error(f"Engine warmup failed: {e}")
            raise
        log.warning(f"CUDA warmup failed ({e}) — retrying on CPU int8")
    engine, dev_used = load(kind, "cpu", "int8")
    engine.warmup()
    return engine, dev_used


# A build whose default engine is GigaAM is the CPU release: it ships without
# the CUDA runtime, so Whisper there must stay on CPU. Captured BEFORE the ini
# is read (the ini may switch engines without changing the build).
CPU_BUILD = ENGINE == "gigaam"


# ── Clipboard: CF_LOCALE + CF_HTML (paste language for Office) ──────────────
# Office takes the proofing language of pasted text from CF_LOCALE. pyperclip sets
# only CF_UNICODETEXT, so Windows reports no locale and Outlook tags Russian text as
# English — every word gets a red squiggle. CF_LOCALE (0x0419 = ru) makes Outlook
# insert the text as Russian; the optional HTML fragment also pins lang=... and
# letter-spacing 0. Ported from yakosh-pro's PR #2 (MIT).
PASTE_LOCALE = "auto"       # CF_LOCALE of the pasted text: auto = from LANGUAGE | off | ru | en | ...
PASTE_FORMAT = "auto"       # auto = CF_HTML + text | text = plain text only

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
        return LCID_BY_LANG.get((LANGUAGE or "").strip().lower())
    if val.isdigit():
        return int(val)
    return LCID_BY_LANG.get(val)


def _open_clipboard(u32):
    owner = _clipboard_owner_hwnd()
    for _ in range(10):
        if u32.OpenClipboard(owner):
            return True
        time.sleep(0.05)
    return False


_CLIP_OWNER = {"hwnd": None, "proc": None, "wndclass": None}


def _clipboard_owner_hwnd():
    """Hidden window used as the clipboard owner.

    Win32 contract: OpenClipboard(NULL) + EmptyClipboard sets the clipboard
    owner to NULL, and then SetClipboardData fails (MSDN SetClipboardData).
    pyperclip creates an HWND for the same reason. Created once; None if it
    cannot be created (then _open_clipboard falls back to NULL)."""
    hwnd = _CLIP_OWNER.get("hwnd")
    if hwnd:
        return hwnd
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32

        u32.DefWindowProcW.restype = ctypes.c_ssize_t
        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.RegisterClassW.restype = wintypes.ATOM
        u32.RegisterClassW.argtypes = [ctypes.c_void_p]
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                        ctypes.c_void_p, wintypes.HINSTANCE, ctypes.c_void_p]

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)

        def _wndproc(h, msg, wp, lp):
            return u32.DefWindowProcW(h, msg, wp, lp)

        proc = WNDPROC(_wndproc)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT),
                        ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE),
                        ("hIcon", wintypes.HICON),
                        ("hCursor", ctypes.c_void_p),
                        ("hbrBackground", ctypes.c_void_p),
                        ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        cls = f"VoiceButtonClipOwner{os.getpid()}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p)
        wc.hInstance = k32.GetModuleHandleW(None)
        wc.lpszClassName = cls
        u32.RegisterClassW(ctypes.byref(wc))
        h = u32.CreateWindowExW(0, cls, cls, 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
        if not h:
            return None
        _CLIP_OWNER.update(hwnd=h, proc=proc, wndclass=wc)   # keep refs alive
        return h
    except Exception:
        return None


def clipboard_seq():
    """Clipboard sequence number: changes whenever the clipboard content changes."""
    if sys.platform != "win32":
        return 0
    import ctypes
    try:
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


# GDI-handle clipboard formats: GetClipboardData returns an HBITMAP/HMETAFILE..., not
# a global-memory block — they cannot be copied byte-for-byte (skipped, reported).
_CF_HANDLE_FORMATS = {2, 3, 9, 14, 0x0080, 0x0082, 0x0083, 0x008E}


def clipboard_snapshot():
    """Snapshot ALL global-memory clipboard formats (text, CF_HDROP files, DIB,
    HTML …) -> (formats: {cf: bytes}, skipped: [cf]); None when it cannot open.

    A paste must not silently destroy an image/files/Word clipboard: the old
    code saved only text."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalSize.restype = ctypes.c_size_t
    k32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    u32.GetClipboardData.restype = wintypes.HANDLE
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.EnumClipboardFormats.restype = wintypes.UINT
    u32.EnumClipboardFormats.argtypes = [wintypes.UINT]

    if not _open_clipboard(u32):
        return None
    data, skipped = {}, []
    try:
        cf = 0
        while True:
            cf = u32.EnumClipboardFormats(cf)
            if not cf:
                break
            if cf in _CF_HANDLE_FORMATS:
                skipped.append(cf)
                continue
            h = u32.GetClipboardData(cf)
            if not h:
                continue
            size = k32.GlobalSize(wintypes.HGLOBAL(h))
            if not size:
                continue
            ptr = k32.GlobalLock(wintypes.HGLOBAL(h))
            if not ptr:
                continue
            try:
                data[cf] = ctypes.string_at(ptr, size)
            finally:
                k32.GlobalUnlock(wintypes.HGLOBAL(h))
    except Exception:
        pass
    finally:
        u32.CloseClipboard()
    if skipped:
        log.info(f"Clipboard holds GDI-handle formats {skipped}: they cannot be snapshotted")
    return data, skipped


def clipboard_restore_snapshot(snap):
    """Put a clipboard_snapshot() back (EmptyClipboard + SetClipboardData per
    format). True = everything restored, False = some format failed."""
    if sys.platform != "win32" or not snap:
        return False
    data = snap[0] if isinstance(snap, tuple) else snap
    if not data:
        return False
    import ctypes
    from ctypes import wintypes

    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.restype = wintypes.HGLOBAL
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    if not _open_clipboard(u32):
        return False
    try:
        u32.EmptyClipboard()
        all_ok = True
        for cf, payload in data.items():
            h = k32.GlobalAlloc(0x0002, len(payload))          # GMEM_MOVEABLE
            if not h:
                all_ok = False
                continue
            p = k32.GlobalLock(h)
            if not p:
                k32.GlobalFree(h)
                all_ok = False
                continue
            ctypes.memmove(p, payload, len(payload))
            k32.GlobalUnlock(h)
            if not u32.SetClipboardData(cf, h):
                k32.GlobalFree(h)      # ownership was not transferred
                all_ok = False
        return all_ok
    finally:
        u32.CloseClipboard()


def clipboard_set_text(text, lcid=None):
    """Put text on the clipboard together with CF_LOCALE. False = failed."""
    if sys.platform != "win32" or not text:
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
    k32.GlobalFree.restype = wintypes.HGLOBAL
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    payload = (text + "\x00").encode("utf-16-le")
    h_text = k32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not h_text:
        return False
    dst = k32.GlobalLock(h_text)
    if not dst:            # GlobalLock can return NULL (out of memory)
        k32.GlobalFree(h_text)
        return False
    ctypes.memmove(dst, payload, len(payload))
    k32.GlobalUnlock(h_text)

    h_loc = None
    if lcid:
        h_loc = k32.GlobalAlloc(GMEM_MOVEABLE, ctypes.sizeof(wintypes.DWORD))
        if h_loc:
            dst = k32.GlobalLock(h_loc)
            if dst:
                ctypes.cast(dst, ctypes.POINTER(wintypes.DWORD))[0] = lcid
                k32.GlobalUnlock(h_loc)
            else:
                k32.GlobalFree(h_loc)
                h_loc = None

    if not _open_clipboard(u32):
        k32.GlobalFree(h_text)        # ownership never passed to Windows
        if h_loc:
            k32.GlobalFree(h_loc)
        return False
    try:
        u32.EmptyClipboard()
        ok = bool(u32.SetClipboardData(CF_UNICODETEXT, h_text))
        if not ok:
            k32.GlobalFree(h_text)    # ownership was NOT transferred -> free it
        if h_loc and not u32.SetClipboardData(CF_LOCALE, h_loc):
            k32.GlobalFree(h_loc)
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
    """CF_HTML document that carries ONLY the language and zero letter-spacing."""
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
    k32.GlobalFree.restype = wintypes.HGLOBAL
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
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
        if not dst:
            k32.GlobalFree(h)
            return None
        ctypes.memmove(dst, payload, len(payload))
        k32.GlobalUnlock(h)
        return h

    lang = (LANGUAGE or "ru").strip().lower()
    h_text = _alloc((text + "\x00").encode("utf-16-le"))
    h_html = _alloc(_html_payload(text, LANG_TAG.get(lang, "ru-RU")))
    h_loc = _alloc(lcid.to_bytes(4, "little")) if lcid else None

    if not _open_clipboard(u32):
        for _h in (h_text, h_html, h_loc):        # not handed to Windows -> free
            if _h:
                k32.GlobalFree(_h)
        return False
    try:
        u32.EmptyClipboard()
        ok = bool(h_text) and bool(u32.SetClipboardData(CF_UNICODETEXT, h_text))
        if not ok and h_text:
            k32.GlobalFree(h_text)
        if h_html:
            cf_html = u32.RegisterClipboardFormatW("HTML Format")
            if not u32.SetClipboardData(cf_html, h_html):
                k32.GlobalFree(h_html)
        if h_loc and not u32.SetClipboardData(CF_LOCALE, h_loc):
            k32.GlobalFree(h_loc)
        return ok
    finally:
        u32.CloseClipboard()


# ── Microphone names ─────────────────────────────────────
def _pretty_mic_name(name):
    """Single-line, human-readable name for the tray menu."""
    clean = " ".join((name or "").split())        # WDM-KS BT names contain CR/LF
    if "bthhfenum" in clean.lower():
        tail = clean.rsplit(";", 1)[-1].strip().strip("()").strip()
        if tail:
            return f"Hands-Free ({tail})"
    return clean


def _mic_model(name):
    """Vendor/model string inside the last (...) of a device name.

    MME truncates names to 31 chars (no closing paren), WDM-KS hands-free
    endpoints carry a driver path and CRLF inside the parens — both still map
    to the same model string: "baseus bowie h1s". Used to match a saved ini
    name (which may be the pretty "Hands-Free (...)") back to the raw endpoint.
    """
    ln = (name or "").lower()
    p = ln.rfind("(")
    return (ln[p + 1:].rstrip(")").strip()) if p >= 0 else ln.strip()


# ── Hotkey remapping (tray → Горячие клавиши…) ───────────
# A hotkey is a single key ("f9") or a combo ("ctrl+shift+f9"). The picker
# dialog lets the user click a field and press the new key; the choice is saved
# to [hotkeys] of voicebutton.ini and the hooks are rebound live.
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

    def _norm_mod(n):
        # Windows sends "left ctrl" / "right shift" / "alt gr" for modifier events;
        # a combo is written "ctrl"/"shift"/"alt" — compare the base name.
        n = (n or "").lower()
        for _p in ("left ", "right "):
            if n.startswith(_p):
                n = n[len(_p):]
        return "alt" if n == "alt gr" else n

    def _release(e):
        ev = _norm(getattr(e, "name", None))
        if st["down"] and (ev == key or ev in mods):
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


@_tk_cleanup
def show_hotkey_dialog(current):
    """Pick the hotkeys: click a field, then press a key (Ctrl/Shift/Alt allowed).

    Returns {'ptt','continuous','history','meeting','online','help'} or None.
    An optional key is cleared with its ✕ button (empty = tray only).
    """
    import tkinter as tk
    from tkinter import ttk

    rows = [("ptt", T("Удерживать: диктовка"), False),
            ("continuous", T("Непрерывный режим"), False),
            ("history", T("Вставить из истории"), False),
            ("meeting", T("Запись встречи"), True),
            ("online", T("Запись онлайн-встречи"), True),
            ("help", T("Справка"), True)]
    picked = dict(current)
    waiting = {"slot": None}
    held = set()
    result = {"value": None}

    root = tk.Tk()
    root.title(T("VoiceButton — горячие клавиши"))
    root.resizable(False, False)
    root.attributes("-topmost", True)

    tk.Label(root, text=T("Горячие клавиши"), font=("Segoe UI", 12, "bold")).pack(pady=(14, 2))
    tk.Label(root, text=T("Щёлкните по полю и нажмите клавишу — Ctrl, Shift или Alt можно "
                          "удерживать (Ctrl+Shift+F9)."),
             font=("Segoe UI", 9), fg="gray").pack(pady=(0, 8))

    frame = tk.Frame(root)
    frame.pack(fill="x", padx=16)
    buttons = {}

    def refresh():
        for slot, _title, _opt in rows:
            if waiting["slot"] == slot:
                mods = [m for m in MOD_ORDER if m in held]
                txt = ("+".join(mods + ["..."]) if mods else T("нажмите клавишу...")).upper()
            else:
                txt = picked[slot].upper() if picked[slot] else "—"
            buttons[slot].config(text=txt)

    def start_capture(slot):
        waiting["slot"] = slot
        held.clear()
        refresh()
        root.focus_force()

    for slot, title, optional in rows:
        row = tk.Frame(frame)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=title, width=28, anchor="w").pack(side="left")
        b = tk.Button(row, width=22, text=(picked[slot].upper() if picked[slot] else "—"),
                      command=lambda s=slot: start_capture(s))
        b.pack(side="left")
        buttons[slot] = b
        if optional:
            tk.Button(row, text="✕", width=2,
                      command=lambda s=slot: (picked.__setitem__(s, ""), refresh())
                      ).pack(side="left", padx=(4, 0))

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
            err.config(text=T("Эта клавиша не поддерживается — F1–F12, Pause, Insert, буква..."))
            return "break"
        combo = _combo_str(held, name)
        slot = waiting["slot"]
        if combo in {v for k, v in picked.items() if k != slot}:
            err.config(text=T("{k} уже занято другой командой").format(k=combo.upper()))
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
        used = [v for v in picked.values() if v]
        if len(set(used)) != len(used):
            err.config(text=T("Клавиши должны быть разными"))
            return
        if not picked["ptt"]:
            err.config(text=T("Клавиша диктовки не может быть пустой"))
            return
        result["value"] = dict(picked)
        root.destroy()

    btns = tk.Frame(root)
    btns.pack(pady=12)
    ttk.Button(btns, text=T("Сохранить"), command=ok).pack(side="left", padx=4)
    ttk.Button(btns, text=T("Отмена"), command=lambda: root.destroy()).pack(side="left", padx=4)

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")

    root.mainloop()
    return result["value"]


_load_config_file()
_UI = resolve_ui_language()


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
    if CPU_BUILD:
        log.info(f"CPU build — device forced to cpu (config: {DEVICE})")
        return "cpu"
    if DEVICE != "auto":
        log.info(f"Device from config: {DEVICE}")
        return DEVICE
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
        s = None
        try:
            s = sd.InputStream(blocksize=int(a["samplerate"] * 0.1), device=dev,
                               callback=callback, **a)
            s.start()
            return s, int(s.samplerate)
        except Exception as e:
            last_err = e
            if s is not None:   # created but never started — do not leak the native stream
                try:
                    s.close()
                except Exception:
                    pass
    raise last_err or RuntimeError("no usable input format")


_VRAM_CACHE = {"at": 0.0, "mb": None}


def get_vram_mb(force=False):
    """Get GPU VRAM in MB via nvidia-smi. Returns None if unavailable.

    Cached for 10 min: the tray menu is rebuilt after every dictation, and
    two nvidia-smi runs (5 s timeout each) on the paste path cost up to 10 s."""
    now = time.time()
    if not force and _VRAM_CACHE["at"] and now - _VRAM_CACHE["at"] < 600:
        return _VRAM_CACHE["mb"]
    vram = None
    try:
        kwargs = {"capture_output": True, "text": True, "timeout": 5}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            **kwargs,
        )
        if result.returncode == 0 and result.stdout.strip():
            vram = int(result.stdout.strip().split("\n")[0])
    except Exception:
        pass
    _VRAM_CACHE["at"] = now
    _VRAM_CACHE["mb"] = vram
    return vram


def recommend_model(vram=None):
    """Pick a Whisper size that fits the local hardware. Returns (size, reason)."""
    if vram is None:
        vram = get_vram_mb()
    if vram is None:
        return ("small", T("нет NVIDIA GPU — small на CPU (int8)"))
    gb = vram / 1024
    if gb >= 10:
        return ("large-v3", T("{gb:.0f} GB VRAM — large-v3 поместится").format(gb=gb))
    if gb >= 5:
        return ("medium", T("{gb:.0f} GB VRAM — medium поместится").format(gb=gb))
    if gb >= 2.5:
        return ("small", T("{gb:.0f} GB VRAM — small поместится").format(gb=gb))
    return ("base", T("{gb:.0f} GB VRAM — base поместится").format(gb=gb))


def _save_ini_setting(section, key, value):
    """Insert or replace a key in voicebutton.ini, preserving comments/format."""
    try:
        lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines() if CONFIG_FILE.exists() else []
    except Exception as e:
        # Never rebuild the file from an unreadable one: that would wipe the config
        log.warning(f"Cannot read {CONFIG_FILE} ({e}) — settings not changed")
        return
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
    _tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    _tmp.write_text("\n".join(out).lstrip() + "\n", encoding="utf-8")
    os.replace(_tmp, CONFIG_FILE)
    log.info(f"Config saved: [{section}] {key} = {value} -> {CONFIG_FILE}")


def launch_command():
    """Command line that starts THIS app the way it runs now (for autostart).
    Frozen: the exe itself. Script: pythonw.exe (no console) + this file."""
    exe = sys.executable
    if not getattr(sys, "frozen", False):
        cand = Path(exe).with_name("pythonw.exe")
        if cand.exists():
            exe = str(cand)
        return subprocess.list2cmdline([exe, os.path.abspath(__file__)])
    return subprocess.list2cmdline([exe])


def autostart_enabled():
    """True if the Run entry exists and starts THIS app (a moved exe counts as off)."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, AUTOSTART_NAME)
        return val == launch_command()
    except OSError:
        return False


def set_autostart(enabled):
    """Create / remove the per-user Run entry. True = done, False = registry refused."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_RUN_KEY) as k:
            if enabled:
                winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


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
        parser = configparser.ConfigParser(interpolation=None)
        if not CONFIG_FILE.exists() or not parser.read(CONFIG_FILE, encoding="utf-8"):
            return False
        return parser.has_option("model", "size")
    except Exception:
        return False


@_tk_cleanup
def show_model_chooser():
    """First-run model picker with GPU advice. Returns chosen size or None (keep default).

    Shown BEFORE the default model downloads, so a fresh machine with a weak GPU
    doesn't pull 1.5 GB of medium first.
    """
    import tkinter as tk
    from tkinter import ttk

    vram = get_vram_mb()
    rec, reason = recommend_model(vram)
    sizes = ("tiny", "base", "small", "medium", "large-v2", "large-v3")

    root = tk.Tk()
    root.title(T("VoiceButton — выберите модель"))
    W, H = 480, 330
    root.resizable(False, False)
    root.update_idletasks()
    x = (root.winfo_screenwidth() - W) // 2
    y = (root.winfo_screenheight() - H) // 2
    root.geometry(f"{W}x{H}+{x}+{y}")

    tk.Label(root, text=T("Выберите модель Whisper"), font=("Segoe UI", 12, "bold")).pack(pady=(14, 4))
    tk.Label(root, text=T("Ваше оборудование: {reason}").format(reason=reason), font=("Segoe UI", 10), fg="gray").pack()

    choice = {"size": None}
    var = tk.StringVar(value=rec)

    frame = tk.Frame(root)
    frame.pack(pady=8, fill="x")
    for s in sizes:
        need = VRAM_MIN_GB.get(s, 0)
        ok = vram is None or vram >= need * 1024
        mark = "  " + T("★ рекомендуется") if s == rec else ""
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
    ttk.Button(btns, text=T("По умолчанию"), command=_default).pack(side="left", padx=6)

    root.protocol("WM_DELETE_WINDOW", _default)
    root.mainloop()
    return choice["size"]


def is_model_cached(model_size):
    """Check if the Whisper model is already downloaded (H27: honours MODEL_CACHE_DIR)."""
    roots = [Path.home() / ".cache" / "huggingface" / "hub"]
    if MODEL_CACHE_DIR:
        roots.insert(0, Path(MODEL_CACHE_DIR))
    pattern = f"faster-whisper-{model_size}"
    for cache_dir in roots:
        if not cache_dir.exists():
            continue
        for d in cache_dir.iterdir():
            if pattern in d.name.lower():
                # Verify actual model files exist (not just a partial download)
                if list(d.rglob("model.bin")) or list(d.rglob("*.safetensors")):
                    return True
    return False


@_tk_cleanup
def show_error_dialog(title, message):
    """Show a tkinter error dialog."""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(title, message)
    root.destroy()


@_tk_cleanup
def show_info_dialog(title, message):
    """Non-fatal notice (e.g. the CPU fallback) — information icon, not an error."""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showinfo(title, message)
    root.destroy()


@_tk_cleanup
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
        line1 = T("Загрузка модели {shown} ({size})").format(shown=shown, size=dl_txt)
        line2 = T("Первый запуск — подождите.")
    else:
        line1 = T("Загрузка модели {shown}…").format(shown=shown)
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
    """Load Whisper model with VRAM check + loading window. Returns (model, device_used).

    A GPU that cannot run the model (too little VRAM, an old NVIDIA driver, a CUDA
    failure) falls back to CPU int8 with a clear notice instead of dying (R4, 22.12).
    Only a failure on CPU itself shows an error dialog and exits.
    """
    # ── Step 1: VRAM check — too little VRAM is a CPU fallback, not a crash ──
    if device == "cuda":
        vram = get_vram_mb()
        required_gb = VRAM_MIN_GB.get(model_size, 0)
        if vram is not None and vram < required_gb * 1024:
            vram_gb = vram / 1024
            log.warning(f"VRAM check failed: {vram_gb:.1f} GB < {required_gb} GB — falling back to CPU")
            show_info_dialog(
                T("VoiceButton — работаю на процессоре"),
                T("Whisper {size} требует ~{gb} ГБ видеопамяти, у видеокарты {have:.0f} ГБ.\n"
                  "Распознавание будет идти на процессоре — медленнее.\n\n"
                  "Совет: трей → Модель → модель поменьше (отмечена ★).").format(
                    size=model_size, gb=required_gb, have=vram_gb),
            )
            device, compute_type = "cpu", "int8"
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
    result = {"model": None, "error": None, "device": device, "cuda_error": None}

    def _load():
        try:
            kwargs = dict(device=device, compute_type=compute_type)
            if download_root:
                kwargs["download_root"] = download_root
            result["model"] = __import__("faster_whisper").WhisperModel(model_size, **kwargs)
        except Exception as e:
            if device == "cuda":
                # old driver / CUDA init failure: one retry on CPU, not a dead app (R4)
                log.warning(f"CUDA load failed ({e}) — retrying on CPU int8")
                result["cuda_error"] = str(e)
                try:
                    kwargs = dict(device="cpu", compute_type="int8")
                    if download_root:
                        kwargs["download_root"] = download_root
                    result["model"] = __import__("faster_whisper").WhisperModel(model_size, **kwargs)
                    result["device"] = "cpu"
                except Exception as e2:
                    result["error"] = e2
                    log.error(f"Model load error (CPU retry): {e2}")
            else:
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
            T("VoiceButton — ошибка"),
            T("Не удалось загрузить Whisper {size}:\n{err}").format(size=model_size, err=err_str),
        )
        sys.exit(1)
    if result["cuda_error"]:
        show_info_dialog(
            T("VoiceButton — работаю на процессоре"),
            T("Whisper не запустился на видеокарте:\n{err}\n\n"
              "Работаю на процессоре — медленнее. Обновите драйвер NVIDIA.").format(err=result["cuda_error"]),
        )

    log.info("Model loaded.")
    return result["model"], result["device"]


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
    """All model files present, non-empty; if our manifest is there, every listed
    file must match its recorded size (H27: a truncated file with the right name
    used to count as a ready cache)."""
    try:
        names = os.listdir(path)
    except Exception:
        return False
    if "config.json" not in names:
        return False
    import fnmatch
    if not all(any(fnmatch.fnmatch(n, pat) for n in names) for pat in patterns):
        return False
    matched = [n for n in names if any(fnmatch.fnmatch(n, pat) for pat in patterns)] + ["config.json"]
    try:
        if any(os.path.getsize(os.path.join(path, n)) <= 0 for n in matched):
            return False
    except OSError:
        return False
    mf = os.path.join(path, "voicebutton-manifest.json")
    if os.path.isfile(mf):
        try:
            with open(mf, encoding="utf-8") as f:
                man = json.load(f)
            for fname, size in man.get("files", {}).items():
                if os.path.getsize(os.path.join(path, fname)) != int(size):
                    return False
        except Exception:
            return False
    return True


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
    # H27: pin the revision — the file tree and the files themselves must come
    # from ONE commit; `main` can move between the two requests.
    rev = "main"
    try:
        with _urlopen(urllib.request.Request(f"https://huggingface.co/api/models/{repo_id}",
                                             headers={"User-Agent": "VoiceButton/1.0"}),
                      timeout=20) as r:
            rev = json.loads(r.read().decode("utf-8")).get("sha") or "main"
    except Exception as e:
        log.warning(f"Could not read the {repo_id} revision, using main: {e}")
    tree_url = f"https://huggingface.co/api/models/{repo_id}/tree/{rev}?recursive=true"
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
        url = f"https://huggingface.co/{repo_id}/resolve/{rev}/{urllib.parse.quote(path)}"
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
    # H27: a manifest with the pinned revision and every file size — the next
    # start verifies the cache against it instead of trusting file names.
    try:
        man = {"repo": repo_id, "revision": rev,
               "files": {p: int(sz) for p, sz in wanted}}
        mf = os.path.join(target_dir, "voicebutton-manifest.json")
        with open(mf + ".tmp", "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False)
        os.replace(mf + ".tmp", mf)
    except Exception as e:
        log.warning(f"Could not write the model manifest: {e}")


@_tk_cleanup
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

    tk.Label(root, text=T("Загрузка модели {label}").format(label=label),
             font=("Segoe UI", 12, "bold")).pack(pady=(18, 4))
    lbl_main = tk.Label(root, text=T("Подключение к huggingface.co…"), font=("Segoe UI", 10))
    lbl_main.pack(pady=(0, 10))
    bar = ttk.Progressbar(root, orient="horizontal", length=400,
                          mode="determinate", maximum=100.0)
    bar.pack(pady=(0, 8))
    lbl_detail = tk.Label(root, text="", font=("Segoe UI", 9), fg="gray")
    lbl_detail.pack(pady=(0, 2))
    tk.Label(root, text=T("Только первый запуск — модель ~0.25 ГБ, сохраняется для будущих запусков."),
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
                            text=T("Файл {i}/{n}: {name} · прошло {t} с").format(
                                i=st.get("file_i", 0), n=st.get("files_n", 0),
                                name=os.path.basename(st.get("file", "")),
                                t=int(now - ui["start"])))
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
            lbl_main.config(text=T("Нет данных {n} с — проверьте сеть/прокси").format(n=int(idle)))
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
            show_error_dialog(T("VoiceButton — ошибка загрузки"),
                              T("Не удалось скачать {label}:\n{err}\n\n"
                                "Проверьте доступ к huggingface.co (сеть/прокси).\nЖурнал: {log}").format(
                                    label=label, err=err, log=LOG_FILE))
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
        show_error_dialog(T("VoiceButton — ошибка"),
                          T("Не удалось загрузить {model}:\n{err}").format(model=model_name, err=result["error"]))
        sys.exit(1)
    log.info("Model loaded.")
    return result["model"]


# ── Headless selftest (frozen build check) ───────────────

def _build_engine(engine_override=None, device_override=None):
    # Load the recognition engine like startup (for --transcribe and heads).
    global ENGINE, DEVICE
    if engine_override:
        ENGINE = engine_override
    if device_override:
        DEVICE = device_override
    device = resolve_device()
    kind = resolve_engine(device)
    if kind == "whisper":
        from faster_whisper import WhisperModel
        kwargs = dict(device=device,
                      compute_type="int8_float16" if device == "cuda" else "int8")
        if MODEL_CACHE_DIR:
            kwargs["download_root"] = MODEL_CACHE_DIR
        try:
            model = WhisperModel(MODEL_SIZE, **kwargs)
        except Exception as e:
            if device != "cuda":
                raise
            log.warning(f"CUDA load failed ({e}) — retrying on CPU int8")
            kwargs = dict(device="cpu", compute_type="int8")
            if MODEL_CACHE_DIR:
                kwargs["download_root"] = MODEL_CACHE_DIR
            model = WhisperModel(MODEL_SIZE, **kwargs)
            device = "cpu"
        eng = WhisperEngine(model)
    else:
        eng = GigaAMEngine(_load_gigaam(GIGAAM_MODEL))
    return eng, device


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


def _loopback_selfcheck(seconds=1.2):
    """`--selftest --loopback`: open the F2 pair (WASAPI loopback of the default
    output + default mic in shared mode) for a moment while a soft 440 Hz tone
    plays, and report the frames each delivered. Proves PyAudioWPatch's .pyd
    works INSIDE the frozen bundle — the import and both streams are exactly
    what start_online() does first."""
    out = {"ok": False}
    try:
        import threading
        import winsound
        import pyaudiowpatch as pyaudio
        pa = pyaudio.PyAudio()
        try:
            wasapi = next(pa.get_host_api_info_by_index(i) for i in range(pa.get_host_api_count())
                          if pa.get_host_api_info_by_index(i).get("type") == pyaudio.paWASAPI)
            out_name = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])["name"]
            lb = next(d for d in pa.get_loopback_device_info_generator() if out_name in d["name"])
            mic = pa.get_device_info_by_index(wasapi["defaultInputDevice"])
            got = {"system": 0, "mic": 0}

            def _cb(key):
                def cb(data, frames, t, s):
                    got[key] += frames
                    return (None, pyaudio.paContinue)
                return cb
            threading.Thread(target=lambda: winsound.Beep(440, int(seconds * 1000)), daemon=True).start()
            s1 = pa.open(format=pyaudio.paInt16, channels=int(lb["maxInputChannels"]),
                         rate=int(lb["defaultSampleRate"]), input=True,
                         input_device_index=lb["index"], frames_per_buffer=4800,
                         stream_callback=_cb("system"))
            s2 = pa.open(format=pyaudio.paInt16, channels=int(mic["maxInputChannels"]),
                         rate=int(mic["defaultSampleRate"]), input=True,
                         input_device_index=mic["index"], frames_per_buffer=4800,
                         stream_callback=_cb("mic"))
            s1.start_stream()
            s2.start_stream()
            time.sleep(seconds + 0.3)
            s1.stop_stream(); s1.close()
            s2.stop_stream(); s2.close()
            out.update(ok=got["system"] > 0 and got["mic"] > 0, system_frames=got["system"],
                       mic_frames=got["mic"], loopback_device=lb["name"], mic_device=mic["name"])
        finally:
            pa.terminate()
    except Exception as e:
        out["error"] = repr(e)
    return out


def run_selftest(wav_paths, engine_override=None, device_override=None, loopback=False):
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

        def _load(kind_, dev_, ct_):
            if kind_ == "whisper":
                from faster_whisper import WhisperModel
                kwargs = dict(device=dev_,
                              compute_type="int8_float16" if dev_ == "cuda" else "int8")
                if MODEL_CACHE_DIR:
                    kwargs["download_root"] = MODEL_CACHE_DIR
                return WhisperEngine(WhisperModel(MODEL_SIZE, **kwargs)), dev_
            return GigaAMEngine(_load_gigaam(GIGAAM_MODEL)), dev_

        eng, device = warm_engine_with_fallback(kind, device, None, _load)
        report.update(engine=eng.describe(), device=device)
        clips = [(Path(p).name, _read_wav16(p)) for p in wav_paths]
        if not clips:
            clips = [("silence-1s", np.zeros(SAMPLE_RATE, dtype=np.float32))]
        for name, audio in clips:
            t0 = time.time()
            text = eng.transcribe(audio)
            report["results"].append({"file": name, "dur_s": round(len(audio) / SAMPLE_RATE, 2),
                                      "time_s": round(time.time() - t0, 3), "text": text})
        report["ok"] = True
        if loopback:
            report["loopback"] = _loopback_selfcheck()
            report["ok"] = report["ok"] and bool(report["loopback"].get("ok"))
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


def _menu_tree(menu):
    """pystray Menu -> JSON-able list of {text, enabled, checked[, items]} (separators skipped)."""
    import pystray
    out = []
    for item in menu:
        if item is pystray.Menu.SEPARATOR:
            continue
        node = {"text": item.text, "enabled": bool(item.enabled), "checked": bool(item.checked)}
        sub = getattr(item, "_action", None)        # a submenu is the item's action in pystray
        if isinstance(sub, pystray.Menu):
            node["items"] = _menu_tree(sub)
        out.append(node)
    return out


def _write_menu_dump(menu, path=None):
    """`--menu-dump`: the exact tray tree of THIS build — what is in the tray and what is
    not. The release gate compares it with the contract for the Lite and the full build."""
    import json
    path = path or os.path.join(tempfile.gettempdir(), "voicebutton-menu.json")
    tree = _menu_tree(menu)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": APP_VERSION, "lite": LITE, "ui": _UI, "items": tree}, f,
                  ensure_ascii=False, indent=1)
    print(f"Menu dump: {path}")
    return tree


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


def _wait_for_parent_exit(timeout_s=10.0):
    """H22: a restarted instance must not test the single-instance mutex before
    the old process (its parent) is really gone. _restart_app passes its pid in
    VOICEBUTTON_PARENT_PID; wait for it to exit, then the mutex is free."""
    pid = os.environ.get("VOICEBUTTON_PARENT_PID", "").strip()
    if not pid.isdigit() or sys.platform != "win32":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        SYNCHRONIZE = 0x00100000
        h = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if h:
            try:
                k32.WaitForSingleObject(h, int(timeout_s * 1000))
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass


def main():
    global MODEL_SIZE
    import ctypes
    import keyboard
    import sounddevice as sd

    # Diagnostic run for the release gate: write the tray tree, no tray, no hooks,
    # no single-instance lock (the real app may be running)
    dump_menu = "--menu-dump" in sys.argv

    # One instance only: second launch notifies and exits (mutex lives for
    # the process lifetime, no cleanup needed)
    if not dump_menu:
        _wait_for_parent_exit()          # a restarted copy waits for its parent (H22)
    if not dump_menu and not acquire_single_instance_lock():
        import logging
        logging.basicConfig(level=logging.INFO)
        print("VoiceButton is already running (check the tray). Exiting.")
        ctypes.windll.user32.MessageBoxW(
            0,
            T("VoiceButton уже запущен — ищите зелёный значок микрофона в трее.\n"
              "Это окно сейчас закроется, второй экземпляр запущен не будет "
              "(иначе каждая диктовка вставлялась бы дважды)."),
            "VoiceButton",
            0x40,
        )
        sys.exit(0)
    import pystray
    from PIL import Image, ImageDraw

    # Everyday use needs no administrator rights (owner's decision 16.12.2026);
    # Windows only blocks a plain program from elevated target windows.
    import platform as _platform
    log.info(f"VoiceButton {APP_VERSION} on {_platform.platform()} / {_platform.processor()}")
    log.info(f"UI language: {_UI} (config: {UI_LANGUAGE})")
    if sys.platform == "win32":
        is_admin = ctypes.windll.shell32.IsUserAnAdmin() != 0
        if not is_admin:
            log.info("Running as a standard user — OK (no administrator rights needed)")
        else:
            log.info("Running as Administrator — OK")

    # List audio devices (guarded: a broken audio stack must not kill the app)
    try:
        log.info("Audio devices:")
        devices = sd.query_devices()
        default_in = sd.default.device[0]
        log.info(f"  Default input: device #{default_in}")
        for i, d in enumerate(devices):
            if d["max_input_channels"] > 0:
                log.info(f"  #{i}: {d['name']} (in:{d['max_input_channels']})")
    except Exception as e:
        devices = []
        log.warning(f"Could not list audio devices (audio stack may be broken): {e}")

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
    if engine_kind == "whisper" and not is_model_cached(MODEL_SIZE) and not _ini_has_model_size():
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

    def _load_engine(kind_, device_, compute_type_):
        if kind_ == "whisper":
            m, dev_used = load_model_with_ui(MODEL_SIZE, device_, compute_type_, MODEL_CACHE_DIR)
            return WhisperEngine(m), dev_used
        return GigaAMEngine(load_gigaam_with_ui(GIGAAM_MODEL)), device_

    # Load + warm up through ONE factory (H20): a CUDA failure at load OR at the
    # first real call (lazy cuBLAS init) falls back to CPU instead of leaving a
    # green tray with a dead engine.
    t0 = time.time()
    try:
        engine, device = warm_engine_with_fallback(engine_kind, device, compute_type, _load_engine)
        log.info(f"Engine {engine.describe()} ready, warmed up in {time.time() - t0:.1f}s")
    except Exception as e:
        log.error(f"Engine failed to start: {e}")
        show_error_dialog(T("VoiceButton — ошибка"),
                          T("Движок не запустился:\n{err}").format(err=e))
        sys.exit(1)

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
                 "from_pref": False, "rate": SAMPLE_RATE, "shown_name": None}
    stream_ref = {"stream": None}
    # Meeting recording (F3): long capture to a WAV file, transcribed on stop.
    meeting = {"active": False, "wav": None, "path": None, "started": 0.0,
               "q": None, "q_lock": threading.Lock(), "writer": None, "error": None}
    # Online meeting (F2): system sound (WASAPI loopback) + own mic (WASAPI
    # shared, so the meeting app keeps its microphone) as two tracks, each
    # written to its own WAV, transcribed and interleaved on stop.
    online = {"active": False, "pa": None, "lb": None, "mic": None,
              "lb_wav": None, "mic_wav": None, "base": None, "started": 0.0,
              "lb_q": None, "mic_q": None, "lb_t": None, "mic_t": None, "error": None}
    silent_hint = {"at": 0.0}
    status_warned = {"at": 0.0}

    # ── State ───────────────────────────────────────────────
    recording = {"active": False, "frames": [], "lock": threading.Lock()}
    # ── Capture controller (H5): ONE owner of the capture transitions ──────
    # States: IDLE, OPENING, PTT, CONTINUOUS, MEETING, ONLINE, STOPPING.
    # Hotkey / tray handlers only enqueue a command; _ctl_worker applies them
    # one by one, so two "is it idle?" checks can never both pass, a dictation
    # cannot start inside a meeting, and the keyboard hook thread never waits
    # for the microphone (H11).
    ctl = {"state": "IDLE", "shutting": False}
    ctl_q = queue.Queue()
    paste_target = {"hwnd": 0}   # H15: window focused at release; paste checks it is still the same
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
            icon_ref["icon"].title = f"VoiceButton — {T(text)}"

    # ── Audio ───────────────────────────────────────────────
    def audio_callback(indata, frames, time_info, status):
        # feed the level bar (portaudio thread: only cheap math here)
        if status:
            _now = time.monotonic()
            if _now - status_warned["at"] > 30:
                status_warned["at"] = _now
                log.warning(f"Audio callback status: {status}")
        block = indata[:, 0]
        overlay["level"] = float(np.sqrt(np.mean(block ** 2)))
        if recording["active"]:
            with recording["lock"]:
                if recording["active"]:
                    recording["frames"].append(indata.copy())
        if meeting["active"]:
            with meeting["q_lock"]:
                if meeting["active"] and meeting["q"] is not None:
                    try:
                        meeting["q"].put_nowait((block * 32767.0).astype(np.int16).tobytes())
                    except Exception:
                        pass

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

    def close_stream():
        """Release the mic between recordings. WDM-KS capture on this laptop is
        exclusive: holding the stream while idle blocked Bitrix/other apps from
        the headset. Opening on press and closing after stop keeps us good
        neighbours; WDM-KS reopen after a clean close works (tested cycles)."""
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
        def _api_prio(idx):
            try:
                name = sd.query_hostapis(sd.query_devices(idx)["hostapi"])["name"]
            except Exception:
                return 99
            # R8 (22.12, owner): WASAPI SHARED first — an exclusive WDM-KS capture
            # blocks Zoom/Teams from the mic while F9 is held. WDM-KS remains the
            # fallback for machines where only it opens (one extra failed attempt).
            return {"Windows WASAPI": 0, "Windows WDM-KS": 1,
                    "Windows DirectSound": 2, "MME": 3}.get(name, 99)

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
            pmodel = _mic_model(MIC_DEVICE)
            # the ini value may be the pretty "Hands-Free (Baseus Bowie H1s)" —
            # match the raw endpoint by its model string then
            pref = [(i, n) for (i, n) in inputs
                    if pl in n.lower() or (pmodel and pmodel in _mic_model(n))]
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

        _t0 = time.time()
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
            # Already holding this very endpoint? A second handle on an exclusive
            # WDM-KS endpoint fails — that failure is us, not a dead mic.
            if cur_alive and ((dev is None and mic_state.get("is_default"))
                              or (dev is not None and dev == mic_state.get("dev"))):
                return True
            for rate in _rates_for(dev):
                s = None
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
                    if s is not None:   # created but never started: close it (WDM-KS is exclusive)
                        try:
                            s.close()
                        except Exception:
                            pass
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
                        mic_state["name"] = sd.query_devices(mic_state["dev"])["name"]
                    except Exception:
                        mic_state["dev"] = None
                        mic_state["name"] = "System default"
                else:
                    mic_state["is_default"] = False
                    mic_state["dev"] = dev
                    mic_state["name"] = name
                    mic_state["from_pref"] = any(dev == p[0] for p in pref)
                if mic_state["is_default"]:
                    log.info(f"Mic: system default input #{mic_state['dev']} ({mic_state['name']})")
                elif not pref and any(dev == p[0] for p in dflt_pref):
                    log.info(f"System default mic: {name} @ {rate} Hz")
                    if rate != SAMPLE_RATE:
                        log.info(f"Audio stream opened: {name} @ {rate} Hz (native, will resample)")
                else:
                    if not pref:
                        log.warning(f"System default mic unavailable — using fallback: {name}")
                    if pref and not any(dev == p[0] for p in pref):
                        log.warning(f"Preferred mic '{MIC_DEVICE}' is busy/unavailable "
                                    f"(probably held by another app) — using fallback: {name}")
                    if rate != SAMPLE_RATE:
                        log.info(f"Audio stream opened: {name} @ {rate} Hz (native, will resample)")
                    else:
                        log.info(f"Audio stream opened: {name} @ {rate} Hz")
                log.info(f"Mic opened in {time.time() - _t0:.3f}s")
                if mic_state["name"] != mic_state.get("shown_name"):
                    mic_state["shown_name"] = mic_state["name"]
                    try:
                        update_history_menu()
                    except Exception:
                        pass
                return True

        # Nothing opened. If we still HOLD a live stream, keep using it: an
        # exclusive endpoint refuses a second handle, so failing to re-open our
        # own device must not make the app go deaf.
        if cur_alive:
            log.warning(f"No mic could be opened ({last_err}); keeping the existing stream")
            return True
        mic_state["ok"] = False
        log.error(f"No working microphone found: {last_err}")
        if inputs:
            # devices ARE listed but every open was refused — usually the Windows
            # microphone privacy setting ("let desktop apps access your microphone")
            # or another app holding the device; "not found" would send the user
            # looking in the wrong place (R3)
            set_tray(False, T("Нет доступа к микрофону — проверьте разрешения Windows"))
        else:
            set_tray(False, T("Микрофон не найден"))
        return False
    def start_recording():
        with recording["lock"]:
            recording["active"] = True
            recording["frames"] = []
        overlay["visible"] = True
        # H12: feedback (beep / tray icon) must never decide the transition —
        # a failing icon update used to leave active=True while the state
        # stayed idle, and the release key never stopped the recording.
        try:
            play_beep(880, 0.10, "start")
            set_tray(True, T("Идёт запись…"))
        except Exception:
            log.warning("start feedback failed", exc_info=True)
        log.info("● Recording...")

    def stop_and_transcribe():
        paste_target["hwnd"] = _foreground_hwnd()   # the window the text is meant for
        with recording["lock"]:
            recording["active"] = False
            frames = recording["frames"]     # detach: this audio belongs to this job
            recording["frames"] = []
            rate = int(mic_state.get("rate", SAMPLE_RATE))
        _transcribe_q.put((frames, rate))    # hand the audio over FIRST (H12)
        log.info(f"[event] dictation frames={len(frames)} rate={rate}")   # H21: machine-readable
        overlay["visible"] = False
        try:
            play_beep(440, 0.15, "stop")
            set_tray(False, T("Идёт распознавание…"))
        except Exception:
            log.warning("stop feedback failed", exc_info=True)
        if not meeting["active"]:
            close_stream()  # release the mic immediately — other apps can use it
        log.info("Transcribing...")

    def _transcribe_worker(frames, rate):
        # An uncaught exception here only kills the worker, not the hook — but
        # a silent failure is worse, so log it with a traceback.
        try:
            if not frames:
                set_tray(False, T("Готов"))
                return
            audio = np.concatenate(frames, axis=0)

            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            audio = audio.astype(np.float32).flatten()

            # Stream may have run at the device's native rate (44.1/48 kHz) —
            # bring it down to Whisper's 16 kHz before transcribing.
            _rate = rate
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
                set_tray(False, T("Готов"))
                return
            if peak < 0.01:
                log.warning("Audio is SILENT — wrong mic or muted?")
                _now = time.time()
                if _now - silent_hint["at"] > 300:
                    silent_hint["at"] = _now
                    try:
                        if icon_ref["icon"]:
                            icon_ref["icon"].notify(
                                T("Похоже, не тот микрофон — выберите его в меню «Микрофон»"), "VoiceButton")
                    except Exception:
                        pass
                set_tray(False, T("Готов"))
                return

            text = engine.transcribe(audio)
            if LOG_TEXTS:
                log.info(f">> {text}")

            if text:
                if not LITE:
                    history["items"].append(text)
                    if len(history["items"]) > HISTORY_SIZE:
                        history["items"] = history["items"][-HISTORY_SIZE:]
                    history["index"] = 0
                    update_history_menu()
                paste_text(text, expect_hwnd=paste_target["hwnd"])
            else:
                log.info("(no speech detected)")
            set_tray(False, T("Готов"))
        except Exception:
            log.exception("Transcription failed — hotkeys kept alive")
            set_tray(False, T("Ошибка (см. журнал)"))

    _transcribe_q = queue.Queue()

    def _transcribe_pump():
        # One FIFO worker: the next recording waits until the previous one is
        # transcribed and pasted, so results keep their spoken order (a short
        # later phrase cannot overtake a long earlier one).
        while True:
            _frames, _rate = _transcribe_q.get()
            try:
                _transcribe_worker(_frames, _rate)
            except Exception:
                log.exception("Transcribe pump failed")
            finally:
                _transcribe_q.task_done()

    def _notify(msg, title="VoiceButton"):
        # Balloon from the tray. The icon may be missing in a headless run.
        try:
            if icon_ref["icon"]:
                icon_ref["icon"].notify(msg, title)
        except Exception:
            pass
    def _save_meeting_text(path, result):
        txt = Path(path).with_suffix(".txt")
        txt.write_text(result["text"] or "", encoding="utf-8")
        js = Path(path).with_suffix(".json")
        js.write_text(json.dumps({"file": str(path), "text": result["text"],
                                  "segments": result["segments"]},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
        log.info(f"Meeting transcription saved: {txt}")

    def _meeting_worker():
        try:
            wav = meeting["path"]
            if not wav or not Path(wav).exists():
                set_tray(False, T("Готов"))
                return
            audio, sr = load_audio(wav)
            result = _run_with_progress(
                T("VoiceButton — распознавание встречи"),
                lambda prog: transcribe_long(audio, sr, engine, prog))
            _save_meeting_text(Path(wav), result)
            set_tray(False, T("Готов"))
            log.info(f"Meeting done: {len(result['text'])} chars")
            _notify(T("Встреча распознана — текст в папке Meetings (трей → Открыть папку с расшифровками)"))
        except Exception:
            log.exception("Meeting transcription failed")
            set_tray(False, T("Ошибка (см. журнал)"))

    def _meeting_writer(q, wf):
        # The WAV is written HERE, not in the PortAudio callback: a disk stall
        # or a full disk used to be swallowed by `except: pass` in the callback
        # (REC kept glowing on a dead file). The error lands in meeting["error"].
        while True:
            b = q.get()
            if b is None:
                break
            if meeting["error"] is not None:
                continue          # already failed — keep draining to the sentinel
            try:
                wf.writeframes(b)
            except Exception as e:
                meeting["error"] = e
                log.error(f"Meeting WAV write failed: {e}")

    def start_meeting():
        if recording["active"]:
            log.warning("Cannot start a meeting while a dictation is in progress")
            return False
        if online["active"]:
            log.warning("Cannot start a meeting recording while an online meeting is being recorded")
            return False
        if not ensure_stream():
            return False
        d = Path(_meeting_dir())
        wav = wf = fh = None
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            for _n in range(1, 1000):
                wav = d / f"meeting-{stamp}{'' if _n == 1 else f'-{_n}'}.wav"
                try:
                    wf, fh = _open_new_wav(str(wav))     # 'xb': never overwrite another take
                    break
                except FileExistsError:
                    continue
            if wf is None:
                raise RuntimeError("no free meeting WAV name")
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(mic_state.get("rate", SAMPLE_RATE)))
        except Exception as e:
            # H12: the mic is already open — roll it back, never stay half-started
            log.error(f"Meeting start failed: {e}")
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass
            try:
                close_stream()
            except Exception:
                pass
            _notify(T("Не удалось начать запись встречи: {e}").format(e=e))
            return False
        q = queue.Queue()
        meeting.update(active=True, wav=wf, wav_fh=fh, path=wav, started=time.time(),
                       q=q, error=None)
        wt = threading.Thread(target=_meeting_writer, args=(q, wf), daemon=True, name="meeting-writer")
        meeting["writer"] = wt
        wt.start()
        play_beep(880, 0.10)
        set_tray(True, T("● Запись встречи…"))
        log.info(f"Meeting recording started: {wav} @ {mic_state.get('rate')} Hz")
        update_history_menu()
        return True

    def stop_meeting():
        if not meeting["active"]:
            return
        with meeting["q_lock"]:
            meeting["active"] = False
            if meeting["q"] is not None:
                meeting["q"].put(None)      # sentinel after any queued callback block
        if not recording["active"]:
            close_stream()                  # no more callbacks from now on
        wt = meeting.get("writer")
        if wt is not None:
            wt.join(timeout=10)             # drain the queue before closing the WAV
            meeting["writer"] = None
        if meeting["wav"] is not None:
            try:
                meeting["wav"].close()
            except Exception:
                pass
            meeting["wav"] = None
        if meeting.get("wav_fh") is not None:
            try:
                meeting["wav_fh"].close()      # wave does not close a file object it did not open
            except Exception:
                pass
            meeting["wav_fh"] = None
        if meeting.get("error") is not None:
            log.error(f"Meeting recording write error: {meeting['error']}")
            _notify(T("Ошибка записи встречи: файл может быть неполным ({e})").format(e=meeting["error"]))
        set_tray(False, T("Идёт распознавание встречи…"))
        log.info(f"Meeting recording stopped: {meeting['path']} "
                 f"({time.time() - meeting['started']:.0f}s)")
        update_history_menu()
        threading.Thread(target=_meeting_worker, daemon=True).start()

    def on_meeting_toggle(_icon=None, _item=None):
        ctl_q.put("meeting_toggle")

    def start_online():
        """F2: record system sound + own mic as two tracks. Everything is opened
        here and released on stop. The mic goes through WASAPI in SHARED mode
        (not the exclusive WDM-KS endpoint F9 uses), so the meeting app keeps
        its microphone. Never raises: False + tray/log/balloon on failure."""
        if recording["active"] or meeting["active"]:
            log.warning("Cannot start an online meeting during a dictation / meeting recording")
            return False
        try:
            import pyaudiowpatch as pyaudio
        except Exception as e:
            log.error(f"Online meeting needs PyAudioWPatch (pip install pyaudiowpatch): {e}")
            _notify(T("Захват системного звука недоступен: нет библиотеки PyAudioWPatch"))
            return False
        pa, lb_s, mic_s, lb_wf, mic_wf = None, None, None, None, None
        q_lb = q_mic = lb_t = mic_t = None
        lb_fh = mic_fh = None
        try:
            pa = pyaudio.PyAudio()
            wasapi = next((pa.get_host_api_info_by_index(i) for i in range(pa.get_host_api_count())
                           if pa.get_host_api_info_by_index(i).get("type") == pyaudio.paWASAPI), None)
            if wasapi is None or wasapi.get("defaultOutputDevice") is None:
                raise RuntimeError("WASAPI default output not found")
            out_name = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])["name"]
            lb_dev = next((d for d in pa.get_loopback_device_info_generator()
                           if out_name in d["name"] or d["name"] in out_name), None)
            if lb_dev is None:
                lb_dev = next(pa.get_loopback_device_info_generator(), None)
            if lb_dev is None:
                raise RuntimeError("WASAPI loopback device not found")
            # own mic: the preferred one (ini [audio] mic) among WASAPI inputs, else the default input
            mic_idx = wasapi.get("defaultInputDevice")
            if MIC_DEVICE and isinstance(MIC_DEVICE, str):
                pl = MIC_DEVICE.strip().lower()
                for i in range(pa.get_device_count()):
                    d = pa.get_device_info_by_index(i)
                    if (d.get("hostApi") == wasapi["index"] and d.get("maxInputChannels", 0) > 0
                            and pl in (d.get("name") or "").lower()):
                        mic_idx = i
                        break
            if mic_idx is None or mic_idx < 0:
                raise RuntimeError("WASAPI default input (microphone) not found")
            mic_dev = pa.get_device_info_by_index(mic_idx)
            lb_rate, lb_ch = int(lb_dev["defaultSampleRate"]), int(lb_dev["maxInputChannels"])
            mic_rate, mic_ch = int(mic_dev["defaultSampleRate"]), int(mic_dev["maxInputChannels"])
            d = Path(_meeting_dir())
            stamp = time.strftime("%Y%m%d-%H%M%S")
            base = lb_wf = mic_wf = lb_fh = mic_fh = None
            for _n in range(1, 1000):
                base = d / f"online-{stamp}{'' if _n == 1 else f'-{_n}'}"
                try:
                    lb_wf, lb_fh = _open_new_wav(str(base) + "-system.wav")
                    mic_wf, mic_fh = _open_new_wav(str(base) + "-mic.wav")
                    break
                except FileExistsError:
                    if lb_fh is not None:
                        lb_wf.close()
                        lb_fh.close()
                    lb_wf = lb_fh = mic_wf = mic_fh = None
                    continue
            if mic_wf is None:
                raise RuntimeError("could not create a unique online-meeting WAV name")
            for wf, rate in ((lb_wf, lb_rate), (mic_wf, mic_rate)):
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(rate)

            def _writer(channels, q, rate, t0):
                # PortAudio callback thread: only pack + enqueue (cheap). The
                # WAV I/O (and its errors) live in the pump thread below.
                def _cb(in_data, frame_count, time_info, status):
                    try:
                        x = np.frombuffer(in_data, dtype=np.int16)
                        if channels > 1:
                            x = x.reshape(-1, channels).mean(axis=1)
                        q.put_nowait((int((time.monotonic() - t0) * rate), frame_count,
                                      x.astype(np.int16).tobytes()))
                    except Exception:
                        pass
                    return (None, pyaudio.paContinue)
                return _cb

            def _pump(q, wf, rate):
                # Each WAV follows WALL time: a loopback that delivers no frames
                # while nothing plays is padded with silence, so the two tracks
                # stay aligned. Write errors land in online["error"] (was
                # `except: pass` inside the callback).
                written = 0
                err = None
                while True:
                    item = q.get()
                    if item is None:
                        break
                    if err is not None:
                        continue        # keep draining to the sentinel
                    now_m, frame_count, payload = item
                    try:
                        gap = now_m - written - frame_count
                        if gap > rate * 60:
                            log.warning(f"Online writer: gap {gap / rate:.0f} s — resync without padding")
                            gap = 0
                            written = now_m - frame_count
                        elif gap > rate // 4:
                            wf.writeframes(np.zeros(gap, dtype=np.int16).tobytes())
                            written += gap
                        wf.writeframes(payload)
                        written += frame_count
                    except Exception as e:
                        err = e
                        online["error"] = e
                        log.error(f"Online WAV write failed: {e}")

            q_lb, q_mic = queue.Queue(), queue.Queue()
            t0_wall = time.time()
            t0 = time.monotonic()   # gap accounting must not depend on the wall clock
            lb_t = threading.Thread(target=_pump, args=(q_lb, lb_wf, lb_rate), daemon=True)
            mic_t = threading.Thread(target=_pump, args=(q_mic, mic_wf, mic_rate), daemon=True)
            lb_t.start()
            mic_t.start()
            lb_s = pa.open(format=pyaudio.paInt16, channels=lb_ch, rate=lb_rate, input=True,
                           input_device_index=lb_dev["index"], frames_per_buffer=max(1, int(lb_rate * 0.1)),
                           stream_callback=_writer(lb_ch, q_lb, lb_rate, t0))
            mic_s = pa.open(format=pyaudio.paInt16, channels=mic_ch, rate=mic_rate, input=True,
                            input_device_index=mic_idx, frames_per_buffer=max(1, int(mic_rate * 0.1)),
                            stream_callback=_writer(mic_ch, q_mic, mic_rate, t0))
            lb_s.start_stream()
            mic_s.start_stream()
        except Exception as e:
            log.exception(f"Online meeting start failed: {e}")
            for s in (lb_s, mic_s):
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
            for q in (q_lb, q_mic):        # stop the pump threads, if they were started
                if q is not None:
                    try:
                        q.put(None)
                    except Exception:
                        pass
            for t in (lb_t, mic_t):
                if t is not None:
                    try:
                        t.join(timeout=2)
                    except Exception:
                        pass
            for wf in (lb_wf, mic_wf):
                if wf is not None:
                    try:
                        wf.close()
                    except Exception:
                        pass
            for fh in (lb_fh, mic_fh):
                if fh is not None:
                    try:
                        fh.close()
                    except Exception:
                        pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            _notify(T("Не удалось начать онлайн-встречу: {e}").format(e=e))
            return False
        online.update(active=True, pa=pa, lb=lb_s, mic=mic_s, lb_wav=lb_wf, mic_wav=mic_wf,
                      lb_fh=lb_fh, mic_fh=mic_fh,
                      lb_q=q_lb, mic_q=q_mic, lb_t=lb_t, mic_t=mic_t, error=None,
                      base=str(base), started=t0_wall)
        play_beep(880, 0.10)
        set_tray(True, T("● Онлайн-встреча…"))
        log.info(f"Online meeting started: system sound '{lb_dev['name']}' @ {lb_rate} Hz, "
                 f"mic '{mic_dev['name']}' @ {mic_rate} Hz (WASAPI shared) -> {base}-system/-mic.wav")
        update_history_menu()
        return True

    def _close_online():
        online["active"] = False
        for k in ("lb", "mic"):
            s = online.get(k)
            online[k] = None
            if s is not None:
                try:
                    s.stop_stream()
                    s.close()
                except Exception:
                    pass
        # Streams are stopped (no more callbacks): sentinel -> join -> close WAV.
        for qk, tk, wk, fk in (("lb_q", "lb_t", "lb_wav", "lb_fh"),
                               ("mic_q", "mic_t", "mic_wav", "mic_fh")):
            q = online.get(qk)
            online[qk] = None
            t = online.get(tk)
            online[tk] = None
            if q is not None:
                try:
                    q.put(None)
                except Exception:
                    pass
            if t is not None:
                try:
                    t.join(timeout=10)
                except Exception:
                    pass
            wf = online.get(wk)
            online[wk] = None
            if wf is not None:
                try:
                    wf.close()
                except Exception:
                    pass
            fh = online.get(fk)
            online[fk] = None
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass
        pa = online.get("pa")
        online["pa"] = None
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass

    def stop_online():
        if not online["active"]:
            return
        _close_online()
        if online.get("error") is not None:
            log.error(f"Online meeting write error: {online['error']}")
            _notify(T("Ошибка записи онлайн-встречи: файл может быть неполным ({e})").format(e=online["error"]))
        set_tray(False, T("Идёт распознавание онлайн-встречи…"))
        log.info(f"Online meeting stopped: {online['base']}-system/-mic.wav "
                 f"({time.time() - online['started']:.0f}s)")
        update_history_menu()
        threading.Thread(target=_online_worker, daemon=True).start()

    def on_online_toggle(_icon=None, _item=None):
        ctl_q.put("online_toggle")

    def _online_worker():
        try:
            base = online.get("base")
            if not base or not Path(base + "-system.wav").exists():
                set_tray(False, T("Готов"))
                return
            tracks = {}

            def _work(prog):
                for key, suffix, who in (("remote", "-system.wav", "Они"), ("local", "-mic.wav", "Я")):
                    audio, sr = load_audio(base + suffix)
                    offset = 0.0 if key == "remote" else 0.5

                    def cb(done, total, msg="", _o=offset, _w=who):
                        prog(_o + 0.5 * done / max(total, 1), 1.0, f"{_w}: {msg}" if msg else _w)
                    tracks[key] = transcribe_long(audio, sr, engine, cb)
                return tracks
            tracks = _run_with_progress(T("VoiceButton — распознавание онлайн-встречи"), _work)
            rows = interleave_tracks(tracks["remote"]["segments"], tracks["local"]["segments"],
                                     label_remote=T("Они"), label_local=T("Я"))
            text = format_dialogue(rows)
            Path(base + ".txt").write_text(text, encoding="utf-8")
            Path(base + ".json").write_text(json.dumps(
                {"file": base + "-system.wav", "text": text, "dialogue": rows,
                 "remote": tracks["remote"]["segments"], "local": tracks["local"]["segments"]},
                ensure_ascii=False, indent=1), encoding="utf-8")
            set_tray(False, T("Готов"))
            log.info(f"Online meeting done: {len(rows)} lines -> {base}.txt")
            _notify(T("Речь не найдена") if not rows else
                    T("Онлайн-встреча распознана: {n} реплик — текст в папке Meetings").format(n=len(rows)))
        except Exception:
            log.exception("Online meeting transcription failed")
            set_tray(False, T("Ошибка (см. журнал)"))
            _notify(T("Распознавание онлайн-встречи не удалось — подробности в журнале"))

    def on_transcribe_file(_icon=None, _item=None):
        open_transcribe_window(engine)

    def on_open_log(_icon=None, _item=None):
        try:
            os.startfile(os.path.dirname(LOG_FILE))
        except Exception as e:
            log.error(f"Could not open log folder: {e}")

    def on_open_meetings(_icon=None, _item=None):
        # Where the meeting / online-meeting transcripts land — without this
        # item a finished recording was only findable through the log.
        try:
            os.startfile(_meeting_dir())
        except Exception as e:
            log.error(f"Could not open meetings folder: {e}")

    def on_open_settings(_icon=None, _item=None):
        # voicebutton.ini in the default editor; created (with a header) on
        # first use so the item never dead-ends. Edits apply after a restart:
        # tray → Перезапустить.
        try:
            if not CONFIG_FILE.exists():
                CONFIG_FILE.write_text(
                    T("; VoiceButton — настройки этой машины (пример: voicebutton.ini.example).\n"
                      "; Удалите файл, чтобы вернуть значения по умолчанию.\n"
                      "; Правки действуют после перезапуска: трей → Перезапустить.\n"),
                    encoding="utf-8")
                log.info(f"Created empty config: {CONFIG_FILE}")
            os.startfile(CONFIG_FILE)
        except Exception as e:
            log.error(f"Could not open settings: {e}")

    def on_autostart_toggle(_icon=None, _item=None):
        want = not autostart_enabled()
        ok = set_autostart(want)
        log.info(f"Autostart -> {'on' if want else 'off'}: {'ok' if ok else 'FAILED'}")
        if not ok:
            _notify(T("Не удалось изменить автозапуск (запись в реестр недоступна)"))
        update_history_menu()

    def on_channel(_icon=None, _item=None):
        import webbrowser
        webbrowser.open(CHANNEL_URL)

    def on_about(_icon=None, _item=None):
        threading.Thread(target=_about_window, daemon=True).start()

    @_tk_cleanup
    def _about_window():
        # Version + what the app runs with + where its files are. Tk in its own
        # thread, like the F1 window: the tray thread must not block.
        import tkinter as tk
        from tkinter import ttk
        def _src(k):
            return T("клавиша {k}").format(k=k.upper()) if k else T("только из трея")
        meet = _src(MEETING_HOTKEY)
        onet = _src(ONLINE_HOTKEY)
        on_word = T("да") if autostart_enabled() else T("нет")
        info = "\n".join([
            T("Голосовой ввод: держите клавишу, говорите, отпустите — текст вставится в окно."),
            "",
            T("Движок: {v}").format(v=f"{engine.describe()} ({device})"),
            T("Микрофон: {v}").format(v=mic_state["name"]),
            T("Клавиши: {v}").format(v=f"{HOTKEY.upper()} — {T('говорить (удерживать)')}, {CONTINUOUS_HOTKEY.upper()} — {T('непрерывный режим')}"),
            f"          {HISTORY_KEY.upper()} — {T('вставить из истории')}",
            T("Встреча: {v} · онлайн-встреча: {w}").format(v=meet, w=onet),
            T("Запуск с Windows: {v} (переключается в меню трея)").format(v=on_word),
            "",
            T("Настройки: {v}").format(v=str(CONFIG_FILE)),
            T("Журнал: {v}").format(v=LOG_FILE),
            T("Расшифровки встреч: {v}").format(v=_meeting_dir()),
            T("Модели: {v}").format(v=cache_display),
        ])
        root = tk.Tk()
        root.title(T("О программе — VoiceButton"))
        root.geometry("620x420")
        root.attributes("-topmost", True)
        body = tk.Frame(root)
        body.pack(fill="both", expand=True, padx=16, pady=(14, 8))
        tk.Label(body, text=f"VoiceButton {APP_VERSION}",
                 font=("Segoe UI", 14, "bold")).pack(anchor="w")
        txt = tk.Text(body, wrap="word", height=13, relief="flat", bg=body.cget("bg"))
        txt.pack(fill="both", expand=True, pady=(6, 0))
        txt.insert("1.0", info)
        txt.config(state="disabled")
        btns = tk.Frame(root)
        btns.pack(fill="x", padx=16, pady=(4, 12))

        def _releases():
            import webbrowser
            webbrowser.open(RELEASES_URL)
        ttk.Button(btns, text=T("Справка"), command=on_help).pack(side="left")
        ttk.Button(btns, text=T("Страница релизов"), command=_releases).pack(side="left")
        ttk.Button(btns, text=T("Закрыть"), command=root.destroy).pack(side="right")
        root.mainloop()

    def on_help(_icon=None, _item=None):
        threading.Thread(target=_help_window, daemon=True).start()

    def _help_text():
        # Built from the LIVE config: remapped hotkeys show up as remapped.
        def _k(key):
            return key.upper() if key else T("из меню трея")
        beta = T(" (бета)") if "b" in APP_VERSION.lower() else ""
        eng = f"{engine.describe()} ({device})"
        mic = mic_state["name"]
        if _UI == "en":
            lines = [
                "## How to use",
                "1. Put the cursor where you want the text.",
                f"2. Hold {HOTKEY.upper()} and speak — a level bar shows in the corner.",
                "3. Release — the text pastes itself. The clipboard is preserved.",
                "",
                "## Hotkeys",
                f"• {HOTKEY.upper()} — hold: dictation",
                f"• {CONTINUOUS_HOTKEY.upper()} — continuous mode (on/off)",
                f"• {HISTORY_KEY.upper()} — paste the last dictation; each next press goes one step back (last {HISTORY_SIZE} kept)",
                f"• Record a meeting — {_k(MEETING_HOTKEY)}",
                f"• Record an online meeting — {_k(ONLINE_HOTKEY)}",
                f"• Help — {_k(HELP_HOTKEY)}",
                "• If a key is taken by another app (e.g. an IDE), remap it: tray → Hotkeys…",
                "",
                "## Features",
                "• Dictation into any window: the text is pasted at the cursor.",
                "• Continuous mode — for long passages without holding the key.",
                "• History of recent dictations — the History menu pastes a line on click.",
                "• Transcribe file… — wav, mp3, m4a, ogg and more: text in the window, «Save» wherever you want.",
                "• Record a meeting — the microphone to WAV; on stop, text and a JSON with timestamps.",
                "• Record an online meeting — the others (system sound) and you (microphone) as two tracks; on stop, a «They / Me» dialogue with timestamps. The microphone is taken in shared mode, so the meeting app keeps it.",
                "• Microphone — pick a microphone; if the chosen one is gone, the system default is used.",
                "• Engine and Model — the recognition engine and model (restart).",
                "• Beeps — record start/stop signals.",
                "• Start with Windows — a menu tick, no administrator rights needed.",
                "",
                "## Where things are",
                f"• Meeting and online-meeting transcripts: {MEETING_DIR}",
                f"• Settings: {CONFIG_FILE} (open from the menu; edits apply after «Restart»)",
                f"• Log: {LOG_FILE}",
                f"• Models: {cache_display}",
                "",
                "## If something is wrong",
                "• No text and «Audio is SILENT» in the log — wrong microphone: pick it under Microphone.",
                "• The paste did not land — the target window runs as administrator (out of scope).",
                "• The phrase was cut — don't leave long pauses inside a dictation; release and press again.",
                "• Everything else — the log: tray → Open log folder.",
                "",
                "## Settings (voicebutton.ini)",
                "The file sits next to the program; if absent, defaults are used. Sections: [model] engine, model, device; [audio] microphone; [hotkeys] keys; [prompt] vocabulary and fixes; [feedback] beeps and the level bar; [ui] language; [log] log; [meetings] transcripts folder. Example — voicebutton.ini.example in the repository.",
                "",
                "## About",
                f"VoiceButton {APP_VERSION}{beta} · {eng} · microphone: {mic}",
            ]
        else:
            lines = [
                "## Как пользоваться",
                "1. Поставьте курсор туда, куда нужен текст.",
                f"2. Зажмите {HOTKEY.upper()} и говорите — в углу экрана видна полоска уровня.",
                "3. Отпустите — текст вставится сам. Буфер обмена при этом сохраняется.",
                "",
                "## Горячие клавиши",
                f"• {HOTKEY.upper()} — удерживать: диктовка",
                f"• {CONTINUOUS_HOTKEY.upper()} — непрерывный режим (вкл/выкл)",
                f"• {HISTORY_KEY.upper()} — вставить последнюю диктовку; каждое следующее нажатие — на шаг назад (в истории {HISTORY_SIZE} последних)",
                f"• Запись встречи — {_k(MEETING_HOTKEY)}",
                f"• Запись онлайн-встречи — {_k(ONLINE_HOTKEY)}",
                f"• Справка — {_k(HELP_HOTKEY)}",
                "• Если клавиша занята другой программой (например, IDE) — переназначьте: трей → Горячие клавиши…",
                "",
                "## Возможности",
                "• Диктовка в любое окно: текст вставляется в позицию курсора.",
                "• Непрерывный режим — для длинных фрагментов без удержания клавиши.",
                "• История последних диктовок — меню «История», строка вставляется щелчком.",
                "• Распознать файл… — wav, mp3, m4a, ogg и другие: текст в окне, «Сохранить» куда нужно.",
                "• Записать встречу — микрофон в WAV, по остановке текст и JSON с таймкодами.",
                "• Записать онлайн-встречу — собеседники (системный звук) и вы (микрофон) двумя дорожками; по остановке диалог «Они / Я» с таймкодами. Микрофон берётся в общем режиме, поэтому программа встречи его не теряет.",
                "• Микрофон — выбор микрофона; если выбранного нет, берётся системный.",
                "• Движок и модель — движок и модель распознавания (перезапуск).",
                "• Сигналы — сигналы начала и окончания записи.",
                "• Запускать с Windows — галочка в меню, права администратора не нужны.",
                "",
                "## Где что лежит",
                f"• Расшифровки встреч и онлайн-встреч: {_meeting_dir()}",
                f"• Настройки: {CONFIG_FILE} (открываются из меню; правки применяются после «Перезапустить»)",
                f"• Журнал: {LOG_FILE}",
                f"• Модели: {cache_display}",
                "",
                "## Если что-то не так",
                "• Текста нет, в журнале «Audio is SILENT» — не тот микрофон: выберите его в меню «Микрофон».",
                "• Вставка не сработала — целевое окно запущено от имени администратора (вне охвата).",
                "• Фраза обрезалась — не держите длинных пауз внутри диктовки; отпустите и нажмите снова.",
                "• Всё остальное — журнал: трей → Открыть папку с журналом.",
                "",
                "## Настройки (voicebutton.ini)",
                "Файл рядом с программой; отсутствует — значения по умолчанию. Секции: [model] движок, модель, устройство; [audio] микрофон; [hotkeys] клавиши; [prompt] словарь терминов и замены; [feedback] сигналы и индикатор; [ui] язык; [log] журнал; [meetings] папка расшифровок. Пример — voicebutton.ini.example в репозитории.",
                "",
                "## О программе",
                f"VoiceButton {APP_VERSION}{beta} · {engine.describe()} ({device}) · микрофон: {mic_state['name']}",
            ]
        return "\n".join(lines)

    def _help_window():
        import webbrowser
        show_text_window(T("Справка — VoiceButton"), _help_text(),
                         buttons=[(T("Папка расшифровок"), on_open_meetings),
                                  (T("Документация"), lambda: webbrowser.open(DOCS_URL))])

    def _foreground_hwnd():
        try:
            import ctypes
            return int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            return 0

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
            if LOG_WINDOW_TITLES:
                return f"pid={pid.value} exe={exe} title={buf.value!r}"
            return f"pid={pid.value} exe={exe}"
        except Exception as e:
            return f"<unknown: {e}>"

    paste_q = queue.Queue()

    def _paste_worker():
        # ONE serialized paste handler: the F9 result, F8 history and the tray
        # history all go through here — a second paste waits until the first
        # clipboard restore has finished (before: overlapping paste_text() calls
        # fought over the clipboard, and a restore could wipe what the user
        # copied in the meantime).
        while True:
            _text, _expect = paste_q.get()
            try:
                _do_paste(_text, _expect)
            except Exception:
                log.exception("Paste failed")
            finally:
                paste_q.task_done()

    def paste_text(text, expect_hwnd=None):
        """Queue the text for the single paste worker (never blocks the caller)."""
        paste_q.put((text, expect_hwnd))

    def _restore_clipboard(snap):
        if snap is None:
            log.warning("Clipboard not restored (snapshot unavailable) — dictated text stays.")
            return False
        ok = clipboard_restore_snapshot(snap)
        if ok:
            log.info("Clipboard restored.")
        else:
            log.warning("Clipboard restore FAILED — some previous content may be lost.")
        return ok

    def _do_paste(text, expect_hwnd=None):
        """Paste text at the cursor position. Saves/restores the WHOLE clipboard.

        Runs in the paste worker thread, never in the hotkey callback: the
        `keyboard` library dispatches its own hook on that thread, so a
        synthetic Ctrl+V sent from inside the callback is dropped — the text
        reached the clipboard but never the target window.
        """
        import pyperclip

        log.info(f"Paste target: {_foreground_info()}")
        snap = clipboard_snapshot()   # EVERY global-memory format, not just text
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
        # the clipboard must still hold OUR text when Ctrl+V goes out: another
        # app may have replaced it in between — then pasting would insert junk
        got = clipboard_get_text() if copied else None
        if got is None or got.strip() != text.strip():
            log.error(f"paste aborted: clipboard is locked or holds foreign text "
                      f"(got {0 if got is None else len(got)} chars, want {len(text)})")
            play_beep(220, 0.25)
            set_tray(False, "Clipboard busy")
            if snap is not None and copied:
                _restore_clipboard(snap)   # put the user's clipboard back if ours landed
            return
        seq_ours = clipboard_seq()
        log.info(f"paste: via {how} (format={PASTE_FORMAT}), {len(text)} chars, lcid={lcid}")
        time.sleep(0.05)

        if expect_hwnd and _foreground_hwnd() != expect_hwnd:
            # The user switched windows while the model was working: never
            # paste into a foreign window (a chat, a bank form...). The text
            # stays in history (F8) and the old clipboard comes back.
            log.warning(f"Paste skipped: foreground window changed (expected {expect_hwnd}, "
                        f"now {_foreground_hwnd()})")
            if clipboard_seq() == seq_ours:
                _restore_clipboard(snap)
            _notify(T("Текст не вставлен: окно сменилось. Текст в истории — {K}.").format(
                K=HISTORY_KEY.upper()))
            return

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
            try:                       # H12: never leave a synthetic modifier down
                keyboard.release("v")
                keyboard.release("ctrl")
            except Exception:
                pass
            try:
                import pyautogui
                pyautogui.hotkey("ctrl", "v")
                log.info("pyautogui Ctrl+V sent.")
            except Exception as e2:
                log.error(f"pyautogui fallback failed: {e2}")

        time.sleep(0.7)
        # Restore only if the clipboard is still OURS: the user may have copied
        # something new meanwhile — that must never be overwritten.
        if clipboard_seq() != seq_ours:
            log.info("Clipboard changed by another app — not restoring.")
            return
        _restore_clipboard(snap)

    # ── Hotkey handlers ─────────────────────────────────────
    # H5/H11: handlers only enqueue a command for the controller thread — the
    # keyboard event thread never waits for the microphone, the clipboard or a
    # menu rebuild.
    def on_press(event=None):
        ctl_q.put("ptt_down")

    def on_release(event=None):
        ctl_q.put("ptt_up")

    def on_continuous(event=None):
        ctl_q.put("cont_toggle")

    def on_history(event=None):
        ctl_q.put("history")

    def _history_paste():
        # HISTORY_KEY re-pastes dictations; each further press goes one step back
        items = history["items"]
        if not items:
            log.info("History is empty.")
            return
        i = history["index"] % len(items)
        text = items[len(items) - 1 - i]
        history["index"] = i + 1
        if LOG_TEXTS:
            log.info(f"History paste ({i + 1}/{len(items)} back): {text[:60]}")
        paste_text(text, expect_hwnd=_foreground_hwnd())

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
        txt = canvas.create_text(W // 2, H // 2, text="", fill="#f85149", font=("Segoe UI", 8, "bold"))

        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{W}x{H}+{sw - W - 24}+{sh - H - 96}")

        shown = {"v": False}

        def tick():
            # speech rms ~0.05-0.15 -> scale x8 so normal voice fills the bar
            lvl = min(1.0, overlay["level"] * 8.0)
            w = int(W * lvl)
            if meeting["active"] or online["active"]:
                _el = int(time.time() - (meeting["started"] if meeting["active"] else online["started"]))
                canvas.itemconfigure(txt, text=f"● REC  {_el // 60:02d}:{_el % 60:02d}")
                canvas.coords(bar, 0, 0, 0, H)
            else:
                canvas.itemconfigure(txt, text="")
                canvas.coords(bar, 0, 0, w, H)
                canvas.itemconfigure(bar, fill="#f85149" if lvl >= 0.98 else "#39d353")
            visible = overlay["visible"] or meeting["active"] or online["active"]
            if visible and not shown["v"]:
                root.deiconify()
                root.attributes("-topmost", True)
                shown["v"] = True
            elif not visible and shown["v"]:
                root.withdraw()
                shown["v"] = False
            root.after(50, tick)

        root.withdraw()
        tick()
        root.mainloop()

    # ── Controller thread (H5): applies capture commands one by one ────────
    def _ctl_stop_dictation():
        ctl["state"] = "STOPPING"
        try:
            stop_and_transcribe()
        finally:
            ctl["state"] = "IDLE"

    def _ctl_handle(cmd):
        if ctl["shutting"]:
            log.info(f"[ctl] {cmd} ignored — shutting down")
            return
        st = ctl["state"]
        if cmd == "ptt_down":
            if st == "CONTINUOUS":
                log.info("[hotkey] ptt-press")
                _ctl_stop_dictation()            # F9 during continuous = stop
            elif st == "IDLE":
                log.info("[hotkey] ptt-press")   # the release gate greps this line
                ctl["state"] = "OPENING"
                if not ensure_stream():
                    ctl["state"] = "IDLE"
                    return
                start_recording()
                ctl["state"] = "PTT"
            elif st == "PTT":
                pass                             # auto-repeat of a held F9
            else:
                log.info(f"[ctl] ptt ignored in state {st}")
        elif cmd == "ptt_up":
            if st == "PTT":
                _ctl_stop_dictation()
        elif cmd == "cont_toggle":
            if st == "CONTINUOUS":
                _ctl_stop_dictation()
            elif st == "IDLE":
                ctl["state"] = "OPENING"
                if not ensure_stream():
                    ctl["state"] = "IDLE"
                    return
                start_recording()
                ctl["state"] = "CONTINUOUS"
                log.info("Continuous mode activated.")
            else:
                log.info(f"[ctl] continuous toggle ignored in state {st}")
        elif cmd == "meeting_toggle":
            if st == "MEETING":
                ctl["state"] = "STOPPING"
                try:
                    stop_meeting()
                finally:
                    ctl["state"] = "IDLE"
            elif st == "IDLE":
                ctl["state"] = "OPENING"
                try:
                    ok = start_meeting()
                except Exception:
                    ctl["state"] = "IDLE"
                    raise
                ctl["state"] = "MEETING" if ok else "IDLE"
            else:
                log.info(f"[ctl] meeting toggle ignored in state {st}")
        elif cmd == "online_toggle":
            if st == "ONLINE":
                ctl["state"] = "STOPPING"
                try:
                    stop_online()
                finally:
                    ctl["state"] = "IDLE"
            elif st == "IDLE":
                ctl["state"] = "OPENING"
                try:
                    ok = start_online()
                except Exception:
                    ctl["state"] = "IDLE"
                    raise
                ctl["state"] = "ONLINE" if ok else "IDLE"
            else:
                log.info(f"[ctl] online toggle ignored in state {st}")
        elif cmd == "history":
            _history_paste()
        else:
            log.warning(f"[ctl] unknown command {cmd!r}")

    def _ctl_recover():
        """A transition blew up: get back to a consistent IDLE (H12)."""
        try:
            if recording["active"]:
                with recording["lock"]:
                    recording["active"] = False
                    recording["frames"] = []
                overlay["visible"] = False
        except Exception:
            pass
        try:
            if meeting["active"]:
                stop_meeting()
        except Exception:
            log.exception("rollback: stop_meeting failed")
        try:
            if online["active"]:
                _close_online()
        except Exception:
            log.exception("rollback: _close_online failed")
        try:
            if stream_ref.get("stream") is not None and not meeting["active"] and not online["active"]:
                close_stream()
        except Exception:
            pass
        ctl["state"] = "IDLE"
        try:
            set_tray(False, T("Ошибка (см. журнал)"))
        except Exception:
            pass

    def _ctl_worker():
        while True:
            cmd = ctl_q.get()
            try:
                _ctl_handle(cmd)
            except Exception:
                log.exception(f"Controller command {cmd!r} failed")
                try:
                    _ctl_recover()
                except Exception:
                    log.exception("Controller recovery failed")
                    ctl["state"] = "IDLE"
            finally:
                ctl_q.task_done()

    def _run_overlay():
        try:
            overlay_loop()
        except Exception as e:
            log.warning(f"Overlay failed (app continues without it): {e}")

    if OVERLAY_ENABLED:
        threading.Thread(target=_run_overlay, daemon=True).start()

    threading.Thread(target=_transcribe_pump, daemon=True).start()
    threading.Thread(target=_paste_worker, daemon=True).start()
    threading.Thread(target=_ctl_worker, daemon=True, name="capture-controller").start()

    # ── Mic opens on demand ─────────────────────────────────
    # Do NOT keep a stream open at startup: WDM-KS capture is exclusive and an
    # idle VoiceButton would block Bitrix/other apps from the microphone.
    # ensure_stream() opens the best mic on each F9 press; stop_and_transcribe
    # closes it again.

    # Bind hotkeys — wrapped so an exception in a hook callback (which runs
    # in the keyboard listener thread and would otherwise be silently swallowed)
    # logs its entry and error instead of killing the hotkeys.
    def _safe_hotkey(name, fn, log_each=True):
        def _wrapped(event=None):   # combos call it without an event
            try:
                if log_each:
                    log.info(f"[hotkey] {name}")
                fn(event)
            except Exception as e:
                log.error(f"Hotkey handler {name} failed: {e}", exc_info=True)
        return _wrapped

    def register_hotkeys():
        """(Re)bind the hotkeys to the current values. A single key goes through
        keyboard.on_press_key, a combo (ctrl+shift+f9) through bind_combo_hotkey()."""
        try:
            keyboard.unhook_all()
        except Exception:
            pass

        combos = []
        for _spec in (HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, MEETING_HOTKEY,
                      ONLINE_HOTKEY, HELP_HOTKEY):
            if _spec and "+" in _spec:
                _parts = [x.strip().lower() for x in _spec.split("+") if x.strip()]
                if len(_parts) >= 2:
                    combos.append((_parts[:-1], _parts[-1]))

        def _bind(name, down, up=None, once=False):
            """once=True: only a real down->up->down transition fires — holding
            F10 (auto-repeat) must not toggle start/stop/start."""
            if not name:
                return
            if "+" in name:
                try:
                    bind_combo_hotkey(name, down, up)
                except Exception as e:
                    log.error(f"Hotkey '{name}' not registered: {e}")
                return
            if once:
                _st = {"held": False}
                _d0, _u0 = down, up

                def down(e=None, _s=_st, _f=_d0):
                    if _s["held"]:
                        return
                    _s["held"] = True
                    _f(e)

                def up(e=None, _s=_st, _f=_u0):
                    _s["held"] = False
                    if _f:
                        _f(e)
            # a combo whose main key is this single key owns the press while its
            # modifiers are held (F9 and Ctrl+F9 must not both fire)
            _d1 = down

            def _guarded(e=None, _d=_d1, _n=name):
                try:
                    if any(_k == _n and all(keyboard.is_pressed(m) for m in _mods)
                           for _mods, _k in combos):
                        return
                except Exception:
                    pass
                _d(e)

            down = _guarded
            try:
                keyboard.on_press_key(name, down, suppress=False)
                if up:
                    keyboard.on_release_key(name, up, suppress=False)
            except Exception as e:
                log.error(f"Hotkey '{name}' not registered: {e}")

        _bind(HOTKEY, _safe_hotkey("ptt-press", on_press, log_each=False),
              _safe_hotkey("ptt-release", on_release))
        _bind(CONTINUOUS_HOTKEY, _safe_hotkey("continuous", on_continuous), once=True)
        if LITE:
            return              # the Lite build is just the button
        _bind(HISTORY_KEY, _safe_hotkey("history", on_history), once=True)
        _bind(MEETING_HOTKEY, _safe_hotkey("meeting", on_meeting_toggle), once=True)
        _bind(ONLINE_HOTKEY, _safe_hotkey("online", on_online_toggle), once=True)
        _bind(HELP_HOTKEY, _safe_hotkey("help", on_help), once=True)
        for label, key in (("Meeting", MEETING_HOTKEY), ("Online meeting", ONLINE_HOTKEY),
                           ("Help", HELP_HOTKEY)):
            if key:
                log.info(f"{label} hotkey: {key.upper()}")

    if not dump_menu:
        register_hotkeys()

        if LITE:
            log.info(f"Ready (Lite). Hold {HOTKEY.upper()} to record, "
                     f"{CONTINUOUS_HOTKEY.upper()} toggles continuous.")
        else:
            log.info(f"Ready. Hold {HOTKEY.upper()} to record, {CONTINUOUS_HOTKEY.upper()} toggles continuous, "
                     f"{HISTORY_KEY.upper()} pastes history.")

    # ── Tray menu ───────────────────────────────────────────
    # Find model cache path for info display
    cache_display = MODEL_CACHE_DIR or (
        f"{Path.home() / '.cache' / 'voicebutton'}; "
        f"{Path.home() / '.cache' / 'huggingface' / 'hub'}")   # H27: the real folders, not just HF

    def _drain_queues(timeout_s=3.0):
        """H22: paste and transcription run in daemon threads — give an in-flight
        job a moment to finish (clipboard restore, Ctrl+V) before exiting."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if (not getattr(paste_q, "unfinished_tasks", 0)
                    and not getattr(_transcribe_q, "unfinished_tasks", 0)):
                return
            time.sleep(0.05)

    def on_exit(icon, item):
        log.info("Exiting...")
        ctl["shutting"] = True          # H22: no new capture commands from now on
        try:
            s = stream_ref["stream"]
            if s is not None:
                s.stop()
                s.close()
        except Exception:
            pass
        if meeting["active"]:
            with meeting["q_lock"]:
                meeting["active"] = False
                if meeting["q"] is not None:
                    meeting["q"].put(None)
            wt = meeting.get("writer")
            if wt is not None:
                wt.join(timeout=3)
                meeting["writer"] = None
            if meeting["wav"] is not None:
                try:
                    meeting["wav"].close()
                except Exception:
                    pass
            meeting["wav"] = None
            if meeting.get("wav_fh") is not None:
                try:
                    meeting["wav_fh"].close()
                except Exception:
                    pass
                meeting["wav_fh"] = None
            log.info(f"Meeting recording saved (transcription skipped on exit): {meeting['path']}")
        if online["active"]:
            _close_online()
            log.info(f"Online meeting saved (transcription skipped on exit): {online['base']}")
        _drain_queues(3.0)
        keyboard.unhook_all()
        icon.stop()

    def _make_history_paster(idx):
        def _paste(icon, item):
            if idx < len(history["items"]):
                paste_text(history["items"][idx])
        return _paste

    def _choose_hotkeys(icon, item):
        """Tray → Горячие клавиши…: pick new keys in a dialog, save them to the ini
        and rebind the hooks at once (no restart — the model stays loaded)."""
        if recording["active"] or meeting["active"] or online["active"]:
            _notify(T("Нельзя менять клавиши во время записи — остановите её сначала"))
            return
        global HOTKEY, CONTINUOUS_HOTKEY, HISTORY_KEY, MEETING_HOTKEY, ONLINE_HOTKEY, HELP_HOTKEY
        try:
            keyboard.unhook_all()   # a key pressed in the dialog must not start a recording
        except Exception:
            pass
        try:
            picked = show_hotkey_dialog({"ptt": HOTKEY, "continuous": CONTINUOUS_HOTKEY,
                                         "history": HISTORY_KEY, "meeting": MEETING_HOTKEY,
                                         "online": ONLINE_HOTKEY, "help": HELP_HOTKEY})
            if picked:
                HOTKEY = picked["ptt"]
                CONTINUOUS_HOTKEY = picked["continuous"]
                HISTORY_KEY = picked["history"]
                MEETING_HOTKEY = picked["meeting"]
                ONLINE_HOTKEY = picked["online"]
                HELP_HOTKEY = picked["help"]
                for k in ("ptt", "continuous", "history", "meeting", "online", "help"):
                    _save_ini_setting("hotkeys", k, picked[k])
                log.info(f"Hotkeys changed: {HOTKEY} / {CONTINUOUS_HOTKEY} / {HISTORY_KEY} / "
                         f"{MEETING_HOTKEY} / {ONLINE_HOTKEY} / {HELP_HOTKEY}")
        except Exception:
            log.exception("Hotkey dialog failed")
        register_hotkeys()
        try:
            update_history_menu()   # the header lines name the keys
        except Exception:
            pass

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
            env["VOICEBUTTON_PARENT_PID"] = str(os.getpid())   # H22: child waits for our exit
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

    def _toggle_sound(icon, item):
        """Tray checkbox for the master switch: any beep at all (ini [feedback] sound).
        It used to be a dead label — with sound=false the two toggles below stayed
        greyed and the only way back on was editing the ini."""
        global SOUND_FEEDBACK
        SOUND_FEEDBACK = not SOUND_FEEDBACK
        _save_ini_setting("feedback", "sound", "true" if SOUND_FEEDBACK else "false")
        log.info(f"Sound feedback -> {'on' if SOUND_FEEDBACK else 'off'}")
        try:
            update_history_menu()   # rebuild: the tick and the two sub-toggles refresh
        except Exception:
            pass

    def build_beep_menu():
        items = [
            pystray.MenuItem(T("Общий сигнал"), _toggle_sound,
                             checked=lambda item: SOUND_FEEDBACK),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Сигнал начала записи"), _make_beep_toggle("start"),
                             checked=lambda item: BEEP_START, enabled=lambda item: SOUND_FEEDBACK),
            pystray.MenuItem(T("Сигнал окончания записи"), _make_beep_toggle("stop"),
                             checked=lambda item: BEEP_STOP, enabled=lambda item: SOUND_FEEDBACK),
        ]
        return items

    def build_model_menu():
        """Items for the Model submenu: GPU advice + model picker."""
        vram = get_vram_mb()
        rec, reason = recommend_model(vram)
        items = [
            pystray.MenuItem(T("Текущий: {name}").format(name=f"Whisper {MODEL_SIZE} ({device})"), None, enabled=False),
            pystray.MenuItem(f"GPU: {reason}", None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        for size in ("tiny", "base", "small", "medium", "large-v2", "large-v3"):
            need = VRAM_MIN_GB.get(size, 0)
            ok = vram is None or vram >= need * 1024
            mark = "  ★" if size == rec else ""
            label = f"{size}{mark}  ({need} GB VRAM, ~{MODEL_DOWNLOAD_GB.get(size, '?')} GB download)"
            if not ok:
                label += T(" — не хватает видеопамяти")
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
                 "vb-audio", "cable", "virtual", "vdvad", "steam")

        def _is_line(name):
            ln = name.strip().lower()
            return ln.startswith("линия") or ln.startswith("line ")

        _model = _mic_model  # one matcher for the menu and for ensure_stream()

        def _prio(i):
            try:
                n = sd.query_hostapis(sd.query_devices(i)["hostapi"])["name"]
            except Exception:
                return 99
            return {"Windows WASAPI": 0, "Windows WDM-KS": 1,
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
            infos.append([i, d["name"], _model(d["name"])])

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
            reps.append(lst[0][1])  # best endpoint's name (display + save value)
        reps.sort(key=str.lower)

        items = [pystray.MenuItem(T("Текущий: {name}").format(name=_pretty_mic_name(mic_state["name"])), None, enabled=False)]
        _shown = _pretty_mic_name(mic_state["name"]) if mic_state["name"] != "System default" else ""
        _default_label = T("Системный по умолчанию — {name}").format(name=_shown) if _shown else T("Системный по умолчанию")
        if mic_state["is_default"]:
            items.append(pystray.MenuItem(_default_label + "  " + T("(текущий)"), None, enabled=False))
        else:
            items.append(pystray.MenuItem(T("Системный по умолчанию"), _make_ini_switch("audio", "mic", "")))
        items.append(pystray.Menu.SEPARATOR)
        for name in reps:
            if name == mic_state["name"] and not mic_state["is_default"]:
                items.append(pystray.MenuItem(_pretty_mic_name(name)[:48] + "  " + T("(текущий)"), None, enabled=False))
            else:
                items.append(pystray.MenuItem(_pretty_mic_name(name)[:48],
                                               _make_ini_switch("audio", "mic", _pretty_mic_name(name))))
        return items

    def build_engine_menu():
        """Items for the Engine submenu (switch saves to ini and restarts)."""
        items = [
            pystray.MenuItem(T("Текущий: {name}").format(name=f"{engine.describe()} ({device})"), None, enabled=False),
            pystray.Menu.SEPARATOR,
        ]
        for kind, label in (("gigaam", "GigaAM-v4 (CPU)"),
                            ("whisper", f"Whisper {MODEL_SIZE}")):
            if engine.kind == kind:
                items.append(pystray.MenuItem(label + "  " + T("(текущий)"), None, enabled=False))
            else:
                items.append(pystray.MenuItem(label, _make_ini_switch("model", "engine", kind)))
        return items

    def _make_language_switch(lang):
        def _sw(icon, item):
            global _UI, UI_LANGUAGE
            if UI_LANGUAGE == lang and _UI == lang:
                return
            log.info(f"UI language -> {lang}")
            try:
                _save_ini_setting("ui", "language", lang)
            except Exception as e:
                log.error(f"Config save failed: {e}")
                return
            UI_LANGUAGE = lang
            _UI = lang
            update_history_menu()
        return _sw

    def build_language_menu():
        cur = resolve_ui_language()
        items = []
        for lang, name in (("ru", "Русский"), ("en", "English")):
            if lang == cur:
                items.append(pystray.MenuItem(name + "  " + T("(текущий)"), None, enabled=False))
            else:
                items.append(pystray.MenuItem(name, _make_language_switch(lang)))
        return items

    def build_menu():
        if LITE:
            # just the button: which mic, whether it beeps, the ini, exit
            return pystray.Menu(
                pystray.MenuItem("VoiceButton Lite", None, enabled=False),
                pystray.MenuItem(T("{K} — удерживать: диктовка, {C} — непрерывный").format(
                    K=HOTKEY.upper(), C=CONTINUOUS_HOTKEY.upper()), None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(T("Микрофон"), pystray.Menu(*build_mic_menu())),
                pystray.MenuItem(T("Сигналы"), pystray.Menu(*build_beep_menu())),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(T("Открыть настройки (voicebutton.ini)"), on_open_settings),
                pystray.MenuItem(T("Канал автора"), on_channel),
                pystray.MenuItem(f"VoiceButton Lite {APP_VERSION}", None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(T("Выход"), on_exit),
            )
        items = [
            pystray.MenuItem("VoiceButton", None, enabled=False),
            pystray.MenuItem(T("{K} — удерживать: диктовка, {C} — непрерывный").format(K=HOTKEY.upper(), C=CONTINUOUS_HOTKEY.upper()), None, enabled=False),
            pystray.MenuItem(T("{K} — вставить из истории (последние {N})").format(K=HISTORY_KEY.upper(), N=HISTORY_SIZE), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Справка"), on_help),
        ]
        if history["items"]:
            sub = []
            for pos, txt in enumerate(reversed(history["items"])):
                label = txt if len(txt) <= 50 else txt[:50] + "..."
                sub.append(pystray.MenuItem(label, _make_history_paster(len(history["items"]) - 1 - pos)))
            items.append(pystray.MenuItem(T("История"), pystray.Menu(*sub)))
            items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem(T("Движок"), pystray.Menu(*build_engine_menu())))
        if engine.kind == "whisper":  # Whisper model picker; GigaAM has one model
            items.append(pystray.MenuItem(T("Модель"), pystray.Menu(*build_model_menu())))
        items += [
            pystray.MenuItem(T("Микрофон"), pystray.Menu(*build_mic_menu())),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Распознать файл…"), on_transcribe_file),
            pystray.MenuItem(T("■ Остановить запись") if meeting["active"] else T("Записать встречу"),
                             on_meeting_toggle),
            pystray.MenuItem(T("■ Остановить онлайн-встречу") if online["active"] else T("Записать онлайн-встречу"),
                             on_online_toggle),
            pystray.MenuItem(T("Открыть папку с расшифровками"), on_open_meetings),
            pystray.MenuItem(T("Открыть папку с журналом"), on_open_log),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Сигналы"), pystray.Menu(*build_beep_menu())),
            pystray.MenuItem(T("Запускать с Windows"), on_autostart_toggle,
                             checked=lambda item: autostart_enabled()),
            pystray.MenuItem(T("Язык"), pystray.Menu(*build_language_menu())),
            pystray.MenuItem(T("Горячие клавиши…"), _choose_hotkeys),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Открыть настройки (voicebutton.ini)"), on_open_settings),
            pystray.MenuItem(T("Перезапустить"), lambda icon, item: _restart_app(icon)),
            pystray.MenuItem(T("О программе…"), on_about),
            pystray.MenuItem(T("Канал автора"), on_channel),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Cache: {cache_display}", None, enabled=False),
            pystray.MenuItem(f"Log: {LOG_FILE}", None, enabled=False),
            pystray.MenuItem(f"VoiceButton {APP_VERSION}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(T("Выход"), on_exit),
        ]
        return pystray.Menu(*items)

    def update_history_menu():
        if icon_ref["icon"]:
            try:
                icon_ref["icon"].menu = build_menu()
            except Exception as e:
                log.warning(f"History menu update failed: {e}")

    tooltip = f"VoiceButton — {T('Готов')}"
    if engine.kind == "gigaam":
        tooltip = f"VoiceButton — {engine.describe()} (CPU)"
    elif cpu_nag:
        tooltip = f"VoiceButton — {T('Режим CPU (нет GPU)')}"

    if dump_menu:
        _write_menu_dump(build_menu())
        if getattr(sys, "frozen", False):
            # A hard exit on purpose (frozen builds only): the dump is already on disk, and
            # the Whisper build's CUDA/ctranslate2 teardown after a plain `return` took
            # ~10 s and ended with exit code 9 (22.12.2026). From source main() must return
            # normally — the unit test calls it in-process.
            try:
                sys.stdout.flush()
            except Exception:
                pass
            os._exit(0)
        return

    icon = pystray.Icon(
        "VoiceButton",
        mic_icon(False),
        tooltip,
        menu=build_menu(),
    )
    icon_ref["icon"] = icon

    def _startup_notice(icon):
        # pystray: with a custom setup callback the icon is never shown unless we set
        # visible ourselves (the default setup does only that). Without this line the
        # tray icon is missing everywhere and notify() is a silent no-op — shipped in
        # v1.7.1/v1.7.2.
        icon.visible = True
        # R2: Windows 11 hides new tray icons in the overflow — without this balloon
        # a first-time user thinks nothing started
        try:
            ok = icon.notify(
                T("VoiceButton запущен — значок в области уведомлений (возможно, в скрытых). "
                  "Зажмите {K} и говорите.").format(K=HOTKEY.upper()),
                "VoiceButton")
            log.info(f"Startup notice shown: {ok}")
        except Exception as e:
            log.warning(f"Startup notice failed: {e}")

    icon.run(setup=_startup_notice)  # blocks — main loop


if __name__ == "__main__":
    if LITE and ("--transcribe" in sys.argv or "--loopback" in sys.argv):
        # the Lite bundle has neither the mp3 decoder (F1) nor the loopback library (F2)
        print("VoiceButton Lite: --transcribe / --loopback are not part of this build")
        sys.exit(2)
    if "--selftest" in sys.argv:
        args = sys.argv[1:]

        def _opt(flag):
            i = args.index(flag) if flag in args else -1
            return args[i + 1] if 0 <= i < len(args) - 1 else None

        valued = {i + d for f in ("--engine", "--device") if f in args
                  for i, d in ((args.index(f), 0), (args.index(f), 1))}
        wavs = [a for i, a in enumerate(args) if not a.startswith("--") and i not in valued]
        sys.exit(run_selftest(wavs, engine_override=_opt("--engine"),
                              device_override=_opt("--device"), loopback="--loopback" in args))
    if "--transcribe" in sys.argv:
        _args = sys.argv[1:]
        _out = None
        if "--out" in _args:
            _i = _args.index("--out")
            _out = _args[_i + 1]
            del _args[_i:_i + 2]
        _files = [a for a in _args if not a.startswith("--")]
        if not _files:
            print("Usage: voicebutton.exe --transcribe <file...> [--out <file|folder>]")
            sys.exit(2)
        _eng, _dev = _build_engine()
        _eng.warmup()
        _ok = True
        for _f in _files:
            _p = Path(_f)
            try:
                _audio, _sr = load_audio(_p)
                _res = transcribe_long(_audio, _sr, _eng)
            except Exception as _e:
                print(f"{_p}: ERROR {_e}")
                _ok = False
                continue
            if _out:
                if len(_files) > 1:
                    _odir = Path(_out)
                    _odir.mkdir(parents=True, exist_ok=True)
                    _target = _odir / _p.name
                else:
                    _target = Path(_out)
            else:
                _target = _p.with_suffix(".txt")
            if _target.suffix.lower() != ".txt":
                _target = _target.with_suffix(".txt")
            if _target.resolve() == _p.resolve():
                _target = _target.with_name(_target.stem + "-transcript.txt")
            _target = _free_output_path(_target)
            _write_text_atomic(_target, _res["text"])
            _js = _target.with_suffix(".json")
            _write_text_atomic(_js, json.dumps({"file": str(_p), "text": _res["text"],
                                                "segments": _res["segments"]},
                                               ensure_ascii=False, indent=1))
            print(f"{_p} -> {_target} ({len(_res['text'])} chars, {len(_res['segments'])} segments)")
        sys.exit(0 if _ok else 1)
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
                T("VoiceButton не запустился:\n\n{err}\n\nПолный лог:\n{log}").format(err=_fatal, log=LOG_FILE),
                T("VoiceButton — ошибка"),
                0x10,
            )
        except Exception:
            pass
        raise
