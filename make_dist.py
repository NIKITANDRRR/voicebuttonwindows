r"""Assemble the end-user delivery package (no sources, models included).

Usage:
    python make_dist.py [target] [--zip]

Layout produced:
    <target>\
        voicebutton.exe, voicebutton.ini (engine=auto), README.txt, LICENSE
        Запустить от администратора.cmd, Диагностика.cmd
        bin\        whisper-server.exe + ggml/vulkan DLLs; bin\cuda\ for optional CUDA DLLs
        models\     ggml-large-v3-turbo-q5_0, ggml-medium-q5_0, ggml-small-q5_0,
                    ggml-silero (VAD), faster-whisper-small (CUDA/CPU fallback)
"""
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
BUILD = SRC / "bin"
TARGET = Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else Path(r"C:\Work\VoiceButton-dist")
ZIP = "--zip" in sys.argv

def app_version_line():
    """'1.2.0 (2026-12-04 18:36)' — читается из voicebutton.py, чтобы VERSION.txt
    в папке поставки всегда совпадал с exe."""
    import re
    src = (SRC / "voicebutton.py").read_text(encoding="utf-8")
    ver = re.search(r'APP_VERSION = "([^"]+)"', src)
    build = re.search(r'APP_BUILD = "([^"]+)"', src)
    if not ver:
        return "unknown"
    return ver.group(1) + (" (" + build.group(1) + ")" if build else "")


def bin_files():
    """All engine binaries, including every runtime-dispatched CPU variant."""
    if not BUILD.exists():
        return []
    return sorted([p.name for p in BUILD.iterdir()
                   if p.is_file() and p.suffix.lower() in (".exe", ".dll")])
MODELS_GGML = ["ggml-large-v3-turbo-q5_0.bin", "ggml-medium-q5_0.bin",
               "ggml-small-q5_1.bin", "ggml-silero-v6.2.0.bin"]
MODELS_FW = ["faster-whisper-small"]

INI = r"""; VoiceButton — настройки. Всё то же можно менять из меню в трее.

[model]
; auto = по железу: NVIDIA + faster-whisper → CUDA; GPU с Vulkan → whisper.cpp/Vulkan;
;        без GPU → процессор. Модель подбирается под железо, менять — в трее («Модель»).
; engine = auto | gigaam | vulkan | cuda | fw
; gigaam = GigaAM v4 (ONNX, CPU): русский со знаками, папка models/gigaam-v4
engine = auto
size = auto
file =
port = 8179
device = auto
compute = auto
threads = 0
beam = 5
language = ru

[audio]
; пусто = системный микрофон; можно выбрать в трее
mic =
; auto = эксклюзивный WASAPI/WDM-KS, если обычный захват заблокирован политикой
mode = auto

[hotkeys]
ptt = f9
continuous = f10
history = f8
; 4-я клавиша: запись транскрибации в файл (transcribations/transc_HHMMSS_DDMMYYYY.tsc)
file = f11
history_size = 10

[feedback]
sound = true
overlay = true

[paste]
; язык, которым помечается вставленный текст (CF_LOCALE): auto | off | ru | en …
; без этого Outlook/Word могут подчёркивать русский текст как английский
locale = auto
; auto = HTML-фрагмент (язык + нулевая разрядка) вместе с текстом, text = только текст
format = auto

[prompt]
initial_prompt =
terms = Метраникс, Метран, ПГ Метран, КМ, ЧЗ, ТФВС, САКВ, САК, ФИО, артикул
"""

README = r"""VoiceButton — голосовой ввод (push-to-talk) для Windows
=======================================================

Держите F9 и говорите — после отпускания текст вставится в активное окно.
F10 — непрерывный режим (нажать/нажать), F8 — вставить из истории.

Запуск
------
1. Распакуйте папку целиком (exe + bin + models) — ничего отдельно ставить не нужно.
2. Запустите «Запустить от администратора.cmd» (или правой кнопкой по voicebutton.exe →
   «Запуск от имени администратора»): без этого клавиатурный хук не достанет до окон,
   запущенных от администратора.
3. В трее появится зелёный значок микрофона. Меню: Модель, Микрофон, звук, лог, выход.

Что внутри
----------
bin\      движок whisper.cpp (Vulkan): whisper-server.exe + ggml*.dll
          bin\cuda\ — сюда можно положить DLL CUDA, если нужен именно CUDA-движок
models\   модели распознавания:
          ggml-large-v3-turbo-q5_0.bin  — для дискретной GPU от 6 ГБ или мощной встроенной
          ggml-medium-q5_0.bin          — для средней GPU
          ggml-small-q5_0.bin           — для слабой GPU / ноутбука
          ggml-silero-v6.2.0.bin        — детектор речи (VAD)
          faster-whisper-small\       — модель для NVIDIA (CUDA) и для процессора

Выбор модели
------------
При первом запуске показывается окно с характеристиками компьютера и рекомендованной
моделью; позже — трей → «Модель». Движок выбирается автоматически: NVIDIA с CUDA —
faster-whisper/CUDA, AMD или Intel — whisper.cpp/Vulkan, без GPU — процессор.

Если что-то не работает
-----------------------
Запустите «Диагностика.cmd» — она соберёт probe-result.txt и откроет его.
Лог: %TEMP%\voicebutton.log (в трее — «Открыть лог»).

Тишина в микрофоне: проверьте, не заблокирован ли захват звука политикой безопасности
(Kaspersky Device Control и подобные) и не нажата ли кнопка mute на гарнитуре.
"""

