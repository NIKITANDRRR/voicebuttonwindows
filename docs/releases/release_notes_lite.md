# VoiceButton Lite — просто кнопка (v1.7.0)

Стабильный релиз. Вышел только после зелёного релиз-гейта — автоматической проверки сборки
(`docs/releases/RELEASE_PROCESS.md`).

## Что это

Лёгкая сборка VoiceButton: только диктовка по нажатию клавиши. Зажмите F9, говорите, отпустите —
текст вставляется в активное окно. F10 — непрерывный режим (пишет до повторного нажатия). Всё.

Чего здесь нет — и не будет: распознавание файлов, запись встреч и онлайн-встреч, история
диктовок, окно справки, переназначение клавиш, выбор движка и модели, переключение языка.
Для этого есть полная сборка `voicebutton-cpu.exe`.

## Что внутри

- Тот же движок GigaAM-v4 (русский + английский, пунктуация), та же точность, тот же детектор
  речи, та же вставка с языковой меткой для Word/Outlook — без красных подчёркиваний.
- Меню трея: «Микрофон», «Сигналы» (общий переключатель — галочка; от него зависят сигнал начала
  и сигнал окончания записи), «Открыть настройки», «Выход». Язык интерфейса — по языку Windows
  (русский / английский); настройки — в `voicebutton.ini` рядом с программой.
- 57 МБ вместо 108: из сборки выкинуты Whisper, декодер mp3 и библиотека записи онлайн-встреч —
  для кнопки они не нужны. Первый запуск скачивает модель (~260 МБ) один раз.

## Что проверено

- Релиз-гейт зелёный: 28 юнит-тестов; сборка из того же коммита, что и полная версия; `verify_bundle`
  — Whisper, PyAV, библиотека loopback и CUDA в сборке ОТСУТСТВУЮТ (это проверяется, а не
  предполагается).
- `--selftest`: GigaAM-v4, известная запись распознана. `--transcribe` / `--loopback` в Lite
  отказываются с понятным сообщением — этих функций здесь нет.
- `--menu-dump`: дерево трея совпадает с контрактом — только кнопка, ничего из полной версии.
- Живой запуск: значок в трее, модель загружается, реальное нажатие F9 замечено хуком, ошибок в
  журнале нет.

## Скачать

`voicebutton-lite.exe` — 57 МБ. Любой 64-разрядный Windows, видеокарта не нужна, права
администратора не нужны.

Программа «как есть», без гарантий; ответственность за использование несёт только пользователь.

---

# VoiceButton Lite — just the button (v1.7.0)

A stable release. Published only after a green release gate — an automated check of the build
(`docs/releases/RELEASE_PROCESS.md`).

## What it is

A lightweight VoiceButton build: push-to-talk dictation only. Hold F9, speak, release — the text
is pasted into the active window. F10 toggles continuous mode (records until pressed again). That
is all.

What is NOT here — and will not be: file transcription, meeting and online-meeting recording,
dictation history, the Help window, hotkey remapping, engine/model choice, interface language
switching. For that there is the full build `voicebutton-cpu.exe`.

## What is inside

- The same GigaAM-v4 engine (Russian + English, punctuation), the same accuracy, the same speech
  detector, the same paste with a locale tag for Word/Outlook — no red squiggles.
- Tray menu: «Microphone», «Beeps» (the master switch is a checkbox; the recording-start and
  recording-stop beeps follow it), «Open settings», «Exit». The interface language follows Windows
  (Russian / English); settings live in `voicebutton.ini` next to the app.
- 57 MB instead of 108: Whisper, the mp3 decoder and the online-meeting loopback library are left
  out — a button does not need them. The first run downloads the model (~260 MB) once.

## Verified

- Green release gate: 28 unit tests; built from the same commit as the full version; `verify_bundle`
  — Whisper, PyAV, the loopback library and CUDA are ABSENT from the bundle (asserted, not assumed).
- `--selftest`: GigaAM-v4, the known recording is recognized. `--transcribe` / `--loopback` refuse
  with a clear message — those features are not part of Lite.
- `--menu-dump`: the tray tree matches the contract — just the button, nothing of the full version.
- Live start: tray icon up, model loads, a real F9 press is seen by the hook, no errors in the log.

## Download

`voicebutton-lite.exe` — 57 MB. Any 64-bit Windows, no GPU needed, no administrator rights.

The software is provided "as is", without warranty; only the user is responsible for its use.
