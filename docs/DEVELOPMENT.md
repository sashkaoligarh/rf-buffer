# Разработка RFBuffer

## Окружение

Для приложения и упаковки нужны Windows x64, Python 3.12 и Visual Studio 2022 Build Tools с компонентом **Desktop development with C++**. Игра работает в x86; action DLL и её загрузчик собираются именно для x86, независимо от архитектуры Python.

Из корня репозитория в PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -c requirements-build.txt ".[desktop,build]"
.\tools\build_action.cmd
python -m rfbuffer.desktop
```

GUI выбирает персонажа по имени, проверяет сборку и хранит настройки в `%LOCALAPPDATA%\RFBuffer`. CLI по умолчанию работает только на чтение:

```powershell
python -m rfbuffer --config config.json --once
python -m rfbuffer --config config.json --seconds 30
python -m rfbuffer --config config.json --cast
python -m rfbuffer --config config.json --stop
```

В CLI пример имени задаётся в `config.json`. Собственный файл можно передать через `--config config.local.json`; он исключён из Git. `--stop` адресуется персонажу из указанного конфига. У GUI собственные конфиги в LocalAppData, поэтому для него используйте кнопку остановки.

## Проверки

Чистая логика под Python 3.12+ проверяется и на Linux:

```sh
python -m unittest discover -s tests -v
```

Windows-проверки без игровых действий:

```powershell
.\tools\build_probe.cmd
.\tools\build_action.cmd
python tools/check_probe.py
python tools/check_action.py
python tools/check_controls.py
python tools/check_desktop.py
```

`check_probe.py` и `check_action.py` используют только одноразовый helper. `check_controls.py` проверяет скрытое Qt-окно. `check_desktop.py` проверяет запуск, ожидание отсутствующего тестового имени, остановку, повторный запуск и закрытие. GitHub Actions выполняет именно эти проверки; установленная игра не нужна.

`check_monitor.py` — отдельная диагностика **живого клиента**. Она не входит в CI, читает JASTIP и останавливает прежний монитор этого персонажа. `tools/try_action.py --character ИМЯ --target ЦЕЛЬ` готовит план чтением; `--inspect` загружает action DLL без игрового вызова; `--spellbook --buff accuracy` выбирают Точность из списка умений; `--row 3 --slot 8` указывают место Ускорения в прежнем режиме; `--cast-once` выполняет одну попытку. Не заменяйте helper-тесты игровыми проверками.

## Локальная Windows-сборка

```powershell
.\tools\build_action.cmd
python tools/build_windows.py --output dist/local-release
```

Каталог назначения должен быть новым. Результат:

```text
local-release/
├── RFBuffer/
│   ├── RFBuffer.exe
│   ├── _internal/
│   ├── README.txt
│   ├── build-info.json
│   └── SHA256SUMS.txt
├── RFBuffer-<version>-windows-x64.zip
└── RFBuffer-<version>-windows-x64.zip.sha256
```

Скрипт проверяет собранный EXE до упаковки, включает только ресурсы приложения и native-модули. Личные настройки и журналы в релиз не попадают. Полный список версий зависимостей и время сборки записываются в `build-info.json`.

Версия определяется только `[project].version` в `pyproject.toml`. Для CI передаётся `--build-id 12.1`: это даёт `1.0.1-build.12.1` для запуска №12, попытки №1. Новый повтор запуска получает отдельный релиз и не перезаписывает уже опубликованные бинарники. `--github-output` передаёт версию и тег следующему job.

`build.cmd --output dist/local-release` выполняет оба шага. Он использует Windows `.venv`, затем Python из PATH; переменная `RFBUFFER_PYTHON` позволяет указать другой интерпретатор. Не пересобирайте используемую action DLL во время работы процесса из исходников.

Для проверки кандидата без перезаписи работающих native-файлов: `tools\build_action.cmd out\action-next`, затем `python tools/check_action.py --action-dir out/action-next`. Заменять рабочую пару DLL/EXE можно после штатной остановки worker.

## GitHub Actions

[windows-release.yml](../.github/workflows/windows-release.yml) запускается при push в `main`, pull request к `main` и вручную.

1. Windows Server 2022, Python 3.12 x64, зависимости с проверенными ограничениями из `requirements-build.txt`.
2. Unit-тесты, MSVC x86-сборка, helper и GUI-проверки.
3. PyInstaller, smoke-test автономного EXE, ZIP и SHA-256.
4. Только для `main`: отдельный job с `contents: write` проверяет SHA-256, создаёт draft с файлами и публикует готовый release как Latest.

Сборочный job имеет только `contents: read`, checkout не сохраняет credentials. Pull request не получает job публикации. Официальные actions закреплены по commit SHA. Используется встроенный `GITHUB_TOKEN`; отдельный PAT/секрет для релизов не требуется.

Архив сборки хранится в Actions artifacts 14 дней, диагностические PNG/JSON — 7 дней. Опубликованные release assets остаются в Releases. При ошибке тестов release не создаётся; при ошибке загрузки файлов возможен незавершённый draft. Повторите workflow после исправления причины: номер попытки изменит тег.

## Структура и диагностика

| Путь | Назначение |
| --- | --- |
| `rfbuffer/desktop.py`, `desktop_widgets.py` | Настройки, оформление, управление worker |
| `rfbuffer/source.py`, `client.py` | Проверка клиента и согласованные снимки |
| `rfbuffer/policy.py` | Фильтры, очередь, интервалы и TTL |
| `rfbuffer/effects.py`, `target_effects.py` | Чтение активных баффов |
| `rfbuffer/action.py`, `native/action*` | Проверки перед действием и IPC v6 |
| `tools/build_windows.py`, `RFBuffer.spec` | Упаковка Windows-релиза |
| `knowledge/client.md` | Подтверждённое устройство изученного клиента |

Runtime GUI: `%LOCALAPPDATA%\RFBuffer\workers\<хеш имени>`. CLI по умолчанию пишет в игнорируемый `out/`. Текущий процесс проверяют по живому PID, свежему `updated_at`, выбранному имени и `run_id`; старый `status.json` не доказывает работающий баффер.

`buffer` — действия включены; `waiting` — нет согласованного снимка; `executor_stopped` — исполнитель отключён после ошибки; `monitor_only` — только чтение; `stopped` — завершение. Ошибка записи файла состояния не прерывает основной цикл. `cast_confirmed` остаётся `false`: ответ обработчика не является подтверждением сервера.

SHA-256, отпечатки кода и проверка живой идентичности обязательны. PID, HWND и адреса объектов нельзя сохранять как постоянную привязку. Python читает игровые процессы только с `QUERY_LIMITED_INFORMATION | VM_READ`; полная переписка и широкие дампы памяти не журналируются.

`transport.py` запускает один native-загрузчик `--serve` на worker через закрытые stdin/stdout pipes. Создание процесса происходит в отдельном потоке: очередь, чтение и статус продолжают работать. До ответа `READY RFBufferAction 6` игровые команды не отправляются, GUI показывает подготовку. Срок заявки при этом не продлевается. Каждая попытка получает отдельные mapping, nonce и двухсекундный native deadline уже после готовности загрузчика; hook устанавливается и снимается для каждой команды. Игровая DLL не превращается в постоянно действующий обработчик.

Неопределённый ответ, неверный nonce или timeout отключают транспорт; автоматического перезапуска и повторной отправки команды нет. Закрытие worker закрывает pipe и завершает загрузчик, в том числе если CreateProcess вернулся после запроса остановки. `dispatch_seconds` измеряет отправку/обработку отдельной команды; `loader_start_seconds` при `loader_reused: true` относится к единственному запуску процесса в этой сессии. IPC структуры остаётся v6 / 184 байта, но старый загрузчик не поддерживает новый ready handshake, поэтому Python и native нужно обновлять вместе.


## Набор баффов 1.2

`buffs.py` задаёт закрытый каталог семи проверенных умений и редактируемые RU/EN слова. Источник Силы добавлен в 1.2.2 с ID8, кодом F0000002/kind1; удалённый ID2 не переиспользуется. `spellbook.py` читает инвентари магии (3) и навыков (7), проверяет код, тип, имя, уровень, определение и согласованность снимка. GUI по умолчанию использует `binding_mode: spellbook`; старые настройки сохраняют `hotbar` и прежние слова Ускорения. Новое умение в сохранённом наборе сначала выключено, пользователь включает его явно. Неизученные умения не вызываются.

Команда «баф / buff / all» добавляет по заявке на каждый включённый бафф; конкретные имена в сообщении имеют приоритет. Ключ очереди — получатель + бафф, TTL не продлевается, интервал общий. Статусы и проверка эффектов ведутся отдельно по каждому баффу. Собственный клиент получателя — единственный источник для пропуска уже активного эффекта.

При пересечении слов длинное совпадение подавляет вложенное совпадение другого баффа: «источник» не запрашивает Точность по подстроке «точн». Отдельно указанное «точн» сохраняется. Выключенные и ещё не добавленные в старый конфиг умения участвуют в разрешении пересечений, но не выдаются и не превращают конкретную просьбу в полный набор. Одинаковое пользовательское слово у разных баффов по-прежнему запрашивает оба.

IPC v6 (184 байта, magic 0x52464136) дополнительно связывает buffId, bindingMode, buffSkill и mapCode. DLL независимо разрешает умение из инвентаря и проверяет карту обоих клиентов. Вызывается прежний штатный метод; панели не переключаются и ввод не синтезируется. Python и native обновляются вместе. `native/buff_catalog.h` генерируется через `python tools/generate_buff_catalog.py`; `--check` проверяет соответствие каталогу и отпечаткам.
