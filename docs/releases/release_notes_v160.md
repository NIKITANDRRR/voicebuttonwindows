## Что нового

**`voicebutton-cpu.exe` — основная сборка, для любого компьютера.** Внутри модель GigaAM-v4 (русский и английский, знаки препинания встроены): работает на обычном процессоре без видеокарты и быстрее, чем Whisper medium даже на видеокарте. 100 МБ скачать, ~255 МБ модели при первом запуске. В трее её можно переключить на Whisper (Engine).

**`voicebutton-medium.exe` — для владельцев NVIDIA, которым нужен Whisper.** Whisper medium на CUDA, любые языки, 790 МБ (внутри библиотеки CUDA). Сборка `voicebutton-large.exe` больше не выпускается: на русском GigaAM-v4 не уступает ей, а ждёт в десятки раз меньше.

### Что изменилось с v1.5.0

Обе сборки в этом релизе собраны из одного исходника; в v1.5.0 перечисленных ниже исправлений ещё не было.

- **Микрофоны.** Устройство ищется по всем способам подключения (WDM-KS, WASAPI, DirectSound, MME) с приоритетом на рабочий; системный микрофон берётся без угадывания имени; между диктовками микрофон освобождается, чтобы не мешать другим программам; в трее одна строка на физический микрофон. Исправлены падение при переключении микрофона и выбор Jabra.
- **Вставка текста.** Распознавание и Ctrl+V вынесены из потока клавиатурного перехватчика: текст доходит до окна всегда, клавиатура не замирает, пока модель считает.
- **Загрузка модели** идёт с окном прогресса, докачкой после обрыва и контролем зависания.
- **Перезапуск из трея** (смена движка или модели) у замороженного exe больше не падает.
- **Если программа не смогла запуститься**, показывается окно с причиной и путём к логу.
- **Отдельные переключатели** сигналов начала и окончания записи (`beep_start`, `beep_stop` в ini).

### Что проверить после установки

Нажмите F9, скажите фразу, отпустите — текст должен появиться в окне курсора. Если нет — лог `%TEMP%\voicebutton.log`.

## What's new

**`voicebutton-cpu.exe` — the main build, for any computer.** It runs the GigaAM-v4 model (Russian + English, punctuation built in): works on an ordinary processor without a graphics card and is faster than Whisper medium even on a GPU. 100 MB download, ~255 MB model on first run. The tray **Engine** menu switches it to Whisper.

**`voicebutton-medium.exe` — for NVIDIA owners who want Whisper.** Whisper medium on CUDA, any language, 790 MB (CUDA libraries inside). The `voicebutton-large.exe` build is no longer released: in Russian, GigaAM-v4 matches it while waiting tens of times less.

### Changes since v1.5.0

Both builds in this release come from the same source; v1.5.0 did not have the fixes below.

- **Microphones.** The device is looked up across every connection method (WDM-KS, WASAPI, DirectSound, MME) with the working one first; the system microphone is taken without guessing its name; the microphone is released between dictations so it does not block other programs; the tray shows one line per physical microphone. Fixed: the crash when switching the microphone and the Jabra not being selected.
- **Pasting.** Recognition and Ctrl+V are moved off the keyboard hook thread: the text always reaches the window, and the keyboard does not freeze while the model is running.
- **Model download** runs with a progress window, resumes after an interruption and detects a stall.
- **Restart from the tray** (engine or model change) no longer crashes the frozen exe.
- **If the program could not start**, a window shows the reason and the path to the log.
- **Separate switches** for the start and stop signals (`beep_start`, `beep_stop` in the ini).

### What to check after installing

Press F9, say a phrase, release — the text should appear at the cursor. If it does not, see the log `%TEMP%\voicebutton.log`.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК | CPU edition | no NVIDIA card needed |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ видеопамяти и больше | GPU edition | NVIDIA, 6 GB+ VRAM |

Запуск от имени администратора (нужно для перехвата клавиш). Hold F9, speak, release. Run as Administrator.
