# VoiceButton v1.7.1

Стабильный релиз. Вышел только после зелёного релиз-гейта (`docs/releases/RELEASE_PROCESS.md`).
Эта версия — про чужие компьютеры: аудит готовности к продакшену
(`docs/reports/2026-12-22-production-readiness-audit.md`) и восемь правок по его итогам.

## Первый запуск — прочитайте, это сэкономит вам время

- **Windows SmartScreen** может показать «Windows защитила ваш компьютер»: программа не подписана
  сертификатом (это платно), но исходники открыты. Нажмите **«Подробнее» → «Выполнить в любом
  случае»**. Это стандартное предупреждение для неподписанных программ.
- **Значок может быть в скрытых.** Windows 11 прячет новые значки в область уведомлений под стрелку
  «^». При запуске программа показывает подсказку-уведомление; значок микрофона — там.
- **Первый запуск скачивает модель** (~260 МБ) один раз, с окном прогресса. Дальше — без интернета.
- **Если микрофон «не работает»:** проверьте «Параметры → Конфиденциальность → Микрофон → Разрешить
  классическим приложениям доступ к микрофону». Теперь программа сама подсказывает это в трее,
  если доступ запрещён.

## Что нового в v1.7.1 (готовность к чужим компьютерам)

- **Микрофон больше не забирается эксклюзивно на время диктовки.** Порядок захвата изменён:
  сначала WASAPI (общий режим) — Zoom/Teams/Discord продолжают слышать вас, пока вы диктуете;
  WDM-KS остаётся запасным для машин, где открывается только он. Проверено стендом: 21 мир
  устройств, 21/21.
- **Видеокарта не справилась — программа не падает.** Мало видеопамяти или старый драйвер NVIDIA:
  Whisper переходит на процессор с понятным уведомлением («будет медленнее, обновите драйвер /
  выберите модель поменьше»), а не завершается с технической ошибкой.
- **Запись встреч переживёт запрет записи в Documents.** Если Windows («Контролируемый доступ к
  папкам») не даёт писать в Документы, записи идут в `%LOCALAPPDATA%\VoiceButton\Meetings`,
  а не молча пропадают.
- **Подсказка про доступ к микрофону.** Если микрофоны есть, но Windows запрещает доступ, в трее
  теперь «Нет доступа к микрофону — проверьте разрешения Windows», а не «Микрофон не найден».
- **Подсказка при запуске.** Уведомление «VoiceButton запущен — значок в области уведомлений…»,
  чтобы первый запуск не выглядел как «ничего не произошло».
- **Язык интерфейса по языку Windows.** Русский — на русском Windows, английский — на всех
  остальных (раньше немецкий/китайский Windows получал русское меню).
- **Справка предупреждает про занятые клавиши.** F9/F10/F8 используют IDE (например, VS Code:
  F9 — точка останова). Переназначение: полная сборка — трея → «Горячие клавиши…»; Lite —
  `voicebutton.ini`, секция `[hotkeys]`.

И всё из v1.7.0: вставка в Word/Outlook без подчёркиваний с проверкой буфера, диалог горячих
клавиш, распознавание файла, запись встреч и онлайн-встреч, справка, автозапуск без прав
администратора, RU/EN, чистые имена микрофонов, переносимая папка, свой детектор речи.

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие всех
участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные данные) и
соблюдайте правила платформы встречи. Программа записывает только по вашему явному действию,
индикатор «● REC» виден вам (но не собеседникам), записи остаются на вашем компьютере и никуда не
отправляются. Ответственность за соблюдение закона несёт только пользователь; авторы и
распространители не несут никакой ответственности за использование программы (программа «как есть»,
без гарантий).

## Что проверено

- 31 юнит-тест (новые: откат CUDA на CPU, запасная папка встреч, язык по умолчанию).
- Стенд выбора микрофона: **21/21 миров** (нет микрофона, занят, исчез, доступ запрещён,
  8/44,1/48/96 кГц, только стерео, виртуальный кабель, устаревший индекс, Bluetooth…).
