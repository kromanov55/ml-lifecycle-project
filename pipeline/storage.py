import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}\Z")


def runtime_dir() -> Path:
    return Path(os.getenv("RUNTIME_DIR", ROOT / "runtime")).resolve()


def safe_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise ValueError("invalid run/release name")
    return name


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Не оставляем наполовину записанный указатель на релиз.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     delete=False) as f:
        temp = Path(f.name)
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    temp.chmod(0o644)
    temp.replace(path)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def release_dir(version: str) -> Path:
    return runtime_dir() / "releases" / safe_name(version)


def load_manifest(version: str) -> dict:
    path = release_dir(version)
    manifest = read_json(path / "manifest.json")
    if manifest["version"] != version:
        raise ValueError("release manifest mismatch")
    if sha256(path / "model.joblib") != manifest["model_sha256"]:
        raise ValueError("release artifact checksum mismatch")
    return manifest


def activate(version: str) -> None:
    load_manifest(version)
    write_json(runtime_dir() / "releases" / "active.json", {"version": version})
