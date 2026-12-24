# syntax=ghcr.io/felipecrs/dockerfile:557987808
# check=error=true

# TODO: switch back to docker/dockerfile once these are released:
# https://github.com/moby/buildkit/pull/7386
# https://github.com/moby/buildkit/pull/7463

# 2026_12_23.4f22a85
ARG PASST_REVISION=4f22a85ab0d9559f92943775f746329f5b919867
# use the commit time of the source, so that the build is reproducible
ARG SOURCE_DATE_EPOCH=source

FROM scratch AS source
ARG PASST_REVISION
# the trailing .git is what makes it a git repository for buildkit
# TODO: add &fetch-by-commit=true, as for systemd in ../Dockerfile
# https://github.com/actions/runner-images/issues/15330
ADD https://passt.top/passt/.git?ref=${PASST_REVISION}&mtime=commit /

FROM ubuntu:resolute@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS build
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    <<-'EOF'
	set -eux
	apt-get update
	apt-get install -y --no-install-recommends \
		gcc \
		libc6-dev \
		make
EOF
COPY --link --from=source / /src
ARG PASST_REVISION
RUN --network=none <<-'EOF'
	set -eux
	make -C /src static VERSION="$PASST_REVISION"
	strip /src/passt
EOF
# what the licenses require to be distributed with the binary, including the
# ones of glibc, which is linked into it; code under other licenses that gets
# compiled in has to be added here
# the image with the sources, which ci names when it publishes
ARG SOURCE_IMAGE=""
RUN --network=none <<-'EOF'
	set -eux
	mkdir /licenses
	cd /licenses
	cp /src/LICENSES/GPL-2.0-or-later.txt /src/LICENSES/BSD-3-Clause.txt .
	cp /usr/share/common-licenses/LGPL-2.1 .
	cp /usr/share/doc/libc6/copyright glibc.copyright
	# BSD-3-Clause.txt has the notice of checksum.c, but not the one in this
	cp /src/virtio.c .
	cat >NOTICE <<-EOT
		passt, copyright Red Hat and others, is under GPL-2.0-or-later
		(GPL-2.0-or-later.txt), and comes without any warranty. Parts of it are
		under GPL version 2 only, and under BSD-3-Clause (BSD-3-Clause.txt,
		virtio.c).
		Source: https://passt.top/passt/tree/?id=$PASST_REVISION

		glibc is linked into it, and is under LGPL-2.1-or-later (glibc.copyright,
		LGPL-2.1).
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
COPY --link --from=build /src/passt /passt
COPY --link --from=build /licenses /usr/share/licenses/passt
