# syntax=ghcr.io/felipecrs/dockerfile:557987808
# check=error=true

# TODO: switch back to docker/dockerfile once these are released:
# https://github.com/moby/buildkit/pull/7386
# https://github.com/moby/buildkit/pull/7463

# v263
ARG SYSTEMD_REVISION=43cffb16c8aa4da3a4511c8636e3ec925fab15c3
# use the commit time of the source, so that the build is reproducible
ARG SOURCE_DATE_EPOCH=source

# which of the stages below to use as base
ARG VARIANT=trixie
FROM debian:trixie@sha256:db311a288aef4e4e0a3c2c1de9a948150774c7a16ac449fc117c899faff8902c AS trixie
FROM debian:bookworm@sha256:b67460dbc208490b4a9bc304fbf64bdbba683ac535343686e2fe5639eeffd9e6 AS bookworm
FROM ubuntu:resolute@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS resolute
FROM ubuntu:noble@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS noble
FROM ubuntu:jammy@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f AS jammy
FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e AS alpine3.25
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS alpine3.24
FROM alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2 AS alpine3.23
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS alpine3.22

FROM scratch AS source
ARG SYSTEMD_REVISION
# TODO: add &fetch-by-commit=true, to fetch only this commit instead of all of
# history, once the runners have Docker 29.5 or newer: the tests build this too,
# with the BuildKit of their Docker, which does not support it before that
# https://github.com/actions/runner-images/issues/15330
ADD https://github.com/systemd/systemd.git?ref=${SYSTEMD_REVISION}&mtime=commit /

# upstream recipe: https://github.com/systemd/systemd/pull/42820
FROM resolute AS build
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    <<-'EOF'
	set -eux
	apt-get update
	apt-get install -y --no-install-recommends \
		gcc \
		gperf \
		libc6-dev \
		meson \
		pkg-config \
		python3-jinja2
EOF
RUN --network=none --mount=type=bind,from=source,target=/src <<-'EOF'
	set -eux
	meson setup /build /src \
		--buildtype=release \
		--default-library=static \
		--prefer-static \
		--auto-features=disabled \
		-Dbuild-static=true \
		-Dsystemd-multicall-binary=true
	ninja -C /build systemd
EOF
# what the licenses require to be distributed with the binary, including the
# ones of glibc, which is linked into it; code under other licenses that gets
# compiled in has to be added here
ARG SYSTEMD_REVISION
# the image with the sources, which ci names when it publishes
ARG SOURCE_IMAGE=""
RUN --network=none --mount=type=bind,from=source,target=/src <<-'EOF'
	set -eux
	mkdir /licenses
	cd /licenses
	cp /src/LICENSE.LGPL2.1 .
	cp /usr/share/doc/libc6/copyright glibc.copyright
	# permissively licensed headers that get compiled in, whole, as they have
	# their own notices, and the texts for the ones that only name their license
	cp /src/src/basic/sparse-endian.h /src/src/include/uapi/linux/batman_adv.h \
		/src/LICENSES/MIT.txt /src/LICENSES/BSD-2-Clause.txt .
	# only the first comment of this one, as the whole header is huge
	sed -n '/\/\*/,/\*\//{p;/\*\//q}' /src/src/include/uapi/linux/nl80211.h \
		>nl80211.h.notice
	grep -q 'permission notice appear in all copies' nl80211.h.notice
	cat >NOTICE <<-EOT
		systemd, copyright its contributors, is under LGPL-2.1-or-later
		(LICENSE.LGPL2.1), and comes without any warranty. Parts of it are under
		the MIT license (MIT.txt, sparse-endian.h, batman_adv.h), the ISC license
		(nl80211.h.notice), and BSD-2-Clause (bpf_insn.h, see BSD-2-Clause.txt).
		Source: https://github.com/systemd/systemd/tree/$SYSTEMD_REVISION

		glibc is linked into it, and is under LGPL-2.1-or-later (glibc.copyright,
		LICENSE.LGPL2.1).
		Source: https://launchpad.net/ubuntu/+source/glibc/$(dpkg-query -f '${source:Version}' -W libc6-dev)

		To rebuild it, such as with a modified glibc, see
		https://github.com/felipecrs/docker-systemd
	EOT
	if [ -n "$SOURCE_IMAGE" ]; then
		cat >>NOTICE <<-EOT

			The source of both, with the files that build this, is also in the image
			$SOURCE_IMAGE, for the same platform.
		EOT
	fi
EOF

# just the static binary and its licenses, to be copied into other images
FROM scratch AS bin
COPY --link --from=build /build/systemd /systemd
COPY --link --from=build /licenses /usr/share/licenses/systemd

FROM ${VARIANT} AS base

FROM base AS image
# where systemd expects itself to be, to reexecute
COPY --link --from=bin /systemd /usr/lib/systemd/systemd
COPY --link --from=bin /usr/share/licenses/systemd /usr/share/licenses/systemd
# debian and alpine do not have it, and without it every start is a first boot
# with a new machine ID; it is empty so that each container generates its own
COPY --link <<-'EOF' /etc/machine-id
EOF
# systemd reexecutes itself on SIGTERM, which is the default
STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/usr/lib/systemd/systemd"]
