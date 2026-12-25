# docker-systemd

[systemd](https://github.com/systemd/systemd) as a single static binary, to use as PID 1 in containers. No unit files are needed, as the binary embeds a basic set of them.

Requires Docker >= 28, Podman, or [Kubernetes](#kubernetes), on a cgroup v2 host. Available for `linux/amd64` and `linux/arm64`.

## Images

Tags follow the ones of the [Docker Official Images](https://hub.docker.com/_/docker).

`ghcr.io/felipecrs/systemd`:

- `latest`, `trixie`, `bookworm`: Debian with systemd as PID 1
- `resolute`, `noble`, `jammy`: Ubuntu with systemd as PID 1
- `alpine`, `alpine3.25`, `alpine3.24`, `alpine3.23`, `alpine3.22`: Alpine with systemd as PID 1
- `bin`: only the static binary, and its licenses
- `source-*`: the [source](#licenses) of the binaries

To stay on a release of systemd, prefix a tag with it, such as `263-trixie` and `263-bin`, or `263` for `latest`. Those follow its point releases, which also get tags such as `263.1-trixie`, and stop being updated once the next major release is out.

`ghcr.io/felipecrs/passt`:

- `bin`: only the static binary of [passt](https://passt.top), which behaves as `pasta` if named as such, and its licenses

There are also images that build on these ones:

- [`ghcr.io/felipecrs/systemd-dind`](dind/README.md): with Docker, Compose, and Buildx

## Usage

```sh
docker run --rm -it \
  --tmpfs /run:strictatime,size=20%,nr_inodes=800k \
  --security-opt writable-cgroups=true \
  ghcr.io/felipecrs/systemd
```

Stop it with `docker stop`, and it will shut down in order and exit 0.

### Podman

[Podman](https://podman.io) needs no `--security-opt`:

```sh
podman run --rm -it \
  --tmpfs /run:size=20% \
  ghcr.io/felipecrs/systemd
```

Its [systemd mode](https://docs.podman.io/en/latest/markdown/podman-run.1.html#systemd-true-false-always) mounts a tmpfs on `/run` and makes the cgroups writable, and is on by default for a command named `systemd`. It boots without `--tmpfs`, which is there for the size limit that systemd mounts `/run` with. Podman does not accept the `strictatime` and `nr_inodes` that it also uses. `systemd-dind` is only tested with Docker.

### Using your own base image

```Dockerfile
FROM debian
COPY --link --from=ghcr.io/felipecrs/systemd:bin /systemd /usr/lib/systemd/systemd
COPY --link --from=ghcr.io/felipecrs/systemd:bin /usr/share/licenses/systemd /usr/share/licenses/systemd
COPY --link <<EOF /etc/machine-id
EOF
STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/usr/lib/systemd/systemd"]
```

If your image also installs the systemd package from the distro, copy the binary after it, as the package replaces `/usr/lib/systemd/systemd`.

## Why is each of these needed?

### To run it

- `--tmpfs /run:strictatime,size=20%,nr_inodes=800k`: systemd refuses to boot unless `/run` is a mount. It cannot mount it itself, even with `SYS_ADMIN`, as the static binary [has no libmount](https://github.com/systemd/systemd/blob/v263/src/shared/mount-util.c#L964-L968), without which it cannot mount anything with options. systemd [says this is expected](https://github.com/systemd/systemd/issues/45582#issuecomment-8007768531) of a minimal build, and that the container manager should set up the filesystems.
  - These options, plus the mode `0755`, `nosuid`, and `nodev` that Docker adds by itself, are what [systemd mounts `/run` with](https://github.com/systemd/systemd/blob/v263/src/shared/mount-setup.c#L193-L200). Without `size`, it can take half of the RAM. Docker also adds `noexec`.
  - `VOLUME /run` in the image also makes it boot, but then it is not cleared on restart, [as it should](https://uapi-group.org/specifications/specs/linux_file_system_hierarchy/#run). For example, a PID file left there makes Docker fail to start in `systemd-dind:alpine` after the container is killed. It would also be on disk, and leave a volume behind for each container not run with `--rm`.
- `--security-opt writable-cgroups=true`: systemd creates a cgroup for each service, and Docker mounts them read-only.
  - The option was [added in Docker 28](https://github.com/moby/moby/pull/48828), instead of [making them writable by default](https://github.com/moby/moby/issues/42040). No newer version drops the need for it.
  - [moby/moby#46763](https://github.com/moby/moby/issues/46763) is open, about making them writable in private cgroup namespaces, which are the default.
- `-t`: systemd logs to `/dev/console`, which only exists with a TTY. It boots without it, but `docker logs` is empty.

No capabilities are needed, and it even boots with `--cap-drop ALL`. However, some sandboxing options of services do not work, mostly because of the mounting:

- `TemporaryFileSystem=`, `DynamicUser=`, `PrivatePIDs=`, `RootDirectory=`, and `BindPaths=` or `BindReadOnlyPaths=` to another path fail.
- `PrivateTmp=`, `ProtectSystem=`, and `ProtectKernelTunables=` are skipped, but fail if `SYS_ADMIN` is added.
- `PrivateUsers=` needs a container that can create user namespaces, such as one with `SYS_ADMIN`.

### In the image

- `STOPSIGNAL SIGRTMIN+3`: `docker stop` sends `SIGTERM` by default, on which systemd [reexecutes itself](https://www.freedesktop.org/software/systemd/man/latest/systemd.html#Signals) instead of shutting down. This is [the one systemd expects from container managers](https://systemd.io/CONTAINER_INTERFACE/).
- `/etc/machine-id`: if missing, every start is considered a first boot and gets a new ID, as keeping it takes `SYS_ADMIN`. It is empty so that each container generates its own.
- `/usr/lib/systemd/systemd`: the path that systemd reexecutes itself from.

## Kubernetes

It is supported from Kubernetes 1.38, the first where a pod can [ask for writable cgroups](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/#cgroupoptions) without being privileged. No released runtime supports that yet, but the images already run on [Kubernetes 1.37 with CRI-O 1.37](#with-cri-o-137).

<!-- TODO: replace the init container with `mode: 0755` on the emptyDir once https://github.com/kubernetes/kubernetes/pull/145262 is merged and released -->

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: systemd
spec:
  hostUsers: false
  initContainers:
    - name: chmod-run
      image: ghcr.io/felipecrs/systemd:trixie
      command: [chmod, "0755", /run]
      volumeMounts:
        - name: run
          mountPath: /run
  containers:
    - name: systemd
      image: ghcr.io/felipecrs/systemd:trixie
      tty: true
      securityContext:
        cgroupOptions:
          mountMode: ReadWrite
      volumeMounts:
        - name: run
          mountPath: /run
          bindMountOptions: [nosuid, nodev]
  volumes:
    - name: run
      emptyDir:
        medium: Memory
        sizeLimit: 256Mi
```

The cluster also needs:

<!-- TODO: drop the unreleased note once containerd 2.5 and CRI-O 1.38 are out, and the feature gate once https://github.com/kubernetes/enhancements/issues/5474 is beta. For `bindMountOptions`, drop the gate once https://github.com/kubernetes/enhancements/issues/5855 is beta and on by default, and the containerd note once https://github.com/containerd/containerd/pull/14313 is released -->

- The `CgroupOptions` [feature gate](https://kubernetes.io/docs/reference/command-line-tools-reference/feature-gates/) on the API server and the kubelet, as [the feature](https://github.com/kubernetes/enhancements/issues/5474) is alpha and off by default. Without it, the API server silently drops `cgroupOptions`.
- A container runtime with support for it, which no release has yet: [containerd 2.5](https://github.com/containerd/containerd/pull/14039) or [CRI-O 1.38](https://github.com/cri-o/cri-o/pull/10384). Without it, the pod stays `Pending`, as no node [declares the feature](https://kubernetes.io/docs/concepts/scheduling-eviction/node-declared-features/).
- [cgroup v2 mounted with `nsdelegate`](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/#cgroupoptions-node-requirements), which systemd does by default.
- [Support for user namespaces](https://kubernetes.io/docs/concepts/workloads/pods/user-namespaces/#set-up-a-node-to-support-user-namespaces), which needs Linux 6.3 or later, as that is when tmpfs, such as the one on `/run`, can be ID-mapped.
- If [CRIU](https://criu.org) is installed, support for it turned off in the runtime, or it refuses writable cgroups, as CRIU [can remove `nsdelegate`](https://github.com/checkpoint-restore/criu/issues/3029). That is `enable_criu = false` in the CRI plugin of containerd, and `container_level_enabled = "none"` in `[crio.checkpoint_restore]` of CRI-O.
- Optionally, for `nosuid` and `nodev` on `/run`: the `VolumeBindMountOptions` feature gate on the API server and the kubelet, as [`bindMountOptions`](https://kubernetes.io/blog/2026/09/16/kubernetes-v1-37-hardening-container-storage/) is alpha and off by default, and a runtime with support for it, such as CRI-O 1.38. Without the gate, the API server silently drops the field. containerd [does not support it yet](https://github.com/containerd/containerd/pull/14313), so with the gate on, remove the field there.

What each setting is for, most of them [the same as with Docker](#to-run-it):

- `cgroupOptions`: the equivalent of `--security-opt writable-cgroups=true`. With containerd, systemd exits without it: `Failed to create /init.scope control group: Read-only file system`. CRI-O [already mounts them as writable for systemd](https://github.com/cri-o/cri-o/blob/v1.37.5/server/container_create_linux.go#L802). The [Restricted Pod Security Standard](https://kubernetes.io/docs/concepts/security/pod-security-standards/#restricted) forbids it.
- `emptyDir` on `/run`: the equivalent of `--tmpfs /run`. With containerd, systemd exits without it: `Failed to mount API filesystems`. Unlike with Docker, its files stay when only the container restarts. systemd and Docker recovered from that in tests.
- `sizeLimit`: without it, `/run` can take all the allocatable memory of the node, or the memory limit of the pod. systemd limits it to 20% of the RAM, but this only takes a size. `/run` of `systemd-dind` held under 1 MiB with 5 containers, so raise it only if your services write much there.
- `chmod-run`: every user in the pod can write to an `emptyDir` in memory, as its mode is `1777`, and systemd does not change the mode of a `/run` it finds mounted. [`emptyDir.mode`](https://kubernetes.io/docs/tasks/configure-pod-container/configure-emptydir-volume-mode/) is [ignored for those in memory](https://github.com/kubernetes/kubernetes/pull/145262).
- `bindMountOptions`: the `nosuid` and `nodev` that systemd mounts `/run` with. Without the gate they are missing, which matters little: with `hostUsers: false` no device files can be created, and with `0755` only root can add files to `/run` itself.
- The `strictatime` and `nr_inodes` of systemd cannot be set, as there is no field for them, and `bindMountOptions` [only takes `noexec`, `nosuid`, and `nodev`](https://www.kubernetes.dev/resources/keps/5855/).
- CRI-O [mounts `/run` by itself](https://github.com/cri-o/cri-o/blob/v1.37.5/server/container_create_linux.go#L804) if the command is systemd, not a shell that starts it, with `0755`, `nosuid`, `nodev`, and `noexec`, without a gate. The volume and the init container can then be left out, but `/run` can take half of the RAM.
- `tty`: the equivalent of `-t`, without which `kubectl logs` is empty.
- `hostUsers: false`: systemd boots without it, but then root in the pod is [root on the node](https://kubernetes.io/docs/concepts/workloads/pods/user-namespaces/).

Deleting the pod shuts systemd down in order and it exits with 0, as the runtime sends the `STOPSIGNAL` of the image.

With CRI-O, `/tmp` in the pod is a `noexec` tmpfs, which it [mounts for systemd](https://github.com/cri-o/cri-o/blob/v1.37.5/server/container_create_linux.go#L802), so scripts in it cannot be run directly, unless the pod mounts its own volume there, such as an `emptyDir`.

### With CRI-O 1.37

<!-- TODO: drop once https://github.com/cri-o/cri-o/releases has v1.38.0 -->

Kubernetes 1.37 also runs the pod, with [CRI-O](https://cri-o.io) 1.37, which [mounts writable cgroups](https://github.com/cri-o/cri-o/blob/v1.37.5/server/container_create_linux.go#L802) by itself into a container [whose command is systemd](https://github.com/cri-o/cri-o/blob/v1.37.5/internal/factory/container/container.go#L669). Use the pod above, but:

- Remove `cgroupOptions`, which Kubernetes 1.37 rejects: `unknown field "spec.containers[0].securityContext.cgroupOptions"`.
- Do not start systemd through a shell in `command`, as CRI-O then does not see that it is systemd, and systemd exits: `Failed to create /init.scope control group: Read-only file system`.

Of what the cluster needs above, only cgroup v2 and support for user namespaces apply. Nothing limits how many cgroups such a pod creates, as Kubernetes only sets [that limit](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/#cgroupoptions-limits) for pods with `cgroupOptions`.

## Licenses

The [MIT license](LICENSE) covers this repository, not the binaries in the images, which keep their own licenses. The images have the license texts in `/usr/share/licenses/`.

systemd and passt are built here from unmodified sources, and their `NOTICE` files link to the exact ones:

- systemd ([source](https://github.com/systemd/systemd)): [LGPL-2.1-or-later](https://github.com/systemd/systemd/blob/main/LICENSES/README.md)
- passt ([source](https://passt.top/passt/)): [GPL-2.0-or-later, with parts under BSD-3-Clause](https://passt.top/passt/tree/LICENSES)

Both have glibc, from Ubuntu, linked into them, which is under LGPL-2.1-or-later.

The source of systemd, passt, and that glibc, with the files that build them, is published along with the binaries, in images tagged `ghcr.io/felipecrs/systemd:source-*`. Each `NOTICE` names the one of its binary, which stays when newer ones are published. To get the source out of it:

```sh
echo FROM ghcr.io/felipecrs/systemd:source-<id> | docker buildx build --output=source -
```

It holds the source of the binaries of your platform, add `--platform` to get the ones of another. To build them from it:

```sh
cd source/docker-systemd
docker buildx bake --allow=fs.read=.. --set bin.contexts.source=../systemd --set passt.contexts.source=../passt bin passt
```

glibc is linked from the `libc6-dev` package of the `build` stage in `Dockerfile` and `passt/Dockerfile`, so to link a modified one, install it there, after the other packages.

`systemd-dind` also has Docker, Buildx, Compose, containerd, runc, and tini, which come built, from the [`docker`](https://hub.docker.com/_/docker) image or the [packages of Docker](https://download.docker.com/linux/). It has the license files of these projects, but not of what is compiled into their binaries, such as Go modules, libseccomp, and glibc.

## Development

See [AGENTS.md](AGENTS.md).
