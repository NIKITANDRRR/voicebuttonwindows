# VoiceButton v1.7.4 — ЧЕРНОВИК (проверить перед публикацией)

> Ветка `fix/tk-gc-thread-crash` (коммит 7516b93). Перед релизом: `APP_VERSION = "1.7.4"`
> в `voicebutton.py`, прогнать `scripts/release_gate.py` (все три сборки), вручную проверить
> сценарий из раздела «Что проверить руками».

Стабильный релиз. Исправляет одно падение в v1.7.3 (и в v1.7.1–v1.7.2 с записью встреч):
программа исчезала после остановки записи встречи и при распознавании файла встречи.
Всё остальное — как в v1.7.3.

## Что исправлено

- **Вылет при записи встречи.** Нажать «Записать встречу», остановить запись — программа
  могла молча закрыться (значок пропадал, меню недоступно). Файл записи при этом оставался
  на диске, расшифровка не делалась.
- **Вылет при распознавании файла.** Пункт меню «Распознать файл…» по файлу встречи
  (wav длиной в час и больше) — программа могла закрыться без сообщения.
- **Причина.** Окна программы (прогресс записи, «Распознать файл…», «О программе»,
  «Справка», диалоги) строятся на Tcl/Tk, который не потокобезопасен. После закрытия окна
  его Tcl-интерпретатор оставался в цикле ссылок, и когда сборщик мусора Python освобождал
  его в другом потоке, Tcl аварийно завершал процесс (`Tcl_AsyncDelete: async handler
  deleted by the wrong thread`, ошибка CPython gh-83274). Поэтому падало не каждый раз:
  при одной записи всё проходило, при следующей — нет. Диск, драйверы, модель и микрофон
  здесь ни при чём.
- **Исправление.** Все функции, создающие своё окно Tk, обёрнуты: сразу после закрытия окна,
  в том же потоке, освобождается его Tcl-интерпретатор.
- Добавлены два юнит-теста: один следит, чтобы все Tk-окна были обёрнуты, второй проверяет
  саму сборку мусора.

## Что проверено (23.12.2026, рабочая машина, ветка fix/tk-gc-thread-crash)

- 34 юнит-теста — PASS.
- Падение воспроизведено отдельным скриптом: Tk-окно с прогресс-баром в отдельном потоке →
  закрытие → сборка мусора в главном потоке → `Tcl_AsyncDelete ... wrong thread` (код 3).
  С обёрткой — тот же сценарий проходит без падения.
- Собран `voicebutton-cpu.exe` 116 405 594 Б (sha256 5975cbd…9a04? сверьте по своей сборке):
  `verify_bundle.py` — OK, `--selftest` GigaAM-v4 — OK, `--transcribe` wav и mp3 — OK.
- `--selftest --loopback` на том ноутбуке давал «Invalid device» (к фиксу не относится).

## Что проверить руками на домашней машине

1. `scripts/release_gate.py` (все три сборки, разблокированный экран) — verdict PASS.
2. Записать встречу: трей → «Записать встречу» → пауза 10–20 с → остановить → дождаться
   расшифровки. Программа жива, в `Documents\VoiceButton\Meetings` лежат wav + txt/json.
3. «Распознать файл…» на этом wav (и на длинном файле ~час). Программа жива, текст сохранён.
4. Сразу после — обычная диктовка F9 и открытие «Справка» / «О программе» (проверка, что
   GC больше не роняет программу после закрытых окон).

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM |

Нужна только кнопка без лишнего? **VoiceButton Lite** — отдельный релиз `v1.7.4-lite`, 57 МБ.

Запуск от имени администратора не нужен. Зажмите F9, говорите, отпустите.

---

# VoiceButton v1.7.4 — DRAFT (check before publishing)

> Branch `fix/tk-gc-thread-crash` (commit 7516b93). Before release: set `APP_VERSION = "1.7.4"`
> in `voicebutton.py`, run `scripts/release_gate.py` (all three builds), check the scenario in
> "Verify by hand" below.

A stable release. It fixes one crash of v1.7.3 (and of v1.7.1–v1.7.2 with meeting recording):
the app vanished after stopping a meeting recording and when transcribing a meeting file.
Everything else is as in v1.7.3.

## Fixed

- **Crash on meeting recording.** "Record meeting", then stop — the app could die silently
  (the tray icon vanished, the menu gone). The recording file stayed on disk, no transcription.
- **Crash on file transcription.** "Transcribe file" on a meeting file (an hour-long wav) —
  the app could close without any message.
- **Cause.** The app's windows (recording progress, "Transcribe file", About, Help, dialogs)
  are built on Tcl/Tk, which is not thread-safe. After a window closed its Tcl interpreter
  stayed in a reference cycle; when Python's garbage collector freed it in another thread,
  Tcl aborted the process (`Tcl_AsyncDelete: async handler deleted by the wrong thread`,
  CPython gh-83274). That is why it was intermittent: one recording went fine, the next one
  did not. Disk, drivers, model and microphone had nothing to do with it.
- **Fix.** Every function that creates its own Tk window is wrapped: right after the window
  closes, in the same thread, its Tcl interpreter is freed.
- Two unit tests added: one guards that all Tk windows are wrapped, the other checks the
  collection itself.

## Verified (23.12.2026, work machine, branch fix/tk-gc-thread-crash)

- 34 unit tests — PASS.
- The crash was reproduced by a small script: a Tk window with a progress bar in its own
  thread → close → garbage collection in the main thread → `Tcl_AsyncDelete ... wrong thread`
  (exit code 3). With the wrapper the same scenario survives.
- Built `voicebutton-cpu.exe` 116 405 594 B: `verify_bundle.py` — OK, `--selftest` GigaAM-v4 —
  OK, `--transcribe` wav and mp3 — OK.
- `--selftest --loopback` on that laptop gave "Invalid device" (unrelated to the fix).

## Verify by hand at home

1. `scripts/release_gate.py` (all three builds, unlocked screen) — verdict PASS.
2. Record a meeting: tray → "Record meeting" → wait 10–20 s → stop → wait for the transcript.
   The app is alive; `Documents\VoiceButton\Meetings` holds wav + txt/json.
3. "Transcribe file" on that wav (and on a long ~1 hour file). The app is alive, text saved.
4. Then dictate with F9 and open Help / About (checks the GC no longer crashes the app after
   windows were closed).

## Download

| File | For |
|---|---|
| `voicebutton-cpu.exe` | no NVIDIA card needed — THE build, recommended for all |
| `voicebutton-medium.exe` | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Just the button, nothing else? **VoiceButton Lite** — a separate release `v1.7.4-lite`, 57 MB.

No administrator rights needed. Hold F9, speak, release.
