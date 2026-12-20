# Маршрутизация заявок в IT-поддержку

Небольшой ML-сервис для первой линии поддержки: по тексту обращения определяет, в какую очередь его направить. Вариант В из задания (scikit-learn, CPU). Из четырех очередей выбирается одна:

- `access` — учетные записи, доступы и права;
- `network` — сеть, интернет, VPN;
- `hardware` — оборудование и физические поломки;
- `software` — приложения, обновления, установка программ.

Это подсказка для оператора, а не автоматическое решение заявки. Модель не диагностирует причины сбоев, а вероятность класса не гарантирует правильность ответа.

## Модель и данные

В `data/train.csv` 88 синтетических обращений (22 на класс). В `eval/cases.jsonl` — отдельный набор из 16 размеченных обращений и 4 невалидных запросов. Реальные рабочие данные не использовались.

Сравниваются три конфигурации LogisticRegression с TF-IDF:

| Конфигурация | Признаки | Назначение |
|---|---|---|
| baseline | слова (1-граммы) | начальная оценка |
| stable | слова (1–2) + символы (3–5) | первый допустимый релиз |
| candidate | символьные 3–4-граммы внутри слов | новый релиз |

Для русского текста символьные n-граммы позволяют частично учесть морфологию, сокращения, опечатки без отдельной лемматизации. Порог выпуска зафиксирован в `eval/policy.json` до сравнения: accuracy >= 0.75 на валидных входах и отклонение всех невалидных запросов. F1 macro — дополнительная метрика. Результаты всех конфигураций на неизменном наборе приведены в паспорте и `artifacts/`.

## Архитектура

```text
train.csv + cases.jsonl + policy.json + код/конфигурация
       |
   prepare   -> снимок входов и lineage
       |
   evaluate  -> model.joblib + report.json + MLflow run
       |
   validate  -> gate.json, exit 2 при отказе
       |
   publish   -> MLflow Registry, локальный release, active.json
       |
   FastAPI   -> predict + JSON-логи
```

DAG `ticket_lifecycle` вызывает те же четыре шага пайплайна последовательно. Сервис считывает выбранный артефакт только при запуске. Он не зависит от работающего Airflow или MLflow-сервера.

## Установка

Проверено в чистом локальном клоне на Linux, Python 3.12.16; GPU и API-ключи не нужны. Для запуска рекомендуется около 4 ГБ RAM и 2 ГБ свободного места для двух виртуальных окружений и локальных артефактов. Airflow и сервис можно запускать по очереди. Команды ниже рассчитаны на Bash (Linux/macOS или WSL).

```bash
git clone https://github.com/kromanov55/ml-lifecycle-project.git
cd ml-lifecycle-project
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock.txt
python -m pip check
python -m pytest -q
```

Если проект передается архивом с историей Git, достаточно распаковать архив и перейти в его каталог: история нужна, чтобы `git rev-parse HEAD` мог зафиксировать commit эксперимента. `requirements.txt` содержит основные зависимости, `requirements.lock.txt` — проверенный полный набор версий. Не удалять `.git` при архивной передаче. На Windows удобнее WSL, так как Airflow поддерживает POSIX-окружение.

Параметры читаются из окружения (см. `.env.example`). По умолчанию используется каталог `runtime/`; если необходимо применять собственный `.env`, сначала загрузите его переменные командой `set -a; source .env; set +a`. Пароли или токены не требуются.

## Оценка, выпуск и MLflow

```bash
# ожидается код 2 и отсутствие publish.json
python -m pipeline.cli run --variant baseline --run-name blocked-baseline
echo $?

# сначала публикуем допустимую версию, затем улучшенную
python -m pipeline.cli run --variant stable --run-name approved-v1
python -m pipeline.cli run --variant candidate --run-name approved-v2
```

Отдельные шаги можно выполнить так (имя должно указывать на новый запуск):

```bash
python -m pipeline.cli prepare --variant candidate --run-name example
python -m pipeline.cli evaluate --run-name example
python -m pipeline.cli validate --run-name example
python -m pipeline.cli publish --run-name example
```

