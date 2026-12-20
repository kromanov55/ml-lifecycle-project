# Паспорт проекта

**Проект:** маршрутизация заявок первой линии IT-поддержки, версия `candidate-25bdeecf1b` (Registry v2). Вариант В — обычная ML-модель, обученная локально. Пользователь — оператор поддержки, который получает рекомендованную очередь, а не готовое решение проблемы.

## Версии и данные

- Репозиторий: https://github.com/kromanov55/ml-lifecycle-project; в случае архивной передачи история включена в архив.
- Commit исходных экспериментов: `44cbeeffbe1da4105dd45bb7fd40fbd1d5190e3c` (рабочая директория без изменений при каждом prepare). Последующие коммиты содержат инструкции, исправление smoke-клиента и синтаксиса CI, подтверждения запусков; код модели и eval не изменены.
- Python 3.12.16; scikit-learn 1.6.1, numpy 2.2.6, scipy 1.15.3, MLflow 2.22.1, Airflow 2.10.5, FastAPI 0.115.12, joblib 1.5.1. Полный состав в requirements.lock.txt; отдельное окружение Airflow.
- Данные v1.0: 88 синтетических русскоязычных заявок, по 22 на каждую из 4 очередей. Train SHA256: `24f8210be4e816839f1095d733bac8db132e4c3c5f9e90c0d5912acbbd2dc9bc`. Данные составлены для учебной задачи, без реальных обращений.
- Eval v1.0: 16 размеченных обращений (8 обычных и 8 пограничных), 4 невалидных. SHA256: `6cf4844228e7879eba321a8c153bd77c2cdbef10f560df82d76d480e83dd7f13`. Проверяется отсутствие точных дублей с train.
- Признаки: word-tfidf-v1, word-char-tfidf-v2, char-tfidf-v3. Логистическая регрессия, seed 42, max_iter=500, C=1 для baseline и candidate, C=2 для stable. Кандидат использует char_wb (3,4), lowercase и sublinear_tf.

## Оценка

Основной критерий — accuracy на 16 валидных запросах, gate: минимум 0,75 (12 из 16) и 100% отклоненных невалидных запросов. Порог зафиксирован в policy.json до экспериментов. На всех трех конфигурациях набор и критерий одинаковы.

| Конфигурация | Верно | Accuracy | F1 macro | Невалидные отклонены | Gate |
|---|---:|---:|---:|---:|---|
| baseline, слова | 10/16 | 0,625 | 0,632 | 4/4 | blocked |
| stable, слова + символы | 13/16 | 0,8125 | 0,812 | 4/4 | passed |
| candidate, символы | 15/16 | 0,9375 | 0,937 | 4/4 | passed |

По сравнению с baseline точность выросла на 31,25 п.п. На этом наборе одни символьные признаки оказались лучше объединения слов и символов. При добавлении символьных признаков становится проще обрабатывать русские словоформы и сокращения. Это результат сравнения конфигураций на фиксированном учебном eval, не независимая оценка на реальных данных.

**Ошибки:**

- e05 «Отваливается впн и соединение приходится поднимать заново» — network, baseline выбрал hardware. Слово «впн» не совпало с распространенным в train «VPN», также мало общих слов с примерами сетевых проблем. Обе последующие версии дают network. Это гипотеза о причине, а не доказанная атрибуция признаков.
- e10 «Батарейка разряжается за десять минут» — hardware, baseline и stable дали network. В train характерные формулировки «батарея», «заряд»; словоформа отличается. Candidate восстановил hardware.
- e15 «В презентации сломалось форматирование» — software, итоговый candidate дал access (baseline — hardware). В train мало примеров форматирования, абстрактное «сломалось» не указывает на конкретное приложение. Для исправления нужны новые размеченные примеры задач редакторов/презентаций, причем новый независимый набор для оценки улучшения.

Матрицы ошибок, подробности предсказаний по всем ID и метрики: [baseline](artifacts/baseline/report.json), [stable](artifacts/stable/report.json), [candidate](artifacts/candidate/report.json).

## MLflow и пайплайн

MLflow experiment `support-ticket-routing`, ID 1. Модель Registry: `support-ticket-router`.

| Run | ID | Registry |
|---|---|---|
| blocked-baseline | `f8def8b27f0342c29f70311d5a23259e` | отсутствует, gate не пройден |
| approved-v1 | `c173dbe3427e41b494a9c84e303c552d` | v1, READY |
| approved-v2 | `25bdeecf1b864a93a744c0e516f4dc04` | v2, READY, выбран |

