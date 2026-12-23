# VoiceButton v1.7.4

Стабильный релиз. Вышел только после зелёного релиз-гейта (`docs/releases/RELEASE_PROCESS.md`).
Исправляет одно падение в v1.7.3 (и в v1.7.1–v1.7.2 с записью встреч): программа исчезала после
остановки записи встречи и при распознавании файла встречи. Всё остальное — как в v1.7.3.

## Что исправлено

- **Вылет при записи встречи.** Нажать «Записать встречу», остановить запись — программа могла
  молча закрыться (значок пропадал, меню недоступно). Файл записи при этом оставался на диске,
  расшифровка не делалась.
- **Вылет при распознавании файла.** Пункт меню «Распознать файл…» по файлу встречи (wav длиной
  в час и больше) — программа могла закрыться без сообщения.
- **Причина.** Окна программы (прогресс записи, «Распознать файл…», «О программе», «Справка»,
  диалоги) строятся на Tcl/Tk, который не потокобезопасен. После закрытия окна его
  Tcl-интерпретатор оставался в цикле ссылок, и когда сборщик мусора Python освобождал его в
  другом потоке, Tcl аварийно завершал процесс (`Tcl_AsyncDelete: async handler deleted by the
  wrong thread`, ошибка CPython gh-83274). Поэтому падало не каждый раз: при одной записи всё
  проходило, при следующей — нет. Диск, драйверы, модель и микрофон здесь ни при чём.
- **Исправление.** Все функции, создающие своё окно Tk, обёрнуты: сразу после закрытия окна, в
  том же потоке, освобождается его Tcl-интерпретатор.
- Добавлены два юнит-теста: один следит, чтобы все Tk-окна были обёрнуты, второй проверяет саму
  сборку мусора.

## Что проверено

- 34 юнит-теста — PASS.
- Падение воспроизведено отдельным скриптом: Tk-окно с прогресс-баром в отдельном потоке →
  закрытие → сборка мусора в главном потоке → `Tcl_AsyncDelete ... wrong thread` (код 3).
  С обёрткой тот же сценарий проходит без падения.
- Релиз-гейт на всех трёх сборках: состав бандла, распознавание известной записи замороженным
  exe, точное дерево меню, живой запуск с реальным нажатием F9.

## Первый запуск

- **Windows SmartScreen** может показать «Windows защитила ваш компьютер»: программа не подписана
  сертификатом (это платно), но исходники открыты. Нажмите **«Подробнее» → «Выполнить в любом
  случае»**.
- **Значок может быть в скрытых.** Windows 11 прячет новые значки под стрелку «^». При запуске
  программа показывает подсказку-уведомление.
- **Первый запуск скачивает модель** (~260 МБ) один раз, с окном прогресса. Дальше — без интернета.
- **Если микрофон «не работает»:** «Параметры → Конфиденциальность → Микрофон → Разрешить
  классическим приложениям доступ к микрофону». При запрете программа сама подскажет это в трее.

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие всех
участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные данные) и
соблюдайте правила платформы встречи. Программа записывает только по вашему явному действию,
индикатор «● REC» виден вам (но не собеседникам), записи остаются на вашем компьютере и никуда не
отправляются. Ответственность за соблюдение закона несёт только пользователь; авторы и
распространители не несут никакой ответственности (программа «как есть», без гарантий).

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.4-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.

---

# VoiceButton v1.7.4

A stable release, published only after a green release gate (`docs/releases/RELEASE_PROCESS.md`).
It fixes one crash of v1.7.3 (and of v1.7.1–v1.7.2 with meeting recording): the app vanished after
stopping a meeting recording and when transcribing a meeting file. Everything else is as in v1.7.3.

## Fixed

- **Crash on meeting recording.** "Record meeting", then stop — the app could die silently (the
  tray icon vanished, the menu gone). The recording file stayed on disk, no transcription.
- **Crash on file transcription.** "Transcribe file" on a meeting file (an hour-long wav) — the
  app could close without any message.
- **Cause.** The app's windows (recording progress, "Transcribe file", About, Help, dialogs) are
  built on Tcl/Tk, which is not thread-safe. After a window closed its Tcl interpreter stayed in a
  reference cycle; when Python's garbage collector freed it in another thread, Tcl aborted the
  process (`Tcl_AsyncDelete: async handler deleted by the wrong thread`, CPython gh-83274). That is
  why it was intermittent: one recording went fine, the next one did not. Disk, drivers, model and
  microphone had nothing to do with it.
- **Fix.** Every function that creates its own Tk window is wrapped: right after the window closes,
  in the same thread, its Tcl interpreter is freed.
- Two unit tests added: one guards that all Tk windows are wrapped, the other checks the collection
  itself.

## Verified

- 34 unit tests — PASS.
- The crash was reproduced by a small script: a Tk window with a progress bar in its own thread →
  close → garbage collection in the main thread → `Tcl_AsyncDelete ... wrong thread` (exit code 3).
  With the wrapper the same scenario survives.
- Release gate on all three builds: bundle contents, recognition of a known recording by the frozen
  exe, the exact tray tree, a live start with a real F9 press.

## First run

- **Windows SmartScreen** may say "Windows protected your PC": the app is not code-signed (that
  costs money), but the source is open. Click **More info → Run anyway**.
- **The icon may be hidden.** Windows 11 hides new tray icons under the "^" overflow. The app shows
  a notice on startup.
- **The first run downloads the model** (~260 MB) once, with a progress window. Offline afterwards.
- **If the microphone "does not work":** Settings → Privacy → Microphone → "Let desktop apps access
  your microphone". The app says exactly this in the tray when access is denied.

## Legal note on recording

Recording meetings and online meetings is regulated by law. Before you record, get the consent of
all participants (in Russia, this includes 152-FZ "On Personal Data": a voice is personal data) and
follow the meeting platform's rules. The app records only on your explicit action, the "● REC"
indicator is visible to you (not to the other participants), and recordings stay on your computer —
nothing is sent anywhere. Only the user is responsible for complying with the law; the authors and
distributors bear no responsibility (provided "as is", without warranty).

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.4-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
