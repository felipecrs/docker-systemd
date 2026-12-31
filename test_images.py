import json
import lzma
import os
import socket
import subprocess
import tarfile
import time

import pytest

OPTIONS = [
    "--tmpfs=/run:strictatime,size=20%,nr_inodes=800k",
    "--security-opt=writable-cgroups=true",
]

DIND_OPTIONS = [
    *OPTIONS,
    "--device=/dev/net/tun",
    "--mount=type=bind,source=/sys,target=/mnt/sys,bind-recursive=disabled",
    "--security-opt=apparmor=rootlesskit",
    "--security-opt=seccomp=unconfined",
    "--security-opt=systempaths=unconfined",
    "--stop-timeout=30",
]

# in /usr/share/licenses
SYSTEMD_LICENSES = [
    "systemd/BSD-2-Clause.txt",
    "systemd/LICENSE.LGPL2.1",
    "systemd/MIT.txt",
    "systemd/NOTICE",
    "systemd/batman_adv.h",
    "systemd/glibc.copyright",
    "systemd/nl80211.h.notice",
    "systemd/sparse-endian.h",
]
DIND_LICENSES = [
    "passt/BSD-3-Clause.txt",
    "passt/GPL-2.0-or-later.txt",
    "passt/LGPL-2.1",
    "passt/NOTICE",
    "passt/glibc.copyright",
    "passt/virtio.c",
    "buildx/LICENSE",
    "compose/LICENSE",
    "compose/NOTICE",
    "containerd/LICENSE",
    "containerd/NOTICE",
    "docker-cli/LICENSE",
    "docker-cli/NOTICE",
    "moby/LICENSE",
    "moby/NOTICE",
    "runc/LICENSE",
    "runc/NOTICE",
    "tini/LICENSE",
]


def docker(*args, **kwargs):
    kwargs = {"text": True, "timeout": 120} | kwargs
    return subprocess.check_output(["docker", *args], **kwargs).strip()


def images(group):
    definition = docker("buildx", "bake", "--print", group, stderr=subprocess.DEVNULL)
    definition = json.loads(definition)
    # the targets they depend on are also in the definition
    # a single target is not in a group
    targets = definition.get("group", {}).get(group, {"targets": [group]})["targets"]
    return [definition["target"][target]["tags"][0] for target in targets]


@pytest.fixture
def run():
    containers = []

    def run(image, *options, command=()):
        container = docker("create", "--tty", *options, image, *command)
        containers.append(container)
        docker("start", container)
        return container

    yield run

    for container in containers:
        # only shown by pytest if the test fails
        print(docker("logs", container))
        docker("rm", "--force", "--volumes", container)


def wait_for_boot(container):
    deadline = time.monotonic() + 60
    while "Startup finished" not in docker("logs", container):
        assert time.monotonic() < deadline, "did not finish booting"
        time.sleep(0.1)


def retry(function):
    deadline = time.monotonic() + 30
    while True:
        try:
            return function()
        except (OSError, subprocess.CalledProcessError):
            if time.monotonic() > deadline:
                raise
        time.sleep(0.5)


def receive(address, port):
    def connect():
        with socket.create_connection((address, port), timeout=5) as connection:
            data = connection.recv(1024)
            if not data:
                raise OSError("connection closed")
            return data

    # pasta takes a moment to detect ports
    return retry(connect)


def exit_code(container):
    return int(docker("wait", container))


@pytest.mark.parametrize(
    "image,licenses",
    [(image, SYSTEMD_LICENSES) for image in images("image")]
    + [(image, SYSTEMD_LICENSES + DIND_LICENSES) for image in images("dind")],
)
def test_has_licenses(image, licenses):
    paths = [f"/usr/share/licenses/{license}" for license in licenses]
    docker("run", "--rm", "--entrypoint=ls", image, *paths)


@pytest.mark.parametrize(
    "image,source",
    [
        (images("image")[0], "systemd/meson.build"),
        (images("dind")[0], "passt/Makefile"),
    ],
)
def test_has_sources(image, source):
    # of the glibc that is linked into the binary
    binary = source.split("/")[0]
    notice = f"/usr/share/licenses/{binary}/NOTICE"
    notice = docker("run", "--rm", "--entrypoint=cat", image, notice)
    glibc = notice.split("/+source/glibc/")[1].split()[0]

    # never started, as there is nothing to run in it
    container = docker("create", images("source")[0], "none")
    try:
        for path in [source, f"glibc/glibc_{glibc}.dsc", "docker-systemd/Dockerfile"]:
            docker("cp", f"{container}:/{path}", "-", text=None)
    finally:
        docker("rm", container)