Реальный вывод клиента MLflow: [mlflow-export.json](artifacts/mlflow-export.json). В run сохраняются параметры, метрики, теги с commit, SHA и версией eval, снимки входов, lineage и модель. Хеш joblib выбранного релиза: `51be4ea3c1ded304fd04ae864b0fa8dc23d19602df38f0aab326780b11cf61d2`. Манифест: [publish.json](artifacts/candidate/publish.json). Структурированный лог реального HTTP-запроса, связанный с релизом, находится в [requests.jsonl](artifacts/service/requests.jsonl), request_id `215d55d8d1e34670a603cc409106ada1`.

Шаги: prepare (входы и метаданные) → evaluate (обучение, score, MLflow run) → validate (gate) → publish (Registry, локальная версия, active). В DAG `ticket_lifecycle` реально выполнены:

| Запуск Airflow | Состояние | prepare | evaluate | validate | publish |
|---|---|---|---|---|---|
| [stable](artifacts/airflow/airflow-stable.json) | success | success | success | success | success |
| [baseline](artifacts/airflow/airflow-blocked.json) | failed | success | success | failed | upstream_failed |
| [candidate](artifacts/airflow/airflow-candidate.json) | success | success | success | success | success |
| [повтор candidate](artifacts/airflow/airflow-repeat.json) | success | success | success | success | success |

Повтор использовал тот же run ID и Registry v2, активная версия осталась прежней. Подтверждение — [repeat-output.txt](artifacts/airflow/repeat-output.txt). Запуски выполнены через локальный `dag.test()`, без постоянного scheduler. На первом тестовом запуске выявилась несовместимая версия SQLAlchemy; зависимость закреплена на 2.0.40, затем DAG успешно повторен.

## Сервис, тесты, выпуск

`POST /predict` — категория, уверенность, version, request_id; `GET /health`, `GET /version`. Пустой и поврежденный текст дают 422, тело сверх лимита — 413, модель не вызывается на невалидном вводе. Настройки через переменные окружения.

- 13 тестов pytest прошли (API, невалидные входы, gate, проверка хеша release). Локальный smoke прошел на реально поднятом uvicorn. Проверка повторена на чистом локальном клоне с новым venv: зависимости, 13 тестов, блокировка baseline и выпуск candidate, smoke. [Вывод](artifacts/clean-check.txt).
- GitHub Actions: [успешный запуск Model checks #2](https://github.com/kromanov55/ml-lifecycle-project/actions/runs/50622999422), commit `d64a5f28e23fe8e4d36c53f2b9a82c19e63b6249`. На GitHub runner прошли установка зависимостей, все 13 тестов, блокировка baseline и выпуск candidate с accuracy 0,9375. Docker-образ `support-router:d64a5f28e23f` собран; контейнер с read-only артефактами ответил на /health, /version и /predict (200), пустой ввод отклонен (422). [Вывод CI](artifacts/ci-check.txt). Образ собирается в CI, не публикуется в контейнерный Registry.
- Откат действительно выполнен: с [candidate v2](artifacts/service/smoke-candidate.json) на [stable v1](artifacts/service/smoke-rollback.json) путем переключения active.json и рестарта, затем [возвращен v2](artifacts/service/smoke-restored.json). Все три smoke-теста: health=ok, маршрут access, правильная версия, запрос с пустым вводом — 422.

## Эксплуатация

Для candidate — 10 проверочных запросов /predict, 6 ответов 200 и 4 ожидаемых 422, p50=1,713 мс, p95=4,33 мс, 5xx=0. Для stable — 2 запроса, один 200 и один 422, p95=4,899 мс. Это малая локальная выборка, не нагрузочное тестирование. [Сводка](artifacts/service/log-summary.json). Размер candidate joblib: 53 627 байт. Среднее время eval на CPU (включая валидацию и inference): 0,459 мс/случай. Платных вызовов нет; обучение и inference локальные.

Если на 20 последовательных запросах 5xx >5% или p95 >100 мс, проверить логи по версии, доступность артефакта, повторить smoke; при подтвержденной регрессии откатить релиз. Истинная очередь после выпуска появляется у оператора: собираются исправления категории по request_id, сравниваются с логом. При accuracy <0,75 на 20 размеченных заявках проверяется новая версия в ручном режиме, затем при необходимости откат. Baseline иллюстрирует сценарий снижения качества и блокируется до публикации.

Проверка риска: запрос с NUL, слишком длинные или пустые входы были отклонены. Сырые тексты запросов в логах и ошибках отсутствуют. Joblib загружается только из доверенной папки релизов. Ограничения: маленький синтетический набор, четыре класса, возможны неоднозначные заявки и новые термины; нужна ручная маршрутизация при низкой уверенности. Настоящие данные и токены не используются.

Инструкции повтора — README.md; сохраненные JSON-отчеты относятся к фактически проведенным прогонам, а новые запускаемые эксперименты будут иметь собственные ID.
