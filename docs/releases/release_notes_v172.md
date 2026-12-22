# VoiceButton v1.7.2

Стабильный релиз. Вышел только после зелёного релиз-гейта (`docs/releases/RELEASE_PROCESS.md`).
Включает всё из v1.7.1 (готовность к чужим компьютерам) плюс ссылку на канал автора.

## Новое в v1.7.2

- **Канал автора — в трее и в README.** Пункт «Канал автора» (в полной и в Lite-сборке) открывает
  канал «Мы там штуки делаем» (@shtuki_delaem) — там про то, как ИИ-штуки устроены изнутри и почём
  токены. Без рекламы и монетизации: просто место, где продолжается разговор.

## Первый запуск — прочитайте, это сэкономит вам время

- **Windows SmartScreen** может показать «Windows защитила ваш компьютер»: программа не подписана
  сертификатом (это платно), но исходники открыты. Нажмите **«Подробнее» → «Выполнить в любом
  случае»**.
- **Значок может быть в скрытых.** Windows 11 прячет новые значки под стрелку «^». При запуске
  программа показывает подсказку-уведомление.
- **Первый запуск скачивает модель** (~260 МБ) один раз, с окном прогресса. Дальше — без интернета.
- **Если микрофон «не работает»:** «Параметры → Конфиденциальность → Микрофон → Разрешить
  классическим приложениям доступ к микрофону». При запрете программа сама подскажет это в трее.

## Что внутри (наследие v1.7.1 — готовность к чужим компьютерам)

- Микрофон берётся в общем режиме (WASAPI) — Zoom/Teams/Discord продолжают слышать вас, пока вы
  диктуете; WDM-KS остаётся запасным. Проверено стендом: 21 мир устройств, 21/21.
- Видеокарта не справилась (мало памяти, старый драйвер) — Whisper переходит на процессор с
  понятным уведомлением, а не падает.
- Запись встреч переживёт запрет записи в Documents (откат в `%LOCALAPPDATA%\VoiceButton\Meetings`).
- Подсказка про доступ к микрофону, уведомление при запуске, язык интерфейса по языку Windows,
  предупреждение про занятые клавиши (IDE).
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

- 31 юнит-тест; стенд выбора микрофона 21/21 миров.
- Релиз-гейт на всех трёх сборках: состав бандла, распознавание известной записи замороженным exe,
  точное дерево меню (включая новый пункт «Канал автора»), живой запуск 35 с с реальным F9.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.2-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.

---

# VoiceButton v1.7.2

A stable release, published only after a green release gate (`docs/releases/RELEASE_PROCESS.md`).
Includes everything from v1.7.1 (ready for other computers) plus a link to the author's channel.

## New in v1.7.2

- **The author's channel — in the tray and the README.** An "Author's channel" item (in both the
  full and the Lite build) opens «Мы там штуки делаем» (@shtuki_delaem) — about how AI things work
  under the hood and what the tokens cost. No ads, no monetization: just a place where the
  conversation continues.

## First run — read this, it will save you time

- **Windows SmartScreen** may say "Windows protected your PC": the app is not code-signed (that
  costs money), but the source is open. Click **More info → Run anyway**.
- **The icon may be hidden.** Windows 11 hides new tray icons under the "^" overflow. The app shows
  a notice on startup.
- **The first run downloads the model** (~260 MB) once, with a progress window. Offline afterwards.
- **If the microphone "does not work":** Settings → Privacy → Microphone → "Let desktop apps access
  your microphone". The app says exactly this in the tray when access is denied.

## What is inside (the v1.7.1 heritage — ready for other computers)

- The microphone is opened in shared mode (WASAPI) — Zoom/Teams/Discord keep hearing you while you
  dictate; WDM-KS remains the fallback. Verified by the device-world harness: 21/21.
- A GPU that cannot cope (too little VRAM, an old driver) — Whisper falls back to the CPU with a
  clear notice instead of crashing.
- Meeting recording survives a blocked Documents folder (fallback to
  `%LOCALAPPDATA%\VoiceButton\Meetings`).
- A microphone-access hint, a startup notice, interface language follows Windows, a warning about
  keys taken by IDEs.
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

- 31 unit tests; the microphone-selection harness 21/21 worlds.
- Release gate on all three builds: bundle contents, recognition of a known recording by the frozen
  exe, the exact tray tree (including the new "Author's channel" item), a 35 s live start with a
  real F9 press.

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.2-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