- Релиз-гейт на всех трёх сборках: состав бандла, распознавание известной записи замороженным exe,
  точное дерево меню, живой запуск 35 с с реальным нажатием F9 и подсказкой при старте.
- Поле: 467 диктовок на домашнем ПК без единой ошибки в журнале.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA card needed — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.1-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.
No administrator rights needed. Hold F9, speak, release.

---

# VoiceButton v1.7.1

A stable release, published only after a green release gate (`docs/releases/RELEASE_PROCESS.md`).
This version is about other people's computers: a production-readiness audit
(`docs/reports/2026-12-22-production-readiness-audit.md`) and eight fixes from it.

## First run — read this, it will save you time

- **Windows SmartScreen** may say "Windows protected your PC": the app is not code-signed (that
  costs money), but the source is open. Click **More info → Run anyway**. Standard warning for
  unsigned apps.
- **The icon may be hidden.** Windows 11 hides new tray icons under the "^" overflow. The app shows
  a notification on startup; the microphone icon lives there.
- **The first run downloads the model** (~260 MB) once, with a progress window. Offline afterwards.
- **If the microphone "does not work":** check Settings → Privacy → Microphone → "Let desktop apps
  access your microphone". The app now says exactly this in the tray when access is denied.

## New in v1.7.1 (ready for other computers)

- **The microphone is no longer grabbed exclusively while you dictate.** Capture order changed:
  WASAPI (shared) first — Zoom/Teams/Discord keep hearing you while you dictate; WDM-KS remains the
  fallback for machines where only it opens. Verified by the device-world harness: 21/21.
- **A GPU that cannot cope no longer kills the app.** Too little VRAM or an old NVIDIA driver:
  Whisper falls back to the CPU with a clear notice ("slower; update the driver / pick a smaller
  model") instead of exiting with a technical error.
- **Meeting recording survives a blocked Documents folder.** If Windows (Controlled Folder Access)
  refuses writes to Documents, recordings go to `%LOCALAPPDATA%\VoiceButton\Meetings` instead of
  silently failing.
- **A microphone-access hint.** Devices present but access denied → the tray says "No microphone
  access — check the Windows privacy settings", not "Microphone not found".
- **A startup notice**, so a first run does not look like "nothing happened".
- **Interface language follows Windows.** Russian on a Russian Windows, English on every other
  (a German/Chinese Windows used to get a Russian menu).
- **Help warns about taken keys.** F9/F10/F8 are used by IDEs (VS Code: F9 = breakpoint). Remap:
  full build — tray → Hotkeys…; Lite — `voicebutton.ini`, `[hotkeys]`.

And everything from v1.7.0: Word/Outlook paste without squiggles with a clipboard check, the hotkey
dialog, file transcription, meeting and online-meeting capture, Help, autostart without admin
rights, RU/EN, clean mic names, a portable folder, our own speech detector.

## Legal note on recording

Recording meetings and online meetings is regulated by law. Before you record, get the consent of
all participants (in Russia, this includes 152-FZ "On Personal Data": a voice is personal data) and
follow the meeting platform's rules. The app records only on your explicit action, the "● REC"
indicator is visible to you (not to the other participants), and recordings stay on your computer —
nothing is sent anywhere. Only the user is responsible for complying with the law; the authors and
distributors bear no responsibility for the use of the software (provided "as is", without warranty).

## Verified

- 31 unit tests (new: CUDA→CPU fallback, meetings-folder fallback, language default).
- Microphone-selection harness: **21/21 device worlds** (no mic, busy, vanished, access denied,
  8/44.1/48/96 kHz, stereo-only, virtual cable, stale index, Bluetooth…).
- Release gate on all three builds: bundle contents, recognition of a known recording by the frozen
  exe, the exact tray tree, a 35 s live start with a real F9 press and the startup notice.
- Field: 467 dictations on the home PC with zero errors in the log.

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.1-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
