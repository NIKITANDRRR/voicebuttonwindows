# VoiceButton v1.7.0

Стабильный релиз. Вышел только после зелёного релиз-гейта — автоматической проверки всех трёх
сборок (`docs/releases/RELEASE_PROCESS.md`): юнит-тесты, сборка из одного источника, состав
бандла, распознавание известной записи замороженным exe, точное дерево меню трея, живой запуск
с реальным нажатием F9.

## Что нового с v1.6.0

- **Вставка в Word / Outlook без красных подчёркиваний.** Текст кладётся в буфер с языковой меткой
  (`CF_LOCALE`) и HTML-фрагментом — офис больше не принимает русский текст за английский. Перед
  Ctrl+V программа сверяет, что в буфере всё ещё наш текст; если другое приложение успело подменить
  его — вставка отменяется со коротким сигналом.
- **Диалог «Горячие клавиши…»** — переназначение клавиш из трея без правки ini, с комбинациями
  (Ctrl+Shift+F9) и перепривязкой на лету.
- **Распознавание файла (F1)** — «Распознать файл…»: wav, mp3, m4a, ogg; окно выходит на передний план.
- **Запись встречи (F3)** и **запись онлайн-встречи (F2)** — система + свой микрофон как две дорожки,
  диалог «Они / Я» с таймкодами в `Documents\VoiceButton\Meetings`.
- **«О программе», «Справка», «Запускать с Windows» (без прав администратора), «Открыть папку…»,
  «Перезапустить».**
- **Язык интерфейса RU / EN** — по умолчанию как в Windows, переключается из трея.
- **Чистые имена микрофонов** («Hands-Free (Baseus Bowie H1s)» вместо пути драйвера), поиск
  сохранённого микрофона по строке модели, пропуск псевдоустройств и виртуальных кабелей.
- **Переносимая папка:** `[model] cache_dir` может быть относительным и указывать на плоскую папку
  с файлами модели — программа работает с флешки без интернета.
- **Свой детектор речи (Silero VAD) на onnxruntime** — сегментация для GigaAM больше не зависит от
  faster-whisper.
- **«Общий сигнал» — настоящая галочка в трее:** раньше это была надпись, и при выключенном звуке два
  подпункта оставались серыми без возможности включить.

И всё из v1.6.0: F9 диктовка, F10 непрерывный режим, F8 история, выбор движка и модели, микрофон,
сигналы, без прав администратора.

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие всех
участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные данные) и
соблюдайте правила платформы встречи. Программа записывает только по вашему явному действию,
индикатор «● REC» виден вам (но не собеседникам), записи остаются на вашем компьютере и никуда не
отправляются. Ответственность за соблюдение закона несёт только пользователь; авторы и
распространители не несут никакой ответственности за использование программы (программа «как есть»,
без гарантий).

## Что проверено релиз-гейтом

- 28 юнит-тестов; `voicebutton.py` компилируется целиком.
- Обе сборки собраны из одного коммита; исходник после сборки вернулся к умолчаниям.
- `verify_bundle`: CPU — без CUDA DLL, с onnxruntime 1.32.0 / numpy 2.5.5 / Silero / GigaAM /
  loopback-библиотекой; GPU — плюс cuBLAS/cuDART.
- `--selftest` замороженным exe на известной записи 18 с: GigaAM-v4 (CPU) и Whisper medium (CUDA)
  распознают её слова; CPU открывает обе дорожки F2 (loopback + микрофон).
- `--menu-dump`: дерево трея совпадает с контрактом (в полной сборке есть всё перечисленное).
- Живой запуск каждой сборки 35 с: процесс жив, «Ready» в журнале, без ошибок, реальное нажатие
  F9 замечено хуком.

Чего гейт не проверяет — живое качество распознавания, запись реальной встречи и вставку в
конкретное приложение: это ручной прогон перед публикацией.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA card needed — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.0-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.
No administrator rights needed. Hold F9, speak, release.

---

# VoiceButton v1.7.0

A stable release. Published only after a green release gate — an automated check of all three builds
(`docs/releases/RELEASE_PROCESS.md`): unit tests, build from one source, bundle contents, recognition
of a known recording by the frozen exe, the exact tray-menu tree, a live start with a real F9 press.

## New since v1.6.0

- **Paste into Word / Outlook without red squiggles.** The text is put on the clipboard with a locale
  (`CF_LOCALE`) and an HTML fragment — Office no longer takes Russian text for English. Before Ctrl+V
  the app checks that the clipboard still holds our text; if another app replaced it, the paste is
  aborted with a short beep.
- **The «Hotkeys…» dialog** — remap the keys from the tray without editing the ini, combos supported
  (Ctrl+Shift+F9), rebound live.
- **File transcription (F1)** — «Transcribe file…»: wav, mp3, m4a, ogg; the window comes to the front.
- **Meeting recording (F3)** and **online-meeting capture (F2)** — system sound + your mic as two
  tracks, a timecoded «They / Me» dialogue in `Documents\VoiceButton\Meetings`.
- **About, Help, «Start with Windows» (no administrator rights), «Open folder…», «Restart».**
- **RU / EN interface** — follows Windows by default, switchable from the tray.
- **Clean microphone names** («Hands-Free (Baseus Bowie H1s)» instead of a driver path), a saved
  microphone found by its model string, pseudo devices and virtual cables skipped.
- **Portable folder:** `[model] cache_dir` may be relative and point at a flat model folder — the app
  runs from a USB stick with no internet.
- **Our own speech detector (Silero VAD) on onnxruntime** — GigaAM segmentation no longer depends on
  faster-whisper.
- **«All beeps» is now a real tray checkbox:** it used to be a dead label, and with sound off the two
  toggles below stayed greyed with no way to turn them back on.

And everything from v1.6.0: F9 dictation, F10 continuous mode, F8 history, engine and model choice,
microphone, beeps, no administrator rights.

## Legal note on recording

Recording meetings and online meetings is regulated by law. Before you record, get the consent of all
participants (in Russia, this includes 152-FZ «On Personal Data»: a voice is personal data) and follow
the meeting platform's rules. The app records only on your explicit action, the «● REC» indicator is
visible to you (not to the other participants), and recordings stay on your computer — nothing is sent
anywhere. Only the user is responsible for complying with the law; the authors and distributors bear
no responsibility for the use of the software (provided "as is", without warranty).

## Verified by the release gate

- 28 unit tests; `voicebutton.py` compiles as a whole.
- Both builds come from one commit; the source is back to its defaults after the build.
- `verify_bundle`: CPU — no CUDA DLLs, with onnxruntime 1.32.0 / numpy 2.5.5 / Silero / GigaAM / the
  loopback library; GPU — plus cuBLAS/cuDART.
- `--selftest` of the frozen exe on a known 18 s recording: GigaAM-v4 (CPU) and Whisper medium (CUDA)
  recognize its words; the CPU build opens both F2 streams (loopback + mic).
- `--menu-dump`: the tray tree matches the contract (everything listed above is present).
- A 35 s live start of each build: process alive, «Ready» in the log, no errors, a real F9 press seen
  by the hook.

What the gate does not check — recognition quality on live speech, a real meeting recording and
pasting into a specific application: that is a manual run before publishing.

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.0-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