В `runtime/runs/<имя>/`:

- `input/`, `prepare.json` — копия исходных данных, policy, конфигурация, hash, git commit, версии Python и библиотек;
- `report.json`, `model.joblib`, `evaluate.json` — результаты по каждому случаю, матрица ошибок и связь с MLflow run;
- `gate.json` — решение gate и зафиксированные метрики;
- `publish.json` — сведения о выпущенной версии, только после успешной проверки.

Один run name — один набор входов. Повтор с неизменными входами использует тот же MLflow run и не создает вторую версию в Registry. После публикации повтор не переключает активную модель. Если изменились код, config или eval, задайте новое имя запуска. Не запускайте несколько пайплайнов параллельно с одной SQLite БД.

MLflow UI запускается из корня проекта после первого eval:

```bash
mlflow ui --backend-store-uri "sqlite:///$PWD/runtime/mlflow.db" --host 127.0.0.1 --port 5000 --workers 1
```

Открыть http://127.0.0.1:5000, эксперимент `support-ticket-routing`, затем вкладку Models (`support-ticket-router`). Registry использует SQLite, а артефакты лежат в `runtime/mlflow_artifacts/`. У каждого нового запуска будет собственный run ID. В репозитории сохраняются небольшие JSON-отчеты исходных прогонов, а не сама рабочая база MLflow.

## Airflow

Airflow 2.10.5 устанавливается отдельно, чтобы его pinned dependencies не конфликтовали с MLflow. В корне проекта выполните:

```bash
python3.12 -m venv .venv-airflow
.venv-airflow/bin/pip install apache-airflow==2.10.5 \
  --constraint https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt

export AIRFLOW_HOME="$PWD/runtime/airflow"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags"
export PROJECT_PYTHON="$PWD/.venv/bin/python"
.venv-airflow/bin/airflow db migrate
.venv-airflow/bin/airflow dags list

# Если выполняли CLI выше, эти команды повторно используют его артефакты.
# Для независимого прогона замените run-name на уникальное имя.
.venv-airflow/bin/python -m scripts.run_dag --variant stable \
  --run-name approved-v1 --report runtime/airflow-stable.json
.venv-airflow/bin/python -m scripts.run_dag --variant baseline \
  --run-name blocked-baseline --report runtime/airflow-blocked.json
echo $?
.venv-airflow/bin/python -m scripts.run_dag --variant candidate \
  --run-name approved-v2 --report runtime/airflow-candidate.json
.venv-airflow/bin/python -m scripts.run_dag --variant candidate \
  --run-name approved-v2 --report runtime/airflow-repeat.json
```

Скрипт использует локальный `dag.test()`: задачи действительно выполняются Airflow и их состояния сохраняются в его metadata DB. В блокированном прогоне `validate` получает ошибку, `publish` остается `upstream_failed`. Для этого задания постоянно работающий scheduler не нужен. Если требуется UI, запустите `.venv-airflow/bin/airflow standalone` и откройте http://localhost:8080 с учетными данными из вывода Airflow; можно запустить DAG вручную с conf `{"variant":"candidate","run_name":"manual-v2"}`.

## API и откат

```bash
export LOG_FILE="$PWD/runtime/requests.jsonl"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

После запуска доступны `GET /health`, `GET /version`, `POST /predict`, OpenAPI на `/docs`.

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/version
curl -s -X POST http://127.0.0.1:8000/predict \
  -H 'Content-Type: application/json' \
  -d '{"text":"Забыл пароль от учетной записи"}'
python -m scripts.smoke
```

Ответ содержит `label`, `confidence`, `version` и `request_id`. Для пустого, слишком длинного, числового или иного невалидного текста возвращается 422, для большого тела 413; модель не вызывается. Ошибки inference возвращаются без traceback пользователю.

Чтобы откатить новый релиз, остановить uvicorn, переключить активный артефакт на предыдущий опубликованный и перезапустить процесс:

