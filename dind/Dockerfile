# syntax=docker/dockerfile:1.29@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# check=error=true

# renovate: datasource=docker depName=docker
ARG DOCKER_VERSION=29.10.2

# both replaced by bake, the first with the one for each distro
FROM ghcr.io/felipecrs/systemd AS systemd
FROM scratch AS passt

FROM systemd AS dind
# docker uses overlayfs, which cannot write on top of another one
VOLUME /var/lib/docker
# behaves as pasta because of its name, and does not work from /usr/bin on ubuntu
# hosts, as they have an apparmor profile for it that also applies to containers
COPY --link --from=passt /passt /usr/local/bin/pasta
COPY --link --from=passt /usr/share/licenses/passt /usr/share/licenses/passt
# the same service for all distros
RUN <<-'EOF'
	set -eux
	mkdir -p /etc/systemd/system/multi-user.target.wants
	cd /etc/systemd/system
	ln -s ../docker.service multi-user.target.wants/
	# docker runs containerd by itself, and creates the socket too
	ln -s /dev/null containerd.service
	ln -s /dev/null docker.socket
EOF
COPY --link <<-'EOF' /etc/systemd/system/docker.service
	[Unit]
	Description=Docker Application Container Engine

	[Service]
	Type=notify
	# systemd leaves /bin and /sbin out, but alpine still has commands there
	Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
	# gives it all capabilities, but only over the namespaces created below
	PrivateUsers=full
	# pasta has to start first, so that docker does not pick the same subnet
	ExecStart=/usr/bin/unshare --mount /bin/sh -euxc '\
		touch /run/docker-netns; \
		unshare --net=/run/docker-netns true; \
		pasta --config-net --netns-only --runas 0 --no-map-gw \
			--tcp-ports auto --udp-ports auto --tcp-ns none --udp-ns none \
			--netns /run/docker-netns; \
		exec nsenter --net=/run/docker-netns dockerd'
	Restart=always
	RestartSec=2
	# as in the service that docker ships
	TimeoutStartSec=0
	TasksMax=infinity
	Delegate=yes
	# also stops pasta and the containers, as their network is gone
	KillMode=mixed
EOF

# downloads the licenses of the projects that the binaries of docker come from,
# at the versions of the ones in the stage that runs it, as docker:dind has no
# license files, and the packages of docker only the one of containerd
# TODO: copy them from the image and the packages instead, once these are fixed:
# https://github.com/docker-library/docker/issues/599
# https://github.com/docker/packaging/issues/312
FROM scratch AS licenses-script
COPY <<-'EOF' /get-licenses.sh
	set -eux
	# where the packages of docker have docker-init
	PATH="$PATH:/usr/libexec/docker"
	mkdir /licenses
	cd /licenses
	# github answers some downloads with a 503; busybox wget cannot retry, and
	# apt gives up after 7 seconds
	retry() {
		for delay in 5 15 45; do
			"$@" && return
			sleep "$delay"
		done
		"$@"
	}
	get() {
		mkdir "$1"
		for file in $3; do
			url="https://raw.githubusercontent.com/$2/$file"
			# debian has no wget, but apt can download too
			if command -v wget; then
				retry wget -qO "$1/$file" "$url"
			else
				retry /usr/lib/apt/apt-helper -o APT::Sandbox::User=root download-file "$url" "$1/$file"
			fi
		done
	}
	get moby "moby/moby/docker-v$DOCKER_VERSION" 'LICENSE NOTICE'
	get docker-cli "docker/cli/v$DOCKER_VERSION" 'LICENSE NOTICE'
	version="$(docker buildx version | awk '{ print $2 }')"
	get buildx "docker/buildx/$version" LICENSE
	version="$(docker compose version --short)"
	get compose "docker/compose/v${version#v}" 'LICENSE NOTICE'
	version="$(containerd-shim-runc-v2 -v | awk '/Version:/ { print $2 }')"
	get containerd "containerd/containerd/$version" 'LICENSE NOTICE'
	version="$(runc --version | awk 'NR == 1 { print $3 }')"
	get runc "opencontainers/runc/v$version" 'LICENSE NOTICE'
	version="$(docker-init --version | awk '{ print $3 }')"
	get tini "krallin/tini/v$version" LICENSE
	# fails when a new version changes one of them, so that someone reads it;
	# one for each file is enough while no distro has a version with another one
	sha256sum -c <<-EOT
		7c87873291f289713ac5df48b1f2010eb6963752bbd6b530416ab99fc37914a8  moby/LICENSE
		a249c4197359eee43031d16cecb172326f92ee7b6701af99dfe5c3e5b3d5eca9  moby/NOTICE
		2d81ea060825006fc8f3fe28aa5dc0ffeb80faf325b612c955229157b8c10dc0  docker-cli/LICENSE
		a8c869fbda819afb8d80e0ac19bac52e766bc6c19cb38cf94f52d64c4be2aab6  docker-cli/NOTICE
		cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30  buildx/LICENSE
		58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd  compose/LICENSE
		b7dca0a6b01fa7365e4892877a6321179ee343d72ee87a96cfc222141b99a1e6  compose/NOTICE
		4bbe3b885e8cd1907ab4cf9a41e862e74e24b5422297a4f2fe524e6a30ada2b4  containerd/LICENSE
		03f0b4bcaecfdb491ef5a7d320e2c2adf886c732d34e3fff87d52dbaec64d8c3  containerd/NOTICE
		552a739c3b25792263f731542238b92f6f8d07e9a488eae27e6c4690038a8243  runc/LICENSE
		e94a9789f41c5c3d6f74212571e6f44367de88269f1ce9c32f26c1b67eec6e7f  runc/NOTICE
		e5f46bca81266bdd511cf08018d66866870531794569c04f9b45f50dd23c28b0  tini/LICENSE
	EOT
