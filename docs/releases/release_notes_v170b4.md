# VoiceButton v1.7.0 beta 4

## Что нового в beta 4

- **Окно «Распознать файл…» выходит на передний план.** Раньше оно создавалось, но могло
  открыться позади активного (развёрнутого) окна — выглядело так, будто пункт меню не
  работает. Теперь окно на мгновение закрепляется поверх, поднимается и получает фокус.
- **Вставка в Word / Outlook.** Текст кладётся в буфер с языковой меткой (`CF_LOCALE`) и
  HTML-фрагментом (`HTML Format`, `lang="ru-RU"`, без наследования шрифта и разрядки) —
  Outlook/Word больше не помечают русскую диктовку как английский текст (красные подчёркивания).
  ini `[paste] locale = auto | off | ru | en | <LCID>`, `format = auto | text`; перед Ctrl+V
  проверяется, что в буфере действительно наш текст.
- **Чистые имена микрофонов.** WDM-KS hands-free устройства с драйверным путём и CRLF в имени
  показываются как `Hands-Free (Baseus Bowie H1s)`; сохранённое имя в ini не ломает файл;
  предпочтение из ini ищется и по модели устройства. Пропускаются псевдоустройства
  MME/DirectSound (`Первичный драйвер записи звука`, `Primary Sound Driver`) и виртуальные
  кабели (VDVAD Wave).
- **Автономный комплект.** `[model] cache_dir` может быть относительным (считается от папки
  exe/ini), а папка модели может быть плоской (config.json + onnx-файлы рядом) — программу
  можно носить в папке/на флешке без интернета и без записи в `~/.cache`.

Остальное — как в beta 3 (запись онлайн-встречи F2, «О программе», «Справка», автозапуск,
язык интерфейса RU/EN, распознать файл F1, запись встречи F3, без прав администратора).

## Юридически о записи разговоров

Запись встреч и онлайн-встреч регулируется законом. Прежде чем записывать, получите согласие
всех участников (в России — в том числе 152-ФЗ «О персональных данных»: голос — персональные
данные) и соблюдайте правила платформы встречи. Программа «как есть», без гарантий;
ответственность за использование несёт только пользователь.

## Это бета

Сборка из ветки `features/longform`, а не из `main`. Стабильная v1.6.0 не меняется и остаётся
помеченной как последняя (Latest).

## Что проверено

- 23 юнит-теста (`tests/test_units.py`) — проходят.
- `voicebutton-cpu.exe`: `scripts/verify_bundle.py` — OK (CUDA DLL отсутствуют, onnxruntime 1.32.0,
  numpy 2.5.5), `--selftest` — ok (GigaAM-v4), `--transcribe` на mp3 — текст распознан.
- Окно «Распознать файл…»: открывается поверх активного окна (проверено на рабочем ноутбуке).

---

# VoiceButton v1.7.0 beta 4

## New in beta 4

- **The «Transcribe file…» window comes to the front.** It used to be created behind the active
  (maximized) window, so the tray item looked dead. Now it is briefly topmost, lifted and focused.
- **Paste into Word / Outlook.** The text is put on the clipboard with a locale (`CF_LOCALE`) and an
  HTML fragment (`HTML Format`, `lang="ru-RU"`, no inherited font/letter-spacing) — Outlook/Word no
  longer mark Russian dictation as English (red squiggles). ini `[paste] locale`, `format`; the
  clipboard is verified before Ctrl+V.
- **Clean microphone names.** WDM-KS hands-free devices with a driver path and CRLF in the name show
  as `Hands-Free (Baseus Bowie H1s)`; a saved ini name stays single-line and is matched by model
  string. MME/DirectSound pseudo devices and virtual cables are skipped.
- **Self-contained folder.** `[model] cache_dir` may be relative (to the exe/ini folder) and the model
  folder may be flat — the app runs from a folder/USB stick with no internet and no `~/.cache` writes.

The rest is as in beta 3 (F2 online-meeting capture, About, Help, autostart, RU/EN UI, F1 transcribe
file, F3 meeting recording, no administrator rights).

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК | CPU edition | no NVIDIA card needed |

Запуск от имени администратора не нужен. Hold F9, speak, release. No administrator rights needed.