CUDA_README = r"""Сюда можно положить DLL CUDA, если нужен именно CUDA-движок (faster-whisper).
Нужны три файла:
  cublas64_12.dll
  cublasLt64_12.dll
  cudart64_12.dll

Их дают пакеты pip nvidia-cublas-cu12 и nvidia-cuda-runtime-cu12
(файлы лежат в site-packages\nvidia\cublas\bin и nvidia\cuda_runtime\bin).
Без них на NVIDIA автоматически используется Vulkan — видеокарта всё равно работает.
"""

RUN_AS_ADMIN_CMD = r"""@echo off
rem Запуск VoiceButton с правами администратора (нужно для клавиатурного хука)
powershell -NoProfile -Command "Start-Process -FilePath '%~dp0voicebutton.exe' -Verb RunAs"
"""

DIAG_CMD = r"""@echo off
rem Собирает probe-result.txt рядом с exe и открывает его
cd /d "%~dp0"
voicebutton.exe --probe
timeout /t 3 >nul
if exist probe-result.txt start "" notepad probe-result.txt
"""


def write_text(path, text, crlf=False):
    if crlf:
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    Path(path).write_text(text, encoding="utf-8", newline="")


def main():
    build_dir = SRC / "dist" / "voicebutton"            # onedir: voicebutton.exe + _internal
    exe = build_dir / "voicebutton.exe"
    if not exe.exists():
        raise SystemExit(f"нет {exe} — сначала python -m PyInstaller voicebutton.spec --noconfirm")

    TARGET.mkdir(parents=True, exist_ok=True)
    (TARGET / "bin").mkdir(exist_ok=True)
    (TARGET / "models").mkdir(exist_ok=True)

    shutil.copy2(exe, TARGET / "voicebutton.exe")
    if (build_dir / "_internal").is_dir():
        dst_int = TARGET / "_internal"
        if dst_int.exists():
            shutil.rmtree(dst_int)
        shutil.copytree(build_dir / "_internal", dst_int)
    print(f"exe    {exe.stat().st_size / 1e6:.1f} MB (+ _internal)")

    for name in bin_files():
        p = BUILD / name
        if not p.exists():
            print(f"  ! нет {name}")
            continue
        shutil.copy2(p, TARGET / "bin" / name)
    print(f"bin    {len(bin_files())} files")

    total = 0
    for name in MODELS_GGML:
        p = SRC / "models" / name
        if not p.exists():
            print(f"  ! нет модели {name}")
            continue
        shutil.copy2(p, TARGET / "models" / name)
        total += p.stat().st_size
        print(f"model  {name:<32} {p.stat().st_size / 1e6:7.1f} MB")
    for name in MODELS_FW:
        src = SRC / "models" / name
        dst = TARGET / "models" / name
        if not src.exists():
            print(f"  ! нет модели {name}")
            continue
        dst.mkdir(exist_ok=True)
        for f in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
            if (src / f).exists():
                shutil.copy2(src / f, dst / f)
        sz = sum(p.stat().st_size for p in dst.iterdir())
        total += sz
        print(f"model  {name:<32} {sz / 1e6:7.1f} MB")

    gdir = SRC / "models" / "gigaam-v4"
    if gdir.exists():
        dst = TARGET / "models" / "gigaam-v4"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(gdir, dst)
        sz = sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())
        total += sz
        print(f"model  {'gigaam-v4/':<32} {sz / 1e6:7.1f} MB")

    (TARGET / "bin" / "cuda").mkdir(exist_ok=True)
    write_text(TARGET / "bin" / "cuda" / "README.txt", CUDA_README, crlf=True)
    write_text(TARGET / "VERSION.txt", app_version_line() + "\n", crlf=True)
    write_text(TARGET / "voicebutton.ini", INI)
    write_text(TARGET / "README.txt", README, crlf=True)
    write_text(TARGET / "Запустить от администратора.cmd", RUN_AS_ADMIN_CMD, crlf=True)
    write_text(TARGET / "Диагностика.cmd", DIAG_CMD, crlf=True)

    lic = SRC / "LICENSE"
    if lic.exists():
        shutil.copy2(lic, TARGET / "LICENSE")

    print(f"\nитого моделей: {total / 1e9:.2f} GB")
    print(f"пакет: {TARGET}")

    if ZIP:
        archive = TARGET.with_suffix(".zip")
        if archive.exists():
            archive.unlink()
        print(f"zip -> {archive} (может занять несколько минут)")
        subprocess.run([r"C:\Program Files\7-Zip\7z.exe", "a", "-tzip", "-mx1", str(archive), "."],
                       cwd=str(TARGET), check=True, stdout=subprocess.DEVNULL)
        print(f"zip size: {archive.stat().st_size / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
