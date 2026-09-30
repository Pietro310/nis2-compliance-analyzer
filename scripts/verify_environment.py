#!/usr/bin/env python3
"""Verify the local environment for the NIS2 Document Compliance platform.

Standard library only, so it can run before the backend venv exists.

    python3 scripts/verify_environment.py           # static checks
    python3 scripts/verify_environment.py --smoke   # + real embedding and LLM call

Exit code 0 if no check FAILED (warnings are allowed), 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_PYTHON = (3, 12)
MIN_FREE_GB = 20

OK, WARN, FAIL = "OK", "WARN", "FAIL"
_COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}
results: list[tuple[str, str, str]] = []


def report(status: str, name: str, detail: str = "") -> None:
    results.append((status, name, detail))
    color = _COLORS[status] if sys.stdout.isatty() else ""
    reset = "\033[0m" if color else ""
    print(f"  [{color}{status:4}{reset}] {name:<28} {detail}")


def load_env() -> dict[str, str]:
    """Minimal .env reader (KEY=VALUE, # comments). Real env vars take precedence."""
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k in env or k.isupper()})
    return env


def http_json(url: str, payload: dict | None = None, timeout: float = 5.0) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (local URLs only)
        return json.loads(resp.read().decode())


def norm(model: str) -> str:
    return model if ":" in model else f"{model}:latest"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--smoke", action="store_true", help="run a real embedding + LLM request")
    args = ap.parse_args()

    env = load_env()
    ollama_url = env.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    qdrant_url = env.get("QDRANT_URL", "http://localhost:6333").rstrip("/")
    llm_model = env.get("LLM_MODEL", "qwen3.5:9b")
    emb_model = env.get("EMBEDDING_MODEL", "qwen3-embedding:0.6b")
    collection = env.get("QDRANT_COLLECTION", "nis2_knowledge_base")
    data_dir = Path(env.get("DATA_DIR", "./data"))
    data_dir = data_dir if data_dir.is_absolute() else (ROOT / data_dir).resolve()

    print("\nSystem")
    report(OK if (ROOT / ".env").exists() else WARN, ".env", "found" if (ROOT / ".env").exists()
           else "missing: cp .env.example .env (defaults will be used)")
    py = sys.version_info
    report(OK if py >= MIN_PYTHON else FAIL, "Python", f"{platform.python_version()} (>= 3.12 required)")
    mach = platform.machine()
    report(OK if mach == "arm64" else WARN, "Architecture", f"{platform.system()} {mach}")
    try:
        mem = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
        gb = mem / 1024**3
        report(OK if gb >= 16 else WARN, "Memory", f"{gb:.0f} GB")
    except (ValueError, FileNotFoundError):
        report(WARN, "Memory", "could not determine")
    free_gb = shutil.disk_usage(ROOT).free / 1024**3
    report(OK if free_gb >= MIN_FREE_GB else WARN, "Free disk space", f"{free_gb:.0f} GB (>= {MIN_FREE_GB} advised)")

    venv_py = ROOT / "backend" / ".venv" / "bin" / "python"
    if venv_py.exists():
        r = subprocess.run([str(venv_py), "-c", "import fastapi, qdrant_client, sqlalchemy, pydantic_settings"],
                           capture_output=True, text=True)
        report(OK if r.returncode == 0 else FAIL, "Backend venv", "dependencies importable" if r.returncode == 0
               else "missing deps: backend/.venv/bin/pip install -r backend/requirements-dev.txt")
    else:
        report(WARN, "Backend venv", "not created: cd backend && python3 -m venv .venv")

    node = shutil.which("node")
    if node:
        v = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        major = int(v.lstrip("v").split(".")[0]) if v else 0
        report(OK if major >= 20 else WARN, "Node.js", f"{v} (>= 20 advised)")
    else:
        report(FAIL, "Node.js", "not found (required for the frontend)")
    report(OK if (ROOT / "frontend" / "node_modules").exists() else WARN, "Frontend deps",
           "installed" if (ROOT / "frontend" / "node_modules").exists() else "run: cd frontend && npm install")

    print("\nData directories")
    for sub in ("knowledge_base", "uploads", "processed", "reports", "temp"):
        d = data_dir / sub
        if not d.exists():
            try:
                d.mkdir(parents=True, exist_ok=True)
                report(OK, f"data/{sub}", "created")
            except OSError as exc:
                report(FAIL, f"data/{sub}", f"cannot create: {exc}")
            continue
        writable = os.access(d, os.W_OK | os.X_OK)
        report(OK if writable else FAIL, f"data/{sub}", "writable" if writable else "NOT writable")
    qs = ROOT / "qdrant_storage"
    report(OK if qs.exists() and os.access(qs, os.W_OK) else FAIL, "qdrant_storage/", str(qs))

    print("\nOllama")
    ollama_ok = False
    try:
        ver = http_json(f"{ollama_url}/api/version", timeout=3)["version"]
        report(OK, "Ollama server", f"{ollama_url} v{ver}")
        ollama_ok = True
    except (urllib.error.URLError, OSError, KeyError) as exc:
        report(FAIL, "Ollama server", f"{ollama_url} unreachable ({exc}). Start it: `ollama serve` "
               "or open the Ollama app")
    if ollama_ok:
        installed = {norm(m["name"]) for m in http_json(f"{ollama_url}/api/tags").get("models", [])}
        for label, model in (("LLM model", llm_model), ("Embedding model", emb_model)):
            present = norm(model) in installed
            report(OK if present else FAIL, label, model if present else f"{model} missing: ollama pull {model}")

    print("\nQdrant")
    try:
        info = http_json(f"{qdrant_url}/", timeout=3)
        report(OK, "Qdrant server", f"{qdrant_url} v{info.get('version', '?')}")
        try:
            c = http_json(f"{qdrant_url}/collections/{collection}", timeout=3)["result"]
            report(OK, "Collection", f"{collection}: {c.get('points_count', 0)} points")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                report(WARN, "Collection", f"{collection} not created yet (created at first KB indexing)")
            else:
                raise
    except (urllib.error.URLError, OSError) as exc:
        report(FAIL, "Qdrant server", f"{qdrant_url} unreachable ({exc}). Start it: docker compose up -d qdrant")

    if args.smoke and ollama_ok:
        print("\nSmoke test (real inference, may take a while on first load)")
        try:
            t = time.perf_counter()
            r = http_json(f"{ollama_url}/api/embed",
                          {"model": emb_model, "input": ["Gestione degli accessi privilegiati"]}, timeout=120)
            dim = len(r["embeddings"][0])
            report(OK, "Embedding", f"dimension={dim} in {time.perf_counter() - t:.1f}s")
        except Exception as exc:  # noqa: BLE001
            report(FAIL, "Embedding", str(exc))
        try:
            t = time.perf_counter()
            r = http_json(f"{ollama_url}/api/chat", {
                "model": llm_model, "stream": False, "think": False,
                "messages": [{"role": "user", "content": "Rispondi solo con la parola: pronto"}],
                "options": {"num_ctx": 2048, "temperature": 0},
            }, timeout=600)
            answer = r["message"]["content"].strip()[:60]
            report(OK, "LLM chat", f"'{answer}' in {time.perf_counter() - t:.1f}s")
        except Exception as exc:  # noqa: BLE001
            report(FAIL, "LLM chat", str(exc))

    fails = sum(1 for s, *_ in results if s == FAIL)
    warns = sum(1 for s, *_ in results if s == WARN)
    print(f"\nResult: {len(results) - fails - warns} ok, {warns} warnings, {fails} failures\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
