# Сохраненные результаты

Эти файлы получены при локальном выполнении проекта и проверке GitHub Actions 20 декабря 2026 года.

- baseline, stable, candidate: снимки prepare, evaluate, отчеты eval и решение gate; publish только у прошедших проверку версий.
- mlflow-export.json: данные из MLflow Tracking и Model Registry через MlflowClient.
- airflow: состояние DAG run и его task instances, сохраненное скриптом scripts/run_dag.py, а также строки вывода повторного и заблокированного запуска.
- service: фактические ответы smoke-тестов трех запусков uvicorn (релиз, rollback, возврат к v2), безопасные request logs и сводка.

Базы MLflow/Airflow и модельные бинарники не коммитятся: после клонирования они создаются командами README. Это также позволяет проверить проект без заранее созданного окружения. - ci-check.txt: [успешная проверка GitHub Actions](https://github.com/kromanov55/ml-lifecycle-project/actions/runs/50622999422) (тесты, оба сценария gate, сборка Docker-образа, smoke-test в контейнере).