@pytest.mark.parametrize("image", images("image"))
def test_stops_cleanly(run, image):
    container = run(image, *OPTIONS)
    wait_for_boot(container)
    # the mode and options that systemd mounts it with
    assert docker("exec", container, "stat", "-c", "%a", "/run") == "755"
    mount = docker("exec", container, "grep", " /run ", "/proc/self/mountinfo")
    options = set(mount.split()[5].split(","))
    # without relatime, it is strictatime
    assert {"nosuid", "nodev"} <= options and "relatime" not in options
    assert "size=" in mount and "nr_inodes=819200" in mount

    docker("stop", container)
    assert exit_code(container) == 0


@pytest.mark.parametrize("image", images("image"))
@pytest.mark.parametrize("code", [0, 3])
def test_propagates_exit_code_of_service(run, image, tmp_path, code):
    unit = tmp_path / "test.service"
    unit.write_text(f"""
[Unit]
SuccessAction=exit
FailureAction=exit

[Service]
Type=oneshot
ExecStart=/bin/sh -c "exit {code}"
""")

    container = run(
        image,
        *OPTIONS,
        f"--volume={unit}:/etc/systemd/system/test.service:ro",
        command=["--unit=test.service"],
    )
    assert exit_code(container) == code


@pytest.mark.skipif("SYSTEMD_REVISION" in os.environ, reason="builds another release")
@pytest.mark.parametrize("image", images("image"))
def test_has_version_tag(image):
    # such as "systemd 263 (263.1)", with the point release in the parentheses
    entrypoint = "--entrypoint=/usr/lib/systemd/systemd"
    # with --init, as it boots instead of printing when it is PID 1
    output = docker("run", "--rm", "--init", entrypoint, image, "--version")
    version = output.split("(")[1].split(")")[0]

    # as the tag of the major release exists even when the point release is wrong
    listing = ["buildx", "bake", "--list=type=variables,format=json"]
    listing = json.loads(docker(*listing, stderr=subprocess.DEVNULL))
    values = {variable["name"]: variable.get("value") for variable in listing}
    assert values["SYSTEMD_VERSION"] == f"v{version}"

    repository, tag = image.split(":")
    # the major one too, which differs from the version in point releases
    for prefix in (version, version.split(".")[0]):
        docker("image", "inspect", f"{repository}:{prefix}-{tag}")


@pytest.mark.parametrize("image", images("dind"))
def test_dind(run, image):
    container = run(image, *DIND_OPTIONS)
    wait_for_boot(container)

    def nested(*args, **kwargs):
        return docker("exec", "--interactive", container, "docker", *args, **kwargs)

    # builds, with network
    dockerfile = "FROM alpine\nRUN wget -q -O /dev/null https://www.docker.com"
    nested("build", "--tag=test", "-", input=dockerfile)

    # runs, with network and limits
    nested(
        "run", "--rm", "test", "wget", "-q", "-O", "/dev/null", "https://www.docker.com"
    )
    limit = nested(
        "run", "--rm", "--memory=64m", "test", "cat", "/sys/fs/cgroup/memory.max"
    )
    assert int(limit) == 64 * 1024 * 1024

    # needs git
    dockerfile = "FROM scratch\nADD https://github.com/docker-library/hello-world.git /"
    nested("build", "-", input=dockerfile)

    # needs xz
    archive = lzma.compress(tarfile.TarInfo("test").tobuf() + bytes(1024))
    nested("import", "-", input=archive, text=None)

    # needs ps
    nested("run", "--detach", "--name=test", "test", "sleep", "infinity")
    assert "sleep infinity" in nested("top", "test")

    # publishes ports
    command = ["nc", "-lk", "-p", "80", "-e", "echo", "hello"]
    nested("run", "--detach", "--publish=8080:80", "test", *command)
    address = docker(
        "inspect", "--format={{.NetworkSettings.Networks.bridge.IPAddress}}", container
    )
    assert receive(address, 8080) == b"hello\n"

    # does not deny setgroups, which many images use to drop privileges
    assert nested("run", "--rm", "test", "su", "-s", "/usr/bin/id", "nobody")

    # has enough permissions for another one, when privileged
    mount = ["mount", "-t", "tmpfs", "tmpfs", "/mnt"]
    nested("run", "--rm", "--privileged", "test", *mount)

    nested("compose", "version")

    # recovers from crashes
    docker("exec", container, "pkill", "-KILL", "-x", "dockerd")
    retry(lambda: nested("run", "--rm", "test", "true"))

    docker("stop", container)
    assert exit_code(container) == 0
