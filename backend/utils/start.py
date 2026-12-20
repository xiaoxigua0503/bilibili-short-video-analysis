"""Start PostgreSQL and the read-only web app; collection runs separately."""

import signal
import subprocess
import sys
import time

from backend.config import ROOT, settings


def main():
    if not (ROOT / "frontend/dist/index.html").exists():
        raise SystemExit(
            "请先运行 npm ci --prefix frontend && npm run build --prefix frontend"
        )
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait", "--no-recreate"],
        cwd=ROOT,
        check=True,
    )
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            settings.api_host,
            "--port",
            str(settings.api_port),
        ],
        cwd=ROOT,
    )
    print(f"短视频数据分析：http://{settings.api_host}:{settings.api_port}", flush=True)
    try:
        while not stopping and child.poll() is None:
            time.sleep(0.5)
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if child.returncode and not stopping:
        raise SystemExit(child.returncode)


if __name__ == "__main__":
    main()
