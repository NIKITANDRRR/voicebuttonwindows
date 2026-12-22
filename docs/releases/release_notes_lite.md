# VoiceButton Lite — просто кнопка (v1.7.0 beta 5)

## Что это

Лёгкая сборка VoiceButton: только диктовка по нажатию клавиши. Зажмите F9, говорите, отпустите —
текст вставляется в активное окно. F10 — непрерывный режим (пишет до повторного нажатия). Всё.

Чего здесь нет — и не будет: распознавание файлов, запись встреч и онлайн-встреч, история
диктовок, окно справки, переназначение клавиш, выбор движка и модели, переключение языка.
Для этого есть полная сборка `voicebutton-cpu.exe`.

## Что внутри

- Тот же движок GigaAM-v4 (русский + английский, пунктуация), та же точность, тот же детектор
  речи, та же вставка с языковой меткой для Word/Outlook — без красных подчёркиваний.
- Меню трея: «Микрофон», «Сигналы», «Открыть настройки», «Выход». Язык интерфейса — по языку
  Windows (русский / английский); настройки — в `voicebutton.ini` рядом с программой.
- 57 МБ вместо 108: из сборки выкинуты Whisper, декодер mp3 и библиотека записи онлайн-встреч —
  для кнопки они не нужны. Первый запуск скачивает модель (~260 МБ) один раз.

## Что проверено

- 26 юнит-тестов. `verify_bundle` — Whisper, PyAV, библиотека loopback и CUDA в сборке
  ОТСУТСТВУЮТ (это проверяется, а не предполагается).
- `--selftest`: GigaAM-v4, ok. `--transcribe` / `--loopback` в Lite отказываются с понятным
  сообщением — этих функций здесь нет.
- Живой запуск: значок в трее, модель загружается, F9 / F10 работают, ошибок в журнале нет.

## Скачать

`voicebutton-lite.exe` — 57 МБ. Любой 64-разрядный Windows, видеокарта не нужна, права
администратора не нужны.

Программа «как есть», без гарантий; ответственность за использование несёт только пользователь.

---

# VoiceButton Lite — just the button (v1.7.0 beta 5)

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
- Tray menu: «Microphone», «Beeps», «Open settings», «Exit». The interface language follows
  Windows (Russian / English); settings live in `voicebutton.ini` next to the app.
- 57 MB instead of 108: Whisper, the mp3 decoder and the online-meeting loopback library are left
  out — a button does not need them. The first run downloads the model (~260 MB) once.

## Verified

- 26 unit tests. `verify_bundle` — Whisper, PyAV, the loopback library and CUDA are ABSENT from
  the bundle (asserted, not assumed).
- `--selftest`: GigaAM-v4, ok. `--transcribe` / `--loopback` refuse with a clear message — those
  features are not part of Lite.
- Live start: tray icon up, model loads, F9 / F10 work, no errors in the log.

## Download

`voicebutton-lite.exe` — 57 MB. Any 64-bit Windows, no GPU needed, no administrator rights.

The software is provided "as is", without warranty; only the user is responsible for its use.