EOF

FROM dind AS debian-packages
ADD --link --chmod=644 --checksum=sha256:1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570 https://download.docker.com/linux/debian/gpg /etc/apt/keyrings/docker.asc
ARG DOCKER_VERSION
RUN --mount=type=tmpfs,target=/var/lib/apt/lists <<-'EOF'
	set -eux
	export DEBIAN_FRONTEND=noninteractive

	# to fetch the packages below, and for docker to pull images
	apt-get update
	apt-get install -y --no-install-recommends ca-certificates

	. /etc/os-release
	cat >/etc/apt/sources.list.d/docker.sources <<-EOT
		Types: deb
		URIs: https://download.docker.com/linux/$ID
		Suites: $VERSION_CODENAME
		Components: stable
		Signed-By: /etc/apt/keyrings/docker.asc
	EOT

	apt-get update
	apt-get install -y --no-install-recommends \
		"docker-ce=5:$DOCKER_VERSION-*" \
		"docker-ce-cli=5:$DOCKER_VERSION-*" \
		docker-buildx-plugin \
		docker-compose-plugin \
		git \
		openssh-client \
		pigz \
		procps \
		xz-utils
EOF

FROM debian-packages AS debian-licenses
RUN --mount=type=bind,from=licenses-script,source=/get-licenses.sh,target=/get-licenses.sh \
    sh /get-licenses.sh

FROM debian-packages AS debian
COPY --link --from=debian-licenses /licenses/ /usr/share/licenses/

FROM debian AS ubuntu

# docker has no repository for alpine, so use the official image
FROM docker:${DOCKER_VERSION}-dind AS docker

FROM docker AS alpine-licenses
RUN --mount=type=bind,from=licenses-script,source=/get-licenses.sh,target=/get-licenses.sh \
    sh /get-licenses.sh

FROM dind AS alpine
RUN <<-'EOF'
	set -eux
	apk add --no-cache \
		git \
		iptables \
		openssh-client \
		pigz \
		xz
	addgroup -S docker
EOF
COPY --link --from=docker \
    /usr/local/bin/containerd-shim-runc-v2 \
    /usr/local/bin/docker \
    /usr/local/bin/docker-init \
    /usr/local/bin/docker-proxy \
    /usr/local/bin/dockerd \
    /usr/local/bin/runc \
    /usr/local/bin/
COPY --link --from=docker \
    /usr/local/libexec/docker/cli-plugins/docker-buildx \
    /usr/local/libexec/docker/cli-plugins/docker-compose \
    /usr/local/libexec/docker/cli-plugins/
COPY --link --from=alpine-licenses /licenses/ /usr/share/licenses/
