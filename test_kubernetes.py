import json
import os
import pathlib
import re
import subprocess

import pytest

from test_images import receive, retry

pytestmark = pytest.mark.skipif(
    "KUBERNETES_TESTS" not in os.environ,
    reason="needs a cluster it can change, such as from .github/setup-kubernetes.sh",
)


def run(*args, **kwargs):
    kwargs = {"text": True, "timeout": 300} | kwargs
    return subprocess.check_output(args, **kwargs).strip()


def kubectl(*args, **kwargs):
    return run("kubectl", *args, **kwargs)


@pytest.fixture
def apply():
    applied = []

    def apply(readme, image, as_written):
        # apply what the readme says, so that it cannot go stale
        section = pathlib.Path(readme).read_text().split("\n## Kubernetes\n")[1]
        manifest = section.split("```yaml\n")[1].split("```")[0]
        # but with the image that was just built
        manifest, replaced = re.subn(
            r"( +)image: \S+\n",
            rf"\g<1>image: {image}\n\g<1>imagePullPolicy: Never\n",
            manifest,
        )
        # the init container and the main one
        assert replaced == 2
        version = json.loads(kubectl("version", "--output=json"))["serverVersion"]
        # TODO: drop 1.37 once https://github.com/cri-o/cri-o/releases has v1.38.0
        if version["minor"] == "37":
            if not as_written:
                pytest.skip("the shell is there to test the field, which 1.37 lacks")
            # the readme says that CRI-O 1.37 runs the pod without it
            manifest, replaced = re.subn(
                r" +cgroupOptions:\n +mountMode: ReadWrite\n", "", manifest
            )
            assert replaced == 1
        elif not as_written:
            # CRI-O mounts /run and writable cgroups by itself if the entrypoint
            # is systemd, which would hide that the settings of the readme are
            # wrong
            manifest, replaced = re.subn(
                r"( +)tty: true\n",
                r"\g<0>\g<1>command: [sh, -c, exec /usr/lib/systemd/systemd]\n",
                manifest,
            )
            assert replaced == 1
        source, destination = f"docker-daemon:{image}", f"containers-storage:{image}"
        run("sudo", "skopeo", "copy", source, destination)

        names = kubectl("apply", "--filename=-", "--output=name", input=manifest)
        pod = names.split()[-1]
        applied.append((manifest, pod))
        kubectl("wait", "--for=condition=Ready", pod, "--timeout=120s")
        retry(lambda: run("grep", "Startup finished", input=kubectl("logs", pod)))
        # root in the pod is not root on the node
        uid_map = kubectl("exec", pod, "--", "cat", "/proc/self/uid_map")
        assert uid_map.split()[1] != "0"
        # the mode and options that systemd mounts it with
        assert kubectl("exec", pod, "--", "stat", "-c", "%a", "/run") == "755"
        command = ["grep", " /run ", "/proc/self/mountinfo"]
        mount = kubectl("exec", pod, "--", *command)
        # the sizeLimit
        assert "size=262144k" in mount
        # TODO: always, once https://github.com/cri-o/cri-o/releases has v1.38.0
        # and 1.37 is gone, as its feature gate for them is off
        if version["minor"] != "37":
            assert {"nosuid", "nodev"} <= set(mount.split()[5].split(","))
        return pod

    yield apply

    for manifest, pod in applied:
        # only shown by pytest if the test fails
        subprocess.run(["kubectl", "describe", pod], check=False)
        subprocess.run(["kubectl", "logs", pod], check=False)
        kubectl("delete", "--filename=-", "--ignore-not-found", input=manifest)


def stop(pod):
    def patch(finalizers):
        value = f'{{"metadata":{{"finalizers":{finalizers}}}}}'
        kubectl("patch", pod, "--type=merge", f"--patch={value}")

    # keeps the pod after it is deleted, to read how it ended
    patch('["example.com/test"]')
    try:
        kubectl("delete", pod, "--wait=false")
        code = "{.status.containerStatuses[0].state.terminated.exitCode}"
        kubectl("wait", f"--for=jsonpath={code}", pod, "--timeout=120s")
        return int(kubectl("get", pod, f"--output=jsonpath={code}"))
    finally:
        # they may be gone already, and the finalizer has to be removed anyway
        subprocess.run(["kubectl", "logs", pod], check=False)
        patch("null")


def crash(pod):
    """Kills the PID 1 of the pod, and waits for its container to be restarted"""
    path = "--output=jsonpath={.status.containerStatuses[0].containerID}"
    container = kubectl("get", pod, path).removeprefix("cri-o://")
    endpoint = "--runtime-endpoint=unix:///var/run/crio/crio.sock"
    info = json.loads(run("sudo", "crictl", endpoint, "inspect", container))
    run("sudo", "kill", "-9", str(info["info"]["pid"]))
    count = "{.status.containerStatuses[0].restartCount}"
    kubectl("wait", f"--for=jsonpath={count}=1", pod, "--timeout=120s")


# as the readme writes them, which lets CRI-O mount things by itself, and not
@pytest.mark.parametrize("as_written", [True, False])
def test_systemd(apply, as_written):
    pod = apply("README.md", "ghcr.io/felipecrs/systemd:trixie", as_written)

    assert stop(pod) == 0


# one of each way the image is built
@pytest.mark.parametrize(
    ("tag", "as_written"), [("trixie", True), ("trixie", False), ("alpine", True)]
)
def test_dind(apply, tag, as_written):
    image = f"ghcr.io/felipecrs/systemd-dind:{tag}"
    pod = apply("dind/README.md", image, as_written)

    def nested(*args):
        return kubectl("exec", pod, "--", "docker", *args)

    # runs with limits and network, also in networks such as the ones of Compose
    nested("network", "create", "custom")
    command = "wget -q -T 30 -O /dev/null https://www.docker.com && cat"
    command += " /sys/fs/cgroup/memory.max"
    for network in ("bridge", "custom"):
        options = ["--quiet", "--rm", "--memory=64m", f"--network={network}"]
        limit = nested("run", *options, "alpine", "sh", "-c", command)
        assert int(limit) == 64 * 1024 * 1024

    # CRI-O also allows privileged containers, such as the ones of Buildx
    nested("buildx", "create", "--name=privileged", "--driver=docker-container")
    build = ["docker", "buildx", "build", "--builder=privileged", "-"]
    kubectl("exec", "-i", pod, "--", *build, input="FROM alpine\nRUN true\n")

    # publishes ports on the IP of the pod
    command = ["nc", "-lk", "-p", "80", "-e", "echo", "hello"]
    nested("run", "--quiet", "--detach", "--publish=8080:80", "alpine", *command)
    address = kubectl("get", pod, "--output=jsonpath={.status.podIP}")
    assert receive(address, 8080) == b"hello\n"

    # the files in /run stay when the container restarts, such as PID files
    crash(pod)
    retry(lambda: nested("run", "--quiet", "--rm", "alpine", "true"))

    assert stop(pod) == 0
