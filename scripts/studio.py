"""Starts and stops the studio: MLflow and Dagster, where new versions of the models are made.

They run on this computer and not in Docker, because Docker on a Mac cannot use the graphics chip,
and our network trains on it. `make studio` and `make down` call this.

    uv run python scripts/studio.py start | stop
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).parents[1]
DATA = Path(os.environ.get("BF_DATA", ROOT / "data"))
HOME = DATA / "studio"
MLFLOW, DAGSTER = (os.environ.get(f"BF_{name}_PORT", port) for name, port in
                   {"MLFLOW": "5065", "DAGSTER": "3080"}.items())  # fmt: skip

SETTINGS = """\
# Written by scripts/studio.py. One training at a time, but going live never waits for it.
concurrency:
  runs:
    tag_concurrency_limits:
      - { key: dagster/job_name, value: retrain, limit: 1 }
telemetry: { enabled: false }
"""

# MLflow's server needs an older pandas than we do, so it gets its own set of libraries
PROGRAMS = {
    "mlflow": [
        *["uvx", "--python", "3.12", "--from", "mlflow==3.19.0", "mlflow", "server"],
        *["--host", "127.0.0.1"],
        *["--port", MLFLOW, "--workers", "1"],
        *["--backend-store-uri", f"sqlite:///{HOME}/mlflow.db"],
        *["--artifacts-destination", f"{HOME}/models"],
        "--allowed-hosts",
        f"127.0.0.1:{MLFLOW},localhost:{MLFLOW},host.docker.internal:{MLFLOW}",
    ],
    "dagster": [
        str(Path(sys.executable).with_name("dagster")),
        *f"dev -m bike_finder.pipeline -h 127.0.0.1 -p {DAGSTER}".split(),
    ],
}
READY = {
    "mlflow": f"http://127.0.0.1:{MLFLOW}/health",
    "dagster": f"http://127.0.0.1:{DAGSTER}/server_info",
}


def answers(name: str) -> bool:
    try:
        return urlopen(READY[name], timeout=2).status == 200
    except (URLError, OSError):
        return False


def start(name: str) -> None:
    if answers(name):
        print(f"{name} already runs")
        return
    with (HOME / f"{name}.log").open("w") as log:
        program = subprocess.Popen(
            PROGRAMS[name],
            cwd=ROOT,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            start_new_session=True,  # it keeps running when this window closes
            env={
                **os.environ,
                "BF_DATA": str(DATA),
                "BF_MLFLOW": f"http://127.0.0.1:{MLFLOW}",
                "DAGSTER_HOME": str(HOME / "dagster"),
                # Ten helpers of MLflow that we do not need, and that take 2 GB of memory
                "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false",
            },
        )
    (HOME / f"{name}.pid").write_text(str(program.pid))
    for _ in range(180):
        if answers(name):
            print(f"{name} runs")
            return
        if program.poll() is not None:
            break
        time.sleep(1)
    sys.exit(f"{name} did not start. The reason is in {HOME / f'{name}.log'}")


def stop(name: str) -> None:
    note = HOME / f"{name}.pid"
    if not note.exists():
        return
    pid = int(note.read_text())
    # After a restart of the computer the number may belong to another program
    running = subprocess.run(
        ["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True
    ).stdout
    if name in running:
        os.killpg(pid, signal.SIGTERM)
        for _ in range(30):
            if not answers(name):
                break
            time.sleep(0.5)
        print(f"{name} stopped")
    note.unlink()


def main() -> None:
    if sys.argv[1:] == ["stop"]:
        stop("dagster")
        stop("mlflow")
        return
    (HOME / "dagster").mkdir(parents=True, exist_ok=True)
    (HOME / "dagster" / "dagster.yaml").write_text(SETTINGS)
    start("mlflow")
    first = [sys.executable, "-m", "bike_finder.registry"]
    address = {"BF_DATA": str(DATA), "BF_MLFLOW": f"http://127.0.0.1:{MLFLOW}"}
    subprocess.run(first, check=True, env={**os.environ, **address})
    start("dagster")


if __name__ == "__main__":
    main()
