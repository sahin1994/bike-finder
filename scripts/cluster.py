"""Bike Finder in Kubernetes, in a small cluster inside Docker on this computer.

It runs next to `make up` and shares nothing with it but MLflow and Dagster: it has its own Kafka,
its own database and its own recordings.

    uv run python scripts/cluster.py start      make the cluster if there is none, then release
    uv run python scripts/cluster.py release    build, bring to the cluster, check, or take back
    uv run python scripts/cluster.py stop       pause it, the data stays
"""

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).parents[1]
HOME = ROOT / "data" / "cluster"  # not in Git
CLUSTER, REGISTRY = "bikes", "bikes-registry"
ADDRESS = "http://localhost:8075"
K3S = "rancher/k3s:v1.36.8-k3s1"
IMAGES = {"bike-finder": "collector", "bike-finder-models": "predictor-arrivals",
          "bike-finder-app": "app"}  # fmt: skip
GOOD = HOME / "last-good.yaml"  # what to go back to
# Its own key file, so your other clusters and your kubectl settings stay as they are
KEY = HOME / "key.yaml"
SURROUNDINGS = {**os.environ, "KUBECONFIG": str(KEY)}


def run(*command: str, text: str | None = None, quiet: bool = False) -> str:
    """Runs a command and returns what it says. Stops with its message when it fails."""
    done = subprocess.run(
        command, input=text, capture_output=True, text=True, cwd=ROOT, env=SURROUNDINGS
    )
    if done.returncode and not quiet:
        raise SystemExit(f"{' '.join(command[:6])} failed:\n{done.stderr[-2000:]}")
    return done.stdout.strip()


def kubectl(*command: str, **options) -> str:
    return run("kubectl", "-n", "bikes", *command, **options)


def apply(description: str, *only: str) -> None:
    """On the server's side, so things that Kubernetes made itself are changed, not made twice."""
    kubectl("apply", "--server-side", "--force-conflicts", *only, "-f", "-", text=description)


# ---------- The cluster itself ----------


def make_cluster() -> None:
    """Two computers, as far as Kubernetes knows: `server` has the disks, `agent` helps."""
    for tool in ("k3d", "kubectl"):
        if not shutil.which(tool):
            raise SystemExit(f"Please install {tool} first: brew install {tool}")
    HOME.mkdir(parents=True, exist_ok=True)
    known = [cluster["name"] for cluster in json.loads(run("k3d", "cluster", "list", "-o", "json"))]
    if CLUSTER in known:
        run("k3d", "cluster", "start", CLUSTER, "--wait")
    else:
        print("Making the cluster. The first time takes some minutes.")
        run(
            *["k3d", "cluster", "create", CLUSTER, "--image", K3S, "--agents", "1", "--wait"],
            *["--port", "127.0.0.1:8075:80@loadbalancer", "--api-port", "127.0.0.1:6550"],
            *["--registry-create", f"{REGISTRY}:127.0.0.1:5070"],
            *["--k3s-node-label", "disks=here@server:0"],
            "--kubeconfig-update-default=false",
        )
    KEY.write_text(run("k3d", "kubeconfig", "get", CLUSTER))
    KEY.chmod(0o600)
    run("kubectl", "apply", "-f", "k8s/cluster/front-door.yaml")


def make_password() -> None:
    """The password of the database exists only inside the cluster."""
    apply((ROOT / "k8s/base/namespace.yaml").read_text())
    if not kubectl("get", "secret", "db", "--ignore-not-found"):
        manifest = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "db"},
            "stringData": {"password": secrets.token_hex(24)},
        }
        kubectl("create", "-f", "-", text=json.dumps(manifest))


# ---------- A release ----------


