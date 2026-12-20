r"""Разложить собранный VoiceButton (dist\voicebutton — папка) в рабочую/целевую папку.

Копирует voicebutton.exe и _internal\ (onedir-сборка PyInstaller), пишет
VERSION.txt.  bin\ и models\ рядом с exe — настоящие, их не трогаем.

    python deploy.py                      → корень проекта (там лежат bin\ и models\)
    python deploy.py H:\VoiceButton_new   → папка, из которой запускает пользователь
"""
import re
import shutil
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
BUILD_DIR = SRC / "dist" / "voicebutton"        # результат pyinstaller (onedir)
DST = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC

INI = """\
; VoiceButton — настройки (правятся и из меню в трее).

[model]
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
; подстрока имени микрофона; пусто = системный по умолчанию
mic =
; auto = эксклюзивный WASAPI/WDM-KS, если обычный захват заблокирован политикой
mode = auto
; сколько секунд держать поток открытым после записи (0 = закрывать сразу).
; Для Bluetooth-гарнитуры (Hands-Free) 15–30 убирает переключение профиля на каждое F9
keep_open = 0

[hotkeys]
ptt = f9
continuous = f10
history = f8
file = f11
history_size = 10

[feedback]
sound = true
overlay = true

[paste]
locale = auto
format = auto
"""


def app_version_line():
    """'1.2.1 (2026-12-20 14:40)' — читается из voicebutton.py, чтобы VERSION.txt
    в папке поставки всегда совпадал с exe."""
    src = (SRC / "voicebutton.py").read_text(encoding="utf-8")
    ver = re.search(r'APP_VERSION = "([^"]+)"', src)
    build = re.search(r'APP_BUILD = "([^"]+)"', src)
    if not ver:
        return "unknown"
    return ver.group(1) + (" (" + build.group(1) + ")" if build else "")


def copy_payload():
    exe = BUILD_DIR / "voicebutton.exe"
    if not exe.exists():
        raise SystemExit(f"нет {exe} — сначала соберите: python -m PyInstaller voicebutton.spec --noconfirm")
    DST.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, DST / "voicebutton.exe")
    print(f"exe  -> {DST / 'voicebutton.exe'} ({exe.stat().st_size / 1e6:.1f} MB)")

    src_int, dst_int = BUILD_DIR / "_internal", DST / "_internal"
    if src_int.is_dir():
        if dst_int.exists():
            shutil.rmtree(dst_int)
        shutil.copytree(src_int, dst_int)
        n = sum(1 for p in dst_int.rglob("*") if p.is_file())
        size = sum(p.stat().st_size for p in dst_int.rglob("*") if p.is_file())
        print(f"_internal -> {dst_int} ({n} файлов, {size / 1e6:.0f} MB)")
    else:
        print(f"! нет {src_int} — сборка не onedir?")


def main():
    copy_payload()
    same_tree = DST.resolve() == SRC.resolve()
    (DST / "VERSION.txt").write_text(app_version_line() + "\n", encoding="utf-8")
    print(f"version -> {app_version_line()}")

    if same_tree:
        print("bin  -> используется bin\\ проекта")
        print("models -> используется models\\ проекта")
    else:
        for sub in ("bin", "models"):
            if not (DST / sub).is_dir():
                print(f"! в {DST} нет {sub}\\")

    ini = DST / "voicebutton.ini"
    if not ini.exists():
        ini.write_text(INI, encoding="utf-8")
        print(f"ini  -> {ini} (создан)")
    else:
        print(f"ini  -> {ini} (существует, не тронут)")


if __name__ == "__main__":
    main()
