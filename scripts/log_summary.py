import argparse
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.log.read_text().splitlines() if line.strip()]
    summary = {}
    for version in sorted({row["version"] for row in rows}):
        subset = [row for row in rows if row["version"] == version and row["endpoint"] == "/predict"]
        if not subset:
            continue
        times = sorted(row["latency_ms"] for row in subset)
        summary[version] = {
            "requests": len(subset),
            "status_counts": dict(Counter(row["status"] for row in subset)),
            "p50_ms": round(median(times), 3),
            "p95_ms": times[math.ceil(.95 * len(times)) - 1],
            "server_error_rate": sum(row["status"] >= 500 for row in subset) / len(subset),
        }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