def push_images() -> dict[str, str]:
    """Builds the images and brings them to the cluster. Their names say what is in them."""
    print("Building")
    run("docker", "compose", "build", *IMAGES.values())
    names = {}
    for image in IMAGES:
        content = run("docker", "image", "inspect", image, "--format", "{{.Id}}")
        tag = content.removeprefix("sha256:")[:12]
        names[image] = f"{image}:{tag}"
        run("docker", "tag", image, f"localhost:5070/{names[image]}")
        run("docker", "push", "--quiet", f"localhost:5070/{names[image]}")
        run("docker", "image", "rm", f"localhost:5070/{names[image]}", quiet=True)  # only the name
    return names


def describe(names: dict[str, str]) -> str:
    """All files in k8s/ as one text, with the exact images of this release."""
    text = run("kubectl", "kustomize", "--load-restrictor", "LoadRestrictionsNone", "k8s/local")
    lines = []
    for line in text.splitlines():
        start, found, image = line.partition("image: ")
        lines.append(f"{start}{found}{REGISTRY}:5000/{names[image]}" if image in names else line)
    return "\n".join(lines)


def works(seconds: int = 120) -> bool:
    """Asks what a visitor would ask: is there a city, with stations?"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if len(json.load(urlopen(f"{ADDRESS}/api/city", timeout=5))["stations"]) > 1000:
                return True
        except (URLError, OSError, ValueError, KeyError):
            pass
        time.sleep(2)
    return False


def problem_after(description: str) -> str | None:
    """Brings this to the cluster and waits. Returns what went wrong, if anything did."""
    storage = ("-l", "part=storage")  # first, because the others wait for it
    apply(description, *storage)
    if failed := not_ready(*storage):
        return f"{', '.join(failed)} did not get ready"
    apply(description)
    if failed := not_ready():
        return f"{', '.join(failed)} did not get ready"
    return None if works() else "the app gives no answer"


def is_ready(program: dict) -> bool:
    """All copies are new, and all of them work."""
    status, wanted = program["status"], program["spec"]["replicas"]
    return (
        status.get("observedGeneration") == program["metadata"]["generation"]
        and status.get("replicas") == wanted  # the old ones are gone
        and status.get("updatedReplicas") == wanted
        and status.get("readyReplicas") == wanted
    )


def gave_up(program: dict) -> bool:
    """A new copy did not get ready within `progressDeadlineSeconds`."""
    conditions = program["status"].get("conditions", [])
    return any(condition.get("reason") == "ProgressDeadlineExceeded" for condition in conditions)


def not_ready(*which: str) -> list[str]:
    """Waits until every program is ready, or Kubernetes gives up on one. Returns those."""
    start = time.monotonic()
    while True:
        answer = kubectl("get", "deployments,statefulsets", *which, "-o", "json")
        busy = [program for program in json.loads(answer)["items"] if not is_ready(program)]
        waited = time.monotonic() - start
        # In the first minute Kubernetes may still tell about the release before this one
        failed = [program for program in busy if waited > 60 and gave_up(program)]
        if not busy or failed or waited > 600:
            return [program["metadata"]["name"] for program in failed or busy]
        time.sleep(2)


def release(description: str) -> bool:
    """Every program changes only when its new copy is ready. If one does not get there, or the
    app gives no answers, everything goes back to the last version that worked."""
    print("Bringing it to the cluster")
    problem = problem_after(description)
    if problem is None:
        GOOD.write_text(description)
        print(f"It works: {ADDRESS}")
        return True
    print(f"It does not work: {problem}.")
    if GOOD.exists():
        again = problem_after(GOOD.read_text())
        print(
            f"Going back failed too: {again}." if again else "Went back to the last good version."
        )
    return False


def main() -> None:
    what = sys.argv[1] if len(sys.argv) == 2 else ""
    if what == "stop":
        run("k3d", "cluster", "stop", CLUSTER)
        return
    if what not in ("start", "release"):
        raise SystemExit(__doc__)
    if what == "start":
        make_cluster()
        make_password()
    if not release(describe(push_images())):
        raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    main()