```bash
OLD=$(python -c 'import json; print(json.load(open("runtime/runs/approved-v1/publish.json"))["version"])')
python -m pipeline.cli activate --version "$OLD"
uvicorn app.main:app --host 127.0.0.1 --port 8000
# В другом терминале:
python -m scripts.smoke --version "$OLD"
```

Переключение проверяет SHA256 артефакта и атомарно записывает `active.json`. Возможен явный выбор версии через `RELEASE_VERSION`; если эта переменная установлена, она имеет приоритет над active.json. Для возврата к кандидату использовать версию из `runtime/runs/approved-v2/publish.json`.

## Docker и CI

После релиза модель и ее manifest лежат в `runtime/releases/`. Они не входят в образ: при старте монтируются read-only. Так один образ может обслуживать разные проверенные версии.

```bash
TAG=$(git rev-parse --short=12 HEAD)
docker build -t support-router:$TAG .
docker run --rm --name router -p 8000:8000 \
  -v "$PWD/runtime/releases:/app/runtime/releases:ro" support-router:$TAG
# В другом терминале:
python -m scripts.smoke
```

GitHub Actions (`.github/workflows/ci.yml`) запускает pytest, проверяет блокировку baseline и выпуск кандидата, собирает образ и проверяет HTTP-запросы к запущенному контейнеру. Срабатывает при push, pull request или ручном запуске, не требует дополнительных secrets. Номер тега образа в CI соответствует первым 12 символам SHA проверяемого commit. [Последний проверенный запуск](https://github.com/kromanov55/ml-lifecycle-project/actions/runs/50622999422) — success, фактический тег `support-router:d64a5f28e23f`.

## Наблюдение за качеством и безопасностью

Лог каждого HTTP-запроса содержит timestamp, request_id, status, latency_ms, версию, длину текста и предсказанный класс/уверенность (для успешно обработанных запросов). Текст заявки, заголовки и секреты не сохраняются. Лог можно направить в файл через LOG_FILE; контейнер пишет в stdout.

```bash
python -m scripts.log_summary runtime/requests.jsonl
```

При росте 5xx выше 5% на 20 последовательных запросах, p95 выше 100 мс либо изменении распределения классов проверяется недавний релиз. Порог выбран из допущений учебного локального сервиса, не из SLO реальной поддержки. В продуктивном сценарии оператор фиксирует исправленную категорию по request_id (без текста) и сравнивает разметку с прогнозом. При accuracy ниже 0.75 на последних 20 размеченных обращениях — приостановить автоматическую маршрутизацию, разобраться в ошибках, при подтвержденной регрессии вернуть предыдущий релиз и повторить smoke-test. До появления достаточного числа меток confidence и latency являются лишь косвенными индикаторами. Обращения с низкой уверенностью следует передавать на ручное распределение.

Ограничения: маленький учебный набор, четыре категории без класса «прочее», нет надежной калибровки вероятностей. Сценарий ухудшения — новые термины/опечатки или неправильные метки; baseline на том же eval дает пример неприемлемой версии. Для измерения реального качества нужен внешний набор реальных обезличенных заявок. Платная инфраструктура или модели не используются. Модель хранится локально, CPU; допустимый текст 3–500 символов, ограничение JSON 8 КБ. Не загружать чужие joblib-файлы (десериализация может выполнять код). Внешний доступ, аутентификация, rate limit и ограничение размера на reverse proxy находятся за рамками проекта.

## Частые проблемы

- `No such file active.json`: сначала выполнить допустимый run до publish.
- Gate вернул 2: это ожидаемое поведение для baseline; проверить `gate.json` и отчет, не обходить проверку.
- `run already exists with different inputs`: использовать другое имя запуска.
- Новая версия не появилась в API: перезапустить uvicorn/контейнер, проверить RELEASE_VERSION.
- Ошибка импорта Airflow: использовать отдельное окружение с constraints, проверять PROJECT_PYTHON.
- UI MLflow пуст: убедиться, что URI указывает на тот же runtime/mlflow.db.
- При запуске Docker закрыть локальный порт 8000; убедиться, что manifest и модель доступны контейнеру на чтение.

Подробные результаты и ограничения проверок — [паспорт проекта](project_passport.md).
