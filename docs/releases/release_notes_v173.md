# VoiceButton v1.7.3

Стабильный релиз. Автопроверка сборки пройдена во всём, кроме живой проверки клавиш (см. «Что
проверено»). Исправляет одну ошибку v1.7.1 и v1.7.2 — пропавший значок в трее. Всё остальное —
как в v1.7.2.

## Новое в v1.7.3

- **Возвращён значок в трее.** В v1.7.1 и v1.7.2 (полная и Lite-сборки) значок программы не появлялся
  в области уведомлений — ни на панели, ни под стрелкой «^». Сами клавиши F9/F10 работали, но меню
  программы было недоступно: нельзя было выбрать микрофон, открыть настройки, распознать файл или
  записать встречу. Подсказка при запуске тоже не показывалась.
- **Причина.** В v1.7.1 к запуску добавили подсказку-уведомление. Библиотека значка (pystray) при
  таком запуске не показывает значок сама — это надо было указать явно. Одна пропущенная строка.
- **Если у вас v1.7.1 или v1.7.2** — скачайте эту версию и замените файл. Настройки (`voicebutton.ini`
  рядом с программой) подхватятся сами.
- Добавлен тест, который не даст значку снова пропасть.

## Первый запуск — прочитайте, это сэкономит вам время

- **Windows SmartScreen** может показать «Windows защитила ваш компьютер»: программа не подписана
  сертификатом (это платно), но исходники открыты. Нажмите **«Подробнее» → «Выполнить в любом
  случае»**.
- **Значок может быть в скрытых.** Windows 11 прячет новые значки под стрелку «^». При запуске
  программа показывает подсказку-уведомление.
- **Первый запуск скачивает модель** (~260 МБ) один раз, с окном прогресса. Дальше — без интернета.
- **Если микрофон «не работает»:** «Параметры → Конфиденциальность → Микрофон → Разрешить
  классическим приложениям доступ к микрофону». При запрете программа сама подскажет это в трее.

## Что внутри (наследие v1.7.1–v1.7.2)

- **Канал автора** — пункт в трее открывает «Мы там штуки делаем» (@shtuki_delaem). Без рекламы
  и монетизации.
- Микрофон берётся в общем режиме (WASAPI) — Zoom/Teams/Discord продолжают слышать вас, пока вы
  диктуете; WDM-KS остаётся запасным. Проверено стендом: 21 мир устройств, 21/21.
- Видеокарта не справилась (мало памяти, старый драйвер) — Whisper переходит на процессор с
  понятным уведомлением, а не падает.
- Запись встреч переживёт запрет записи в Documents (откат в `%LOCALAPPDATA%\VoiceButton\Meetings`).
- Подсказка про доступ к микрофону, язык интерфейса по языку Windows, предупреждение про занятые
  клавиши (IDE).
- Вставка в Word/Outlook без подчёркиваний с проверкой буфера, диалог горячих клавиш, распознавание
  файла, запись встреч и онлайн-встреч, справка, автозапуск без прав администратора, RU/EN, чистые
  имена микрофонов, переносимая папка, свой детектор речи.

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие всех
участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные данные) и
соблюдайте правила платформы встречи. Программа записывает только по вашему явному действию,
индикатор «● REC» виден вам (но не собеседникам), записи остаются на вашем компьютере и никуда не
отправляются. Ответственность за соблюдение закона несёт только пользователь; авторы и
распространители не несут никакой ответственности (программа «как есть», без гарантий).

## Что проверено

- 32 юнит-теста (включая новый тест на видимость значка); стенд выбора микрофона 21/21 миров.
- Автопроверка на всех трёх сборках: состав бандла, распознавание известной записи замороженным exe,
  точное дерево меню, запуск программы до состояния «готово» без ошибок в журнале.
- **Не проверено автоматически:** живое нажатие F9 в запущенной программе. Эта проверка требует
  разблокированного экрана, а сборка шла на заблокированном компьютере. Код клавиш F9/F10 в этой
  версии не менялся — изменилась только видимость значка; живая проверка делается вручную на втором
  компьютере.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.3-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.

---

# VoiceButton v1.7.3

A stable release. The automated build check passed everything except the live hotkey check (see
"Verified"). It fixes one defect of v1.7.1 and v1.7.2 — the missing tray icon. Everything else is
as in v1.7.2.

## New in v1.7.3

- **The tray icon is back.** In v1.7.1 and v1.7.2 (the full and the Lite build) the program's icon
  never appeared in the notification area — not on the bar, not under the "^" overflow. The F9/F10
  hotkeys kept working, but the program's menu was unreachable: no microphone choice, no settings,
  no file transcription, no meeting recording. The startup notice did not show either.
- **The cause.** v1.7.1 added a startup notice. With that kind of start the icon library (pystray)
  does not show the icon by itself — it has to be asked explicitly. One missing line.
- **If you run v1.7.1 or v1.7.2** — download this version and replace the file. Your settings
  (`voicebutton.ini` next to the program) are picked up as they are.
- A test now guards against the icon disappearing again.

## First run — read this, it will save you time

- **Windows SmartScreen** may say "Windows protected your PC": the app is not code-signed (that
  costs money), but the source is open. Click **More info → Run anyway**.
- **The icon may be hidden.** Windows 11 hides new tray icons under the "^" overflow. The app shows
  a notice on startup.
- **The first run downloads the model** (~260 MB) once, with a progress window. Offline afterwards.
- **If the microphone "does not work":** Settings → Privacy → Microphone → "Let desktop apps access
  your microphone". The app says exactly this in the tray when access is denied.

## What is inside (the v1.7.1–v1.7.2 heritage)

- **The author's channel** — a tray item opens «Мы там штуки делаем» (@shtuki_delaem). No ads, no
  monetization.
- The microphone is opened in shared mode (WASAPI) — Zoom/Teams/Discord keep hearing you while you
  dictate; WDM-KS remains the fallback. Verified by the device-world harness: 21/21.
- A GPU that cannot cope (too little VRAM, an old driver) — Whisper falls back to the CPU with a
  clear notice instead of crashing.
- Meeting recording survives a blocked Documents folder (fallback to
  `%LOCALAPPDATA%\VoiceButton\Meetings`).
- A microphone-access hint, interface language follows Windows, a warning about keys taken by IDEs.
- Word/Outlook paste without squiggles with a clipboard check, the hotkey dialog, file
  transcription, meeting and online-meeting capture, Help, autostart without admin rights, RU/EN,
  clean mic names, a portable folder, our own speech detector.

## Legal note on recording

Recording meetings and online meetings is regulated by law. Before you record, get the consent of
all participants (in Russia, this includes 152-FZ "On Personal Data": a voice is personal data) and
follow the meeting platform's rules. The app records only on your explicit action, the "● REC"
indicator is visible to you (not to the other participants), and recordings stay on your computer —
nothing is sent anywhere. Only the user is responsible for complying with the law; the authors and
distributors bear no responsibility (provided "as is", without warranty).

## Verified

- 32 unit tests (including the new tray-icon visibility test); the microphone-selection harness 21/21 worlds.
- Automated check on all three builds: bundle contents, recognition of a known recording by the frozen
  exe, the exact tray tree, the program starting up to "Ready" with no errors in the log.
- **Not verified automatically:** a live F9 press in the running program. That check needs an unlocked
  screen, and the build ran on a locked computer. The F9/F10 hotkey code is unchanged in this version —
  only the icon visibility changed; the live check is done by hand on a second computer.

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.3-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
