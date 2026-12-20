import csv
import json
from pathlib import Path

import joblib
import pytest
from fastapi.testclient import TestClient

from app.main import app
from pipeline.models import build_model
from pipeline.storage import activate, release_dir, sha256, write_json

ROOT = Path(__file__).parents[1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("RELEASE_VERSION", raising=False)
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "requests.jsonl"))
    with (ROOT / "data/train.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    model = build_model("candidate").fit([r["text"] for r in rows], [r["label"] for r in rows])
    out = release_dir("test-v1")
    out.mkdir(parents=True)
    joblib.dump(model, out / "model.joblib")
    write_json(out / "manifest.json", {"version": "test-v1",
                                     "model_sha256": sha256(out / "model.joblib")})
    activate("test-v1")
    with TestClient(app) as service:
        yield service


def test_health_and_version(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/version").json()["version"] == "test-v1"


def test_prediction_and_safe_log(client, tmp_path):
    text = "Забыл пароль от учетной записи"
    response = client.post("/predict", json={"text": text})
    assert response.status_code == 200
    data = response.json()
    assert data["label"] == "access"
    assert 0 <= data["confidence"] <= 1
    assert data["version"] == "test-v1"
    assert data["request_id"] == response.headers["X-Request-ID"]
    raw = (tmp_path / "requests.jsonl").read_text()
    assert text not in raw
    event = json.loads(raw.splitlines()[-1])
    assert event["request_id"] == data["request_id"]
    assert event["input_chars"] == len(text)
    assert event["status"] == 200
    assert event["version"] == "test-v1"


@pytest.mark.parametrize("payload", [
    {"text": "   "}, {"text": 42}, {"text": "x"*501}, {"text": "abc\x00def"}, {},
    {"text": "valid text", "unknown": "secret"},
])
def test_invalid_never_infers(client, payload, monkeypatch):
    def unexpected(*args):
        pytest.fail("model invoked for invalid request")
    monkeypatch.setattr(app.state.model, "predict", unexpected)
    response = client.post("/predict", json=payload)
    assert response.status_code == 422
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert "secret" not in response.text


def test_large_body_rejected(client):
    assert client.post("/predict", json={"text": "x" * 10000}).status_code == 413


def test_release_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    path = release_dir("bad")
    path.mkdir(parents=True)
    (path / "model.joblib").write_text("bad content")
    write_json(path / "manifest.json", {"version": "bad", "model_sha256": "wrong"})
    with pytest.raises(ValueError, match="checksum"):
        activate("bad")
    assert not (tmp_path / "releases/active.json").exists()
