import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import joblib
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.schema import Prediction, Ticket
from pipeline.storage import load_manifest, read_json, release_dir, runtime_dir

logger = logging.getLogger("support_router")
logger.setLevel(logging.INFO)
logger.propagate = False
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("%(message)s"))
logger.addHandler(handler)


def log_event(event: dict) -> None:
    line = json.dumps(event, ensure_ascii=False)
    logger.info(line)
    if os.getenv("LOG_FILE"):
        path = Path(os.environ["LOG_FILE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError:
            logger.warning("could not write request log file")


@asynccontextmanager
async def lifespan(app: FastAPI):
    version = os.getenv("RELEASE_VERSION") or read_json(
        runtime_dir() / "releases" / "active.json")["version"]
    app.state.manifest = load_manifest(version)
    app.state.model = joblib.load(release_dir(version) / "model.joblib")
    yield


app = FastAPI(title="Support ticket router", lifespan=lifespan)


@app.middleware("http")
async def request_log(request: Request, call_next):
    request.state.request_id = uuid4().hex
    start = time.perf_counter()
    try:
        # Не позволяем разбирать произвольно большие JSON-запросы.
        if request.method == "POST":
            content_length = request.headers.get("content-length", "0")
            if (content_length.isdigit() and int(content_length) > 8192
                    or len(await request.body()) > 8192):
                response = JSONResponse(status_code=413,
                                        content={"detail": "request too large"})
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
    except Exception:
        response = JSONResponse(status_code=500, content={"detail": "internal error"})
    response.headers["X-Request-ID"] = request.state.request_id
    log_event({
        "request_id": request.state.request_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "endpoint": request.url.path if request.url.path in {"/health", "/version", "/predict"} else "other",
        "status": response.status_code,
        "latency_ms": round((time.perf_counter() - start) * 1000, 3),
        "version": app.state.manifest["version"],
        "input_chars": getattr(request.state, "input_chars", None),
        "label": getattr(request.state, "label", None),
        "confidence": getattr(request.state, "confidence", None),
    })
    return response


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    # Не возвращаем введенный пользователем текст, в том числе в ответе об ошибке.
    return JSONResponse(status_code=422, content={"detail": "text must be a string of 3–500 characters",
                                                  "request_id": request.state.request_id})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/version")
def version():
    return app.state.manifest


@app.post("/predict", response_model=Prediction)
def predict(ticket: Ticket, request: Request):
    model = app.state.model
    request.state.input_chars = len(ticket.text)
    label = str(model.predict([ticket.text])[0])
    confidence = round(float(max(model.predict_proba([ticket.text])[0])), 4)
    request.state.label = label
    request.state.confidence = confidence
    return Prediction(label=label, confidence=confidence,
                      version=app.state.manifest["version"], request_id=request.state.request_id)
