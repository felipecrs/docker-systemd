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

    def apply(readme, image):
        # apply what the readme says, so that it cannot go stale
        section = pathlib.Path(readme).read_text().split("\n## Kubernetes\n")[1]
        manifest = section.split("```yaml\n")[1].split("```")[0]
        # but with the image that was just built
        manifest, replaced = re.subn(
            r"( +)image: \S+\n",
            rf"\g<1>image: {image}\n\g<1>imagePullPolicy: Never\n",
            manifest,
        )
        assert replaced == 1
        version = json.loads(kubectl("version", "--output=json"))["serverVersion"]
        if version["minor"] == "37":
            # the readme says that CRI-O 1.37 runs the pod without it
            manifest, replaced = re.subn(
                r" +cgroupOptions:\n +mountMode: ReadWrite\n", "", manifest
            )
        else:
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


def test_systemd(apply):
    pod = apply("README.md", "ghcr.io/felipecrs/systemd:trixie")

    assert stop(pod) == 0


# one of each way the image is built
@pytest.mark.parametrize("tag", ["trixie", "alpine"])
def test_dind(apply, tag):
    pod = apply("dind/README.md", f"ghcr.io/felipecrs/systemd-dind:{tag}")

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

    # privileged ones work with CRI-O, such as the ones of Buildx
    nested("run", "--quiet", "--rm", "--privileged", "alpine", "true")

    # publishes ports on the IP of the pod
    command = ["nc", "-lk", "-p", "80", "-e", "echo", "hello"]
    nested("run", "--quiet", "--detach", "--publish=8080:80", "alpine", *command)
    address = kubectl("get", pod, "--output=jsonpath={.status.podIP}")
    assert receive(address, 8080) == b"hello\n"

    assert stop(pod) == 0
