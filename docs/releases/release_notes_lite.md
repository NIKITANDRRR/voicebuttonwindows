# VoiceButton Lite — просто кнопка (v1.7.3)

Стабильный релиз. Автопроверка сборки пройдена во всём, кроме живой проверки клавиш (см. «Что
проверено»).

## Что нового в v1.7.3

- **Возвращён значок в трее.** В v1.7.1 и v1.7.2 значок программы не появлялся в области
  уведомлений (и под стрелкой «^» тоже) — клавиши F9/F10 работали, но меню было недоступно.
  Исправлено; добавлен тест, который не даст этому вернуться. Если у вас v1.7.1 или v1.7.2 —
  скачайте эту версию и замените файл, настройки подхватятся сами.

## Первый запуск

- SmartScreen может показать «Windows защитила ваш компьютер» — **«Подробнее» → «Выполнить в любом
  случае»** (программа не подписана платным сертификатом, исходники открыты).
- Значок — в области уведомлений, в Windows 11 возможно под стрелкой «^»; при запуске программа
  показывает подсказку.
- Первый запуск скачивает модель (~260 МБ) один раз.
- Если микрофон «не работает» — «Параметры → Конфиденциальность → Микрофон → доступ классическим
  приложениям»; при запрете программа сама подскажет это в трее.
- Клавиши F9/F10 могут быть заняты другой программой (IDE). Переназначение — `voicebutton.ini`
  рядом с программой, секция `[hotkeys]` (`ptt`, `continuous`).

## Что это

Лёгкая сборка VoiceButton: только диктовка по нажатию клавиши. Зажмите F9, говорите, отпустите —
текст вставляется в активное окно. F10 — непрерывный режим (пишет до повторного нажатия). Всё.

Чего здесь нет — и не будет: распознавание файлов, запись встреч и онлайн-встреч, история
диктовок, окно справки, переназначение клавиш, выбор движка и модели, переключение языка.
Для этого есть полная сборка `voicebutton-cpu.exe`.

## Что внутри

- Тот же движок GigaAM-v4 (русский + английский, пунктуация), та же точность, тот же детектор
  речи, та же вставка с языковой меткой для Word/Outlook — без красных подчёркиваний.
- Микрофон берётся в общем режиме (WASAPI): другие приложения продолжают его слышать, пока вы
  диктуете. Язык интерфейса — по языку Windows. Подсказка при запуске и внятное сообщение, если
  Windows запрещает доступ к микрофону.
- Меню трея: «Микрофон», «Сигналы» (общий переключатель — галочка; от него зависят сигнал начала
  и сигнал окончания записи), «Открыть настройки», «Канал автора», «Выход». Язык интерфейса — по языку Windows
  (русский / английский); настройки — в `voicebutton.ini` рядом с программой.
- 57 МБ вместо 108: из сборки выкинуты Whisper, декодер mp3 и библиотека записи онлайн-встреч —
  для кнопки они не нужны. Первый запуск скачивает модель (~260 МБ) один раз.

## Что проверено

- Автопроверка сборки: 32 юнит-теста; стенд выбора микрофона 21/21 миров; сборка из того же коммита,
  что и полная версия; `verify_bundle`
  — Whisper, PyAV, библиотека loopback и CUDA в сборке ОТСУТСТВУЮТ (это проверяется, а не
  предполагается).
- `--selftest`: GigaAM-v4, известная запись распознана. `--transcribe` / `--loopback` в Lite
  отказываются с понятным сообщением — этих функций здесь нет.
- `--menu-dump`: дерево трея совпадает с контрактом — только кнопка, ничего из полной версии.
- Запуск программы: модель загружается, состояние «готово» достигнуто, ошибок в журнале нет. Живое
  нажатие F9 автоматически не проверялось (нужен разблокированный экран) — см. заметки полной версии.

## Скачать

`voicebutton-lite.exe` — 57 МБ. Любой 64-разрядный Windows, видеокарта не нужна, права
администратора не нужны.

Программа «как есть», без гарантий; ответственность за использование несёт только пользователь.

---

# VoiceButton Lite — just the button (v1.7.3)

A stable release. The automated build check passed everything except the live hotkey check (see
"Verified").

## New in v1.7.3

- **The tray icon is back.** In v1.7.1 and v1.7.2 the program's icon never appeared in the
  notification area (not under the "^" overflow either) — the F9/F10 hotkeys worked, but the
  menu was unreachable. Fixed; a regression test now guards it. If you run v1.7.1 or v1.7.2,
  download this version and replace the file — your settings are picked up as they are.

## First run

- SmartScreen may say "Windows protected your PC" — **More info → Run anyway** (the app is not
  signed with a paid certificate, the source is open).
- The icon lives in the notification area, on Windows 11 possibly under the "^" overflow; the app
  shows a notice on startup.
- The first run downloads the model (~260 MB) once.
- If the microphone "does not work" — Settings → Privacy → Microphone → let desktop apps access it;
  when access is denied the app says so in the tray.
- F9/F10 may be taken by another app (IDEs). Remap in `voicebutton.ini` next to the app, `[hotkeys]`
  (`ptt`, `continuous`).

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
- The microphone is opened in shared mode (WASAPI): other apps keep hearing it while you dictate.
  Interface language follows Windows. A startup notice, and a clear message when Windows denies
  microphone access.
- Tray menu: «Microphone», «Beeps» (the master switch is a checkbox; the recording-start and
  recording-stop beeps follow it), «Open settings», «Author's channel», «Exit». The interface language follows Windows
  (Russian / English); settings live in `voicebutton.ini` next to the app.
- 57 MB instead of 108: Whisper, the mp3 decoder and the online-meeting loopback library are left
  out — a button does not need them. The first run downloads the model (~260 MB) once.

## Verified

- Automated build check: 32 unit tests; the microphone-selection harness 21/21 worlds; built from the
  same commit as the full version; `verify_bundle`
  — Whisper, PyAV, the loopback library and CUDA are ABSENT from the bundle (asserted, not assumed).
- `--selftest`: GigaAM-v4, the known recording is recognized. `--transcribe` / `--loopback` refuse
  with a clear message — those features are not part of Lite.
- `--menu-dump`: the tray tree matches the contract — just the button, nothing of the full version.
- Start-up: the model loads, "Ready" is reached, no errors in the log. A live F9 press was not checked
  automatically (it needs an unlocked screen) — see the full version's notes.

## Download

`voicebutton-lite.exe` — 57 MB. Any 64-bit Windows, no GPU needed, no administrator rights.

The software is provided "as is", without warranty; only the user is responsible for its use.
