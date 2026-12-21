# VoiceButton v1.7.0 beta 3

## Что нового в beta 3

- **Запись онлайн-встречи (F2).** В трее пункт «Записать онлайн-встречу» (и клавиша по выбору —
  ini `[hotkeys] online`). Пишет двумя дорожками: системный звук (то, что играет в динамиках, —
  собеседники) и ваш микрофон. Микрофон берётся в общем режиме, поэтому программа встречи
  (Zoom, Teams, Meet и другие) его не теряет. По остановке обе дорожки распознаются и складываются
  в диалог с таймкодами — «[ЧЧ:ММ:СС] Они: …» и «[ЧЧ:ММ:СС] Я: …»: текст и JSON в папку
  «Документы\VoiceButton\Meetings», там же оба WAV. Во время записи виден индикатор «● REC», когда
  расшифровка готова — всплывает уведомление. Записывайте встречи только с согласия участников.
- **О программе.** Пункт в трее: версия, движок, микрофон, клавиши, все папки (настройки, журнал,
  расшифровки, модели) и ссылка на страницу релизов. Версия показана и в нижней части меню.
- **Справка.** Пункт в трее (и клавиша по выбору — ini `[hotkeys] help`): одно окно со всем, что умеет
  программа, — как пользоваться, клавиши (какие настроены на самом деле), возможности, где что лежит,
  что делать, если что-то не так, и какие есть настройки. Кнопки — открыть папку расшифровок и
  документацию.
- **Запускать с Windows.** Галочка в трее: программа стартует вместе с Windows, права
  администратора не нужны. Выключается там же.
- **Открыть папку с расшифровками.** Папка, куда ложатся тексты встреч и онлайн-встреч, — одним
  щелчком, а не через журнал.
- **Открыть настройки, Перезапустить.** Файл настроек voicebutton.ini открывается в редакторе
  (если его не было — создаётся с пояснением); «Перезапустить» применяет правки, сделанные руками.
- **Уведомление о готовности.** Когда расшифровка встречи или онлайн-встречи закончена,
  в трее всплывает уведомление.
- **Язык интерфейса и русское меню.** Меню целиком на русском; в трее пункт «Язык» —
  русский или English, переключается на лету (без перезапуска, выбор сохраняется в ini
  `[ui] language`). По умолчанию — по языку Windows. Переведены меню, подсказки, уведомления,
  окна «О программе», «Справка», «Распознать файл», окна первой загрузки и диалоги ошибок;
  в диалоге встречи «Они / Я» становятся «They / Me».

Остальное — как в beta 2 (см. ниже).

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
помеченной как последняя (Latest). Ставьте бета, только если готовы к сбоям; для ежедневной
работы оставайтесь на v1.6.0. Чтобы попробовать локально: закройте стабильную кнопку (трей →
Exit) и запустите этот exe; вернуться — запустить прежнюю сборку.

## Что было в beta 2

- **Скорость распознавания.** beta 1 была собрана в другом окружении: внутри неё оказались
  onnxruntime 1.26.0 и numpy 2.4.6 вместо 1.32.0 и 2.5.5, как в стабильной сборке, — из-за этого
  F9 работал в 2–3 раза медленнее. beta 2 пересобрана в том же окружении, что и стабильная
  (onnxruntime 1.32.0, numpy 2.5.5, onnx-asr 0.13.0). beta 3 собрана в том же окружении.

## Что нового с v1.6.0

- **Без прав администратора.** Программа запускается из обычной учётки. Вставка не сработает
  только в окна, которые сами запущены от имени администратора (редкий случай, вне охвата).
  Перехват клавиш без прав проверен (`docs/probes/2026-12-16-no-admin.md`).
- **Распознать файл (F1).** В трее пункт «Распознать файл…»: выбираете аудиозапись (wav, mp3,
  m4a, ogg и другие), жмёте «Распознать», в окне появляется текст, «Сохранить» — куда укажете; по
  умолчанию текст ложится рядом с исходником. Есть командная строка:
  `voicebutton-cpu.exe --transcribe <файл> [--out <файл>]`.
- **Запись встречи (F3).** Пункт в трее «Записать встречу» (и клавиша по выбору — ini
  `[hotkeys] meeting`): пишет встречу с микрофона в WAV, по остановке делает текст и JSON с
  таймкодами в ту же папку. Во время записи в углу экрана виден индикатор «● REC».
- **Захват системного звука (F2).** Собеседники из динамиков захватываются без прав
  администратора (WASAPI loopback, `docs/probes/2026-12-16-f2-loopback.md`); сама запись
  онлайн-встречи — в beta 3 (см. выше).
- **Видно микрофон.** Рядом с «System default» в меню Microphone показывается фактическое
  устройство, обновляется при каждом нажатии.
- **Подсказка при тишине.** Если запись вышла пустой — всплывает «похоже, не тот микрофон».
- **Чище и безопаснее журнал.** Не пишется строка на каждый автоповтор клавиши; по умолчанию в
  журнал не пишутся тексты диктовок (вернуть: `[log] texts = true`); в трее — «Открыть папку с
  журналом»; в заголовке журнала — версия, Windows и процессор.

## Что проверено

21/21 юнит-тестов. Запись онлайн-встречи прогнана живьём в приложении на этом ПК: старт по
клавише, две дорожки (захват системного звука + микрофон в общем режиме), пауза в записи,
остановка через 25 с — расшифровка за 7 с, дорожки разошлись на 0,07 с
(`docs/probes/2026-12-21-f2-two-tracks.md`). Сам exe проверен: `verify_bundle` (включая
расширение для захвата системного звука; CUDA-библиотек в CPU-сборке нет), внутри — onnxruntime
1.32.0 и numpy 2.5.5, `--selftest --loopback` на собранном exe прошёл (GigaAM-v4, обе дорожки
отдают кадры). Пункты «О программе», «Запускать с Windows», «Перезапустить», трей и запись
онлайн-встречи в настоящей встрече проверьте руками.

