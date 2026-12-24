# docker-systemd

[systemd](https://github.com/systemd/systemd) as a single static binary, to use as PID 1 in containers. No unit files are needed, as the binary embeds a basic set of them.

Requires Docker >= 28 or Podman, on a cgroup v2 host. Available for `linux/amd64` and `linux/arm64`.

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
  --tmpfs /run \
  --security-opt writable-cgroups=true \
  ghcr.io/felipecrs/systemd
```

Stop it with `docker stop`, and it will shut down in order and exit 0.

### Podman

[Podman](https://podman.io) needs neither `--tmpfs` nor `--security-opt`:

```sh
podman run --rm -it ghcr.io/felipecrs/systemd
```

Its [systemd mode](https://docs.podman.io/en/latest/markdown/podman-run.1.html#systemd-true-false-always) mounts a tmpfs on `/run` and makes the cgroups writable, and is on by default for a command named `systemd`. `systemd-dind` is only tested with Docker.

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

- `--tmpfs /run`: systemd refuses to boot unless `/run` is a mount. It cannot mount it itself, even with `SYS_ADMIN`, as the static binary [has no libmount](https://github.com/systemd/systemd/blob/v263/src/shared/mount-util.c#L964-L968), without which it cannot mount anything with options. systemd [says this is expected](https://github.com/systemd/systemd/issues/45582#issuecomment-8007768531) of a minimal build, and that the container manager should set up the filesystems.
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
