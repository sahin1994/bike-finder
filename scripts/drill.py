"""Breaks things in the cluster on purpose, while a pretend visitor keeps asking for the city.

    uv run python scripts/drill.py              all of them, about eight minutes
    uv run python scripts/drill.py release      only one: copy, release, busy, storage or computer

Only touches the cluster from scripts/cluster.py, never `make up`.
"""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from urllib.error import URLError
from urllib.request import urlopen

import cluster
from cluster import ADDRESS, kubectl


class Visitor:
    """Asks ten times a second, always as a new visitor, and remembers what went wrong."""

    def __enter__(self):
        self.asked, self.failed, self._stop = 0, [], Event()
        self._pool = ThreadPoolExecutor(20)  # a slow answer must not stop the next question
        self._thread = Thread(target=self._keep_asking)
        self._thread.start()
        return self

    def _keep_asking(self) -> None:
        while not self._stop.wait(0.1):
            self.asked += 1
            self._pool.submit(self._ask)

    def _ask(self) -> None:
        asked = time.monotonic()
        try:
            urlopen(f"{ADDRESS}/api/city", timeout=10).read()
        except (URLError, OSError):
            self.failed.append(asked)

    def __exit__(self, *_) -> None:
        self._stop.set()
        self._thread.join()
        self._pool.shutdown()

    def says(self) -> str:
        if not self.failed:
            return f"{self.asked} questions, all answered"
        trouble = max(self.failed) - min(self.failed)
        return f"{self.asked} questions, {len(self.failed)} without an answer, in {trouble:.0f} s"


def wait_for(check, seconds: int) -> float:
    """How long it took until this was true."""
    start = time.monotonic()
    while not check():
        if time.monotonic() - start > seconds:
            raise SystemExit(f"This did not happen within {seconds} seconds.")
        time.sleep(1)
    return time.monotonic() - start


def ready(kind: str, name: str) -> int:
    return int(kubectl("get", kind, name, "-o", "jsonpath={.status.readyReplicas}") or 0)


def everything_ready() -> bool:
    answer = kubectl("get", "deployments,statefulsets", "-o", "json")
    return all(cluster.is_ready(program) for program in json.loads(answer)["items"])


# ---------- What can go wrong ----------


def copy() -> str:
    """One copy of the app is killed, without a goodbye"""
    pods = json.loads(kubectl("get", "pods", "-l", "name=app", "-o", "json"))["items"]
    # Not one that is already leaving after a release
    names = [p["metadata"]["name"] for p in pods if "deletionTimestamp" not in p["metadata"]]
    kubectl("delete", "pod", names[0], "--grace-period=0", "--force")
    wait_for(lambda: ready("deploy", "app") < len(names), 20)  # Kubernetes has noticed
    took = wait_for(lambda: ready("deploy", "app") >= len(names), 120)
    return f"a new copy was ready after {took:.0f} s"


def release() -> str:
    """A version that cannot start is released"""
    good = cluster.GOOD.read_text()
    broken = good.replace("bike_finder.api:create_app", "bike_finder.api:no_such_thing")
    start = time.monotonic()
    if broken == good or cluster.release(broken):
        raise SystemExit("The broken version was not noticed.")
    return f"noticed and taken back in {time.monotonic() - start:.0f} s"


def busy() -> str:
    """Many visitors come at once"""
    stop = time.monotonic() + 75

    def many():
        while time.monotonic() < stop:
            try:
                urlopen(f"{ADDRESS}/api/city", timeout=20).read()
            except (URLError, OSError):
                time.sleep(0.1)  # the visitor below does the counting

    with ThreadPoolExecutor(12) as crowd:
        for _ in range(12):
            crowd.submit(many)
        took = wait_for(lambda: ready("deploy", "app") >= 3, 75)
    return f"a third copy was ready after {took:.0f} s"


def storage() -> str:
    """Kafka and the database are killed"""
    before = kubectl("get", "pod", "kafka-0", "-o", "jsonpath={.metadata.uid}")
    kubectl("delete", "pod", "kafka-0", "db-0", "--grace-period=0", "--force")
    wait_for(lambda: kubectl("get", "pod", "kafka-0", "-o", "jsonpath={.metadata.uid}",
                             quiet=True) not in ("", before), 60)  # fmt: skip
    return f"everything was ready after {wait_for(everything_ready, 240):.0f} s"


def computer() -> str:
    """One of the two computers goes away, with one copy of the app and Redis"""
    node, other = "k3d-bikes-agent-0", "k3d-bikes-server-0"
    kubectl("cordon", other)  # nothing new there, so Redis has to move to the first one
    kubectl("delete", "pod", "-l", "name=redis")
    wait_for(everything_ready, 60)
    kubectl("uncordon", other)
    cluster.run("docker", "stop", "--time", "0", node)

    def noticed() -> bool:
        query = "jsonpath={.status.conditions[?(@.type=='Ready')].status}"
        return kubectl("get", "node", node, "-o", query) != "True"

    def moved() -> bool:
        lines = kubectl(
            *["get", "pods", "--no-headers", "--field-selector", "status.phase=Running"],
            *["-o", "custom-columns=:.spec.nodeName,:.metadata.labels.name"],
        )
        here = {line.split()[1] for line in lines.splitlines() if node not in line}
        return len(here) == 12 and everything_ready()

    try:
        noticing = wait_for(noticed, 120)
        took = noticing + wait_for(moved, 240)
    finally:
        cluster.run("docker", "start", node)
        kubectl("wait", "--for=condition=Ready", f"node/{node}", "--timeout=90s")
    kubectl("rollout", "restart", "deployment/app")  # so it lives on both computers again
    return f"noticed after {noticing:.0f} s, and all its work had moved after {took:.0f} s"


DRILLS = (copy, release, busy, storage, computer)


def main() -> None:
    wanted = sys.argv[1:] or [drill.__name__ for drill in DRILLS]
    if not cluster.works(10):
        raise SystemExit("The cluster is off. Start it with `make cluster`.")
    for drill in DRILLS:
        if drill.__name__ not in wanted:
            continue
        print(f"\n{drill.__doc__}")
        with Visitor() as visitor:
            time.sleep(3)
            result = drill()
            time.sleep(5)
        print(f"  {result}\n  {visitor.says()}")
        wait_for(everything_ready, 240)
        time.sleep(10)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except subprocess.SubprocessError as problem:
        raise SystemExit(f"{problem}") from problem
