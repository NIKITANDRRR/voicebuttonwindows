# VoiceButton v1.7.0 beta 2

## Что исправлено в beta 2

- **Скорость распознавания.** beta 1 была собрана в другом окружении: внутри неё оказались
  onnxruntime 1.26.0 и numpy 2.4.6 вместо 1.32.0 и 2.5.5, как в стабильной сборке, — из-за этого
  F9 работал в 2–3 раза медленнее. beta 2 пересобрана в том же окружении, что и стабильная
  (onnxruntime 1.32.0, numpy 2.5.5, onnx-asr 0.13.0); замеры на одинаковых файлах совпадают со
  стабильной сборкой. Код не менялся, только номер версии (1.7.0b2).
- Остальное — как в beta 1 (см. ниже).

## Это бета

Сборка из ветки `features/longform`, а не из `main`. Стабильная v1.6.0 не меняется и остаётся
помеченной как последняя (Latest). Ставьте бета, только если готовы к сбоям; для ежедневной
работы оставайтесь на v1.6.0. Чтобы попробовать локально: закройте стабильную кнопку (трей →
Exit) и запустите этот exe; вернуться — запустить прежнюю сборку.

## Что нового с v1.6.0

- **Без прав администратора.** Программа запускается из обычной учётки. Вставка не сработает
  только в окна, которые сами запущены от имени администратора (редкий случай, вне охвата).
  Перехват клавиш без прав проверен (`docs/probes/2026-12-16-no-admin.md`).
- **Распознать файл (F1).** В трее появился пункт «Распознать файл…»: выбираете аудиозапись
  (wav, mp3, m4a, ogg и другие), жмёте «Распознать», в окне появляется текст, «Сохранить» —
  куда укажете; по умолчанию текст ложится рядом с исходником. Есть и командная строка:
  `voicebutton-cpu.exe --transcribe <файл> [--out <файл>]`.
- **Запись встречи (F3).** Пункт в трее «Записать встречу» (и клавиша по выбору — ini
  `[hotkeys] meeting`): пишет встречу с микрофона в WAV, по остановке делает текст и JSON с
  таймкодами в ту же папку (по умолчанию «Документы\VoiceButton\Meetings»). Во время записи в
  углу экрана виден индикатор «● REC». Записывайте встречи только с согласия участников.
- **Видно микрофон.** Рядом с «System default» в меню Microphone показывается фактическое
  устройство, обновляется при каждом нажатии.
- **Подсказка при тишине.** Если запись вышла пустой — всплывает «похоже, не тот микрофон».
- **Чище и безопаснее журнал.** Не пишется строка на каждый автоповтор клавиши; по умолчанию в
  журнал не пишутся тексты диктовок (вернуть: `[log] texts = true`); в трее — «Открыть папку с
  журналом»; в заголовке журнала — версия, Windows и процессор.
- **Захват системного звука (F2) — проба прошла.** Звук собеседников из динамиков захватывается
  без прав администратора (WASAPI loopback, `docs/probes/2026-12-16-f2-loopback.md`). Сама запись
  онлайн-встреч войдёт в следующий предрелиз.

## Что проверено

13/13 юнит-тестов, selftest на реальных фразах, транскрибация файла 44 секунды (нарезка по
паузам, таймкоды). Трей и запись встречи проверьте руками.

---

## This is a beta

## Fixed in beta 2

- **Recognition speed.** beta 1 was built in a different environment: it bundled onnxruntime 1.26.0
  and numpy 2.4.6 instead of 1.32.0 and 2.5.5 as in the stable build, which made F9 2-3x slower.
  beta 2 is rebuilt in the same environment as the stable build (onnxruntime 1.32.0, numpy 2.5.5,
  onnx-asr 0.13.0); benchmarks on identical files match the stable build. No code changes, only the
  version string (1.7.0b2).
- The rest is as in beta 1 (see below).

Built from the `features/longform` branch, not `main`. The stable v1.6.0 is unchanged and stays
marked as Latest. Install this only if you accept bugs; for everyday use stay on v1.6.0. To try it
locally: close the stable app (tray → Exit) and run this exe; to go back, run the previous build.

## What's new since v1.6.0

- **No administrator rights needed.** The app runs as a standard user. Pasting fails only into
  windows that are themselves running elevated (a rare case, out of scope). Key capture without
  admin is verified (`docs/probes/2026-12-16-no-admin.md`).
- **Transcribe a file (F1).** A new tray item «Transcribe file…»: pick an audio file (wav, mp3,
  m4a, ogg and more), press Transcribe, read the text in the window, Save where you want (by
  default the text lands next to the source). Command line too: `voicebutton-cpu.exe --transcribe
  <file> [--out <file>]`.
- **Record a meeting (F3).** Tray item «Record meeting» (and an optional hotkey — ini
  `[hotkeys] meeting`): records the meeting from the microphone to a WAV, then produces text and a
  timecoded JSON in the same folder (default «Documents\VoiceButton\Meetings»). A «● REC»
  indicator stays on screen while recording. Record meetings only with the participants' consent.
- **Visible microphone.** The Microphone menu shows the actual device behind «System default»,
  refreshed on every press.
- **Silence hint.** A silent recording pops a «looks like the wrong microphone» hint.
- **Cleaner, safer log.** No line per key auto-repeat; dictation texts are not written to the log
  by default (restore with `[log] texts = true`); a «Open log folder» tray item; the log header
  carries the version, Windows and CPU.
- **System-audio capture (F2) — the probe passed.** The meeting participants' sound is capturable
  without admin rights (WASAPI loopback, `docs/probes/2026-12-16-f2-loopback.md`). Online-meeting
  recording itself ships in the next pre-release.

## Verified

13/13 unit tests, selftest on real phrases, a 44-second file transcribed (pause segmentation,
timecodes). The tray and meeting recording need your own hands-on check.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК | CPU edition | no NVIDIA card needed |

Запуск от имени администратора не нужен. Hold F9, speak, release. No administrator rights needed.