---

# VoiceButton v1.7.0 beta 3

## New in beta 3

- **Record an online meeting (F2).** Tray item «Record online meeting» (and an optional hotkey —
  ini `[hotkeys] online`). Two tracks: the system sound (whatever plays through the speakers — the
  other participants) and your own microphone. The microphone is taken in shared mode, so the
  meeting app (Zoom, Teams, Meet, …) keeps it. On stop both tracks are transcribed and merged into
  a timecoded dialogue — «[HH:MM:SS] Они: …» (they) and «[HH:MM:SS] Я: …» (me): text and JSON in
  «Documents\VoiceButton\Meetings», both WAVs next to them. A «● REC» indicator stays on screen
  while recording, a balloon pops up when the transcript is ready. Record meetings only with the
  participants' consent.
- **About.** A tray item with the version, engine, microphone, hotkeys, all folders (settings, log,
  transcripts, models) and a link to the releases page. The version is also shown at the bottom of
  the menu.
- **Help.** A tray item (and an optional hotkey — ini `[hotkeys] help`): one window with everything the
  app can do — how to use it, the hotkeys (the ones actually configured), features, where the files
  are, what to do when something goes wrong, and the settings that exist. Buttons open the transcripts
  folder and the documentation.
- **Start with Windows.** A tray checkbox: the app starts with Windows, no administrator rights
  needed. Uncheck it there to turn off.
- **Open transcripts folder.** The folder where meeting texts land — one click instead of a trip
  through the log.
- **Open settings, Restart.** voicebutton.ini opens in your editor (created with a short header if
  absent); «Restart» applies edits made by hand.
- **Ready notification.** A tray balloon when a meeting / online-meeting transcript is finished.
- **Interface language and a fully Russian menu.** The menu is now fully Russian; a tray «Language»
  item switches between Russian and English live (no restart; the choice is saved to ini
  `[ui] language`). The default follows the Windows language. Menus, tooltips, balloons, the About,
  Help and Transcribe-file windows, the first-run download/loading windows and the error dialogs are
  all translated; the «Они / Я» meeting dialogue becomes «They / Me» in English.

The rest is as in beta 2 (see below).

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
marked as Latest. Install this only if you accept bugs; for everyday use stay on v1.6.0. To try it
locally: close the stable app (tray → Exit) and run this exe; to go back, run the previous build.

## What was in beta 2

- **Recognition speed.** beta 1 was built in a different environment: it bundled onnxruntime 1.26.0
  and numpy 2.4.6 instead of 1.32.0 and 2.5.5 as in the stable build, which made F9 2-3x slower.
  beta 2 was rebuilt in the stable build's environment (onnxruntime 1.32.0, numpy 2.5.5,
  onnx-asr 0.13.0). beta 3 is built in the same environment.

## What's new since v1.6.0

- **No administrator rights needed.** The app runs as a standard user. Pasting fails only into
  windows that are themselves running elevated (a rare case, out of scope). Key capture without
  admin is verified (`docs/probes/2026-12-16-no-admin.md`).
- **Transcribe a file (F1).** A new tray item «Transcribe file…»: pick an audio file (wav, mp3,
  m4a, ogg and more), press Transcribe, read the text in the window, Save where you want. Command
  line too: `voicebutton-cpu.exe --transcribe <file> [--out <file>]`.
- **Record a meeting (F3).** Tray item «Record meeting» (and an optional hotkey — ini
  `[hotkeys] meeting`): records the meeting from the microphone to a WAV, then produces text and a
  timecoded JSON in the same folder. A «● REC» indicator stays on screen while recording.
- **System-audio capture (F2).** The participants' sound is capturable without admin rights
  (WASAPI loopback, `docs/probes/2026-12-16-f2-loopback.md`); online-meeting recording itself is
  in beta 3 (see above).
- **Visible microphone.** The Microphone menu shows the actual device behind «System default»,
  refreshed on every press.
- **Silence hint.** A silent recording pops a «looks like the wrong microphone» hint.
- **Cleaner, safer log.** No line per key auto-repeat; dictation texts are not written to the log
  by default (restore with `[log] texts = true`); a «Open log folder» tray item; the log header
  carries the version, Windows and CPU.

## Verified

21/21 unit tests. Online-meeting recording was run live in the app on this PC: start by hotkey, two
tracks (system sound + mic in shared mode), a pause inside, stop after 25 s — transcript in 7 s,
the tracks aligned within 0.07 s (`docs/probes/2026-12-21-f2-two-tracks.md`). The exe itself is
checked: `verify_bundle` (including the system-sound capture extension; no CUDA DLLs in the CPU
build), onnxruntime 1.32.0 and numpy 2.5.5 inside, `--selftest --loopback` passed on the built exe
(GigaAM-v4, both streams deliver frames). The About box, «Start with Windows», «Restart», the tray
and a real online meeting need your own hands-on check.

## Скачать / Download

| Файл | Для какого компьютера | File | For |
|---|---|---|---|
| `voicebutton-cpu.exe` | без NVIDIA, любой 64-разрядный ПК — ОСНОВНАЯ сборка | CPU edition | no NVIDIA card needed — THE build |
| `voicebutton-medium.exe` | NVIDIA, 6 ГБ+ видеопамяти (Whisper medium) | GPU edition | NVIDIA, 6 GB+ VRAM (Whisper medium) |

Запуск от имени администратора не нужен. Hold F9, speak, release. No administrator rights needed.
