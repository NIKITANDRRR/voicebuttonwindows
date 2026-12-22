# VoiceButton v1.7.0 beta 5

## Что нового в beta 5

- **Диалог «Горячие клавиши…»** — переназначение клавиш прямо из трея, без правки ini: щёлкните по
  полю и нажмите клавишу; поддерживаются комбинации (Ctrl+Shift+F9). Перепривязка живая, без
  перезапуска — модель остаётся загруженной. Клавиши встречи, онлайн-встречи и справки можно
  очистить (пусто = только из трея).
- **Свой детектор речи (Silero VAD) на onnxruntime.** Сегментация речи для GigaAM больше не зависит
  от faster-whisper — та же модель Silero v6, но в нашем собственном стеке. Поведение то же:
  паузы короче 3 с не разрезают фразу, чистая тишина не попадает в модель.
- **Проверка буфера перед вставкой.** Перед Ctrl+V программа сверяет, что в буфере всё ещё наш текст:
  если другое приложение успело его подменить, вставка отменяется и подаётся короткий сигнал —
  вместо вставки чужого содержимого.
- **Микрофон ищется и по модели.** Сохранённое в ini имя («Hands-Free (Baseus Bowie H1s)»)
  находит сырой WDM-KS endpoint по строке модели; само значение в ini остаётся однострочным
  (сырое WDM-KS имя содержит перевод строки и ломало бы файл). Псевдоустройства MME/DirectSound
  («Первичный драйвер записи звука», Primary Sound Driver) и виртуальные кабели (VDVAD Wave)
  пропускаются и при открытии микрофона, и в меню.
- **Плоская папка модели.** `[model] cache_dir` может указывать на папку, где файлы модели лежат
  рядом с config.json (не во вложенной структуре кеша) — программу можно носить на флешке.

Всё из beta 4 тоже здесь: окно «Распознать файл…» выходит на передний план; вставка в Word/Outlook с
языковой меткой (`CF_LOCALE`) и HTML-фрагментом — без красных подчёркиваний; чистые имена
микрофонов; относительный `cache_dir`. И всё из beta 3: запись онлайн-встречи (F2), запись встречи
(F3), «О программе», «Справка», автозапуск, язык интерфейса RU/EN, распознавание файла (F1), без прав
администратора.

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие
всех участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные
данные) и соблюдайте правила платформы встречи. Программа записывает только по вашему явному
действию, индикатор «● REC» виден вам (но не собеседникам), записи остаются на вашем компьютере
и никуда не отправляются. Ответственность за соблюдение закона несёт только пользователь;
авторы и распространители не несут никакой ответственности за использование программы
(программа «как есть», без гарантий).

## Это бета

Сборка из ветки `features/longform`, а не из `main`. Стабильная v1.6.0 не меняется и остаётся
помеченной как последняя (Latest).

## Что проверено

- 25 юнит-тестов (`tests/test_units.py`) — проходят.
- `voicebutton-cpu.exe`: `scripts/verify_bundle.py` — OK (без CUDA DLL, onnxruntime 1.32.0,
  numpy 2.5.5), `--selftest --loopback` — ok (GigaAM-v4, обе дорожки отдают кадры),
  `--transcribe` на реальной речи (18 с) — текст распознан; тот же exe на mp3 — распознан
  (в requirements закреплён `av==16.1.0`: на av>=17 распаковка mp3/m4a ломалась).
- `voicebutton-medium.exe`: `verify_bundle` — OK (ctranslate2 + cuBLAS/cudart на месте),
  `--selftest` на CUDA — ok (Whisper medium, устройство cuda).
- Свой VAD: на реальной речи 18 с находится один спан, на 5 с тишины — пусто.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA card needed — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.
No administrator rights needed. Hold F9, speak, release.

---

# VoiceButton v1.7.0 beta 5

## New in beta 5

- **The «Hotkeys…» dialog** — remap the keys right from the tray, no ini editing: click a field and
  press a key; combos are supported (Ctrl+Shift+F9). Rebinding is live, no restart — the model stays
  loaded. The meeting, online-meeting and help keys can be cleared (empty = tray only).
- **Our own speech detector (Silero VAD) on onnxruntime.** GigaAM's speech segmentation no longer
  depends on faster-whisper — the same Silero v6 model, in our own stack. Same behavior: pauses
  shorter than 3 s do not cut a phrase, pure silence never reaches the model.
- **Clipboard verified before paste.** Before Ctrl+V the app checks that the clipboard still holds
  our text: if another app replaced it in between, the paste is aborted with a short beep — instead
  of pasting someone else's content.
- **Microphone matched by model too.** A saved ini name («Hands-Free (Baseus Bowie H1s)») finds the
  raw WDM-KS endpoint by its model string; the ini value itself stays single-line (a raw WDM-KS name
  contains a line break and would break the file). MME/DirectSound pseudo devices and virtual cables
  (VDVAD Wave) are skipped both when opening the mic and in the menu.
- **Flat model folder.** `[model] cache_dir` may point at a folder where the model files sit next to
  config.json (not in the nested cache layout) — the app can travel on a USB stick.

Everything from beta 4 is here too: the «Transcribe file…» window comes to the front; pasting into
Word/Outlook with a locale (`CF_LOCALE`) and an HTML fragment — no red squiggles; clean microphone
names; relative `cache_dir`. And everything from beta 3: online-meeting capture (F2), meeting
recording (F3), About, Help, autostart, RU/EN interface, file transcription (F1), no administrator
rights.

## Legal note on recording

Recording meetings and online meetings is regulated by law. Before you record, get the consent of
all participants (in Russia, this includes 152-FZ «On Personal Data»: a voice is personal data) and
follow the meeting platform's rules. The app records only on your explicit action, the «● REC»
indicator is visible to you (not to the other participants), and recordings stay on your computer —
nothing is sent anywhere. Only the user is responsible for complying with the law; the authors
and distributors bear no responsibility for the use of the software (provided "as is", without
warranty).

## This is a beta

Built from the `features/longform` branch, not `main`. The stable v1.6.0 is unchanged and stays
marked as the latest (Latest).

## Verified

- 25 unit tests (`tests/test_units.py`) — pass.
- `voicebutton-cpu.exe`: `scripts/verify_bundle.py` — OK (no CUDA DLLs, onnxruntime 1.32.0,
  numpy 2.5.5), `--selftest --loopback` — ok (GigaAM-v4, both streams deliver frames),
  `--transcribe` on real speech (18 s) — text recognized; the same exe on an mp3 — recognized
  (`av==16.1.0` is pinned in requirements: mp3/m4a decoding broke on av>=17).
- `voicebutton-medium.exe`: `verify_bundle` — OK (ctranslate2 + cuBLAS/cudart present),
  `--selftest` on CUDA — ok (Whisper medium, device cuda).
- Own VAD: on 18 s of real speech one span is found; on 5 s of silence — none.

## Download

| File | For | 
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

No administrator rights needed. Hold F9, speak, release.
