import argparse
import json

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--version")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=5, trust_env=False) as client:
        health = client.get("/health")
        version = client.get("/version")
        good = client.post("/predict", json={"text": "Забыл пароль от учетной записи"})
        bad = client.post("/predict", json={"text": " "})
        assert health.status_code == 200 and health.json()["status"] == "ok"
        assert version.status_code == good.status_code == 200
        assert good.json()["label"] == "access"
        assert bad.status_code == 422
        assert good.json()["request_id"] == good.headers["X-Request-ID"]
        assert good.json()["version"] == version.json()["version"]
        if args.version:
            assert version.json()["version"] == args.version
        print(json.dumps({"health": health.json(), "version": version.json()["version"],
                          "prediction": good.json(), "invalid_status": bad.status_code},
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
