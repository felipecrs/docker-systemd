# syntax=ghcr.io/felipecrs/dockerfile:557987808
# check=error=true

# TODO: switch back to docker/dockerfile once these are released:
# https://github.com/moby/buildkit/pull/7386
# https://github.com/moby/buildkit/pull/7463

# the complete corresponding source of the binaries in the bin and passt
# images, which their licenses require to be offered along with them

# all replaced by bake
FROM scratch AS bin
FROM scratch AS passt
FROM scratch AS systemd-source
FROM scratch AS passt-source

FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e AS glibc
# the image the NOTICE files have to name, only checked when publishing
ARG SOURCE_IMAGE=""
# the versions that got linked into the binaries, as their NOTICE files say:
# the archive of ubuntu only has the newest ones, while launchpad keeps all
RUN --mount=type=bind,from=bin,source=/usr/share/licenses,target=/bin-licenses \
    --mount=type=bind,from=passt,source=/usr/share/licenses,target=/passt-licenses \
    <<-'EOF'
	set -eux
	mkdir /glibc
	cd /glibc
	# busybox wget cannot retry a download that fails
	retry() {
		for delay in 5 15 45; do
			"$@" && return
			sleep "$delay"
		done
		"$@"
	}
	for notice in /bin-licenses/systemd/NOTICE /passt-licenses/passt/NOTICE; do
		version="$(sed -n 's,.*/+source/glibc/,,p' "$notice")"
		test -n "$version"
		test -z "$SOURCE_IMAGE" ||
			grep -qxF "$SOURCE_IMAGE, for the same platform." "$notice"
		url="https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/glibc/$version"
		retry wget -O "glibc_$version.dsc" "$url/glibc_$version.dsc"
		# the files that the source package is made of, with their checksums
		sed -n '/^Checksums-Sha256:/,/^Files:/s/^ \([0-9a-f]\{64\}\) [0-9]* /\1  /p' \
			"glibc_$version.dsc" >/tmp/sums
		test -s /tmp/sums
		while read -r _ file; do
			retry wget -O "$file" "$url/$file"
		done </tmp/sums
		sha256sum -c /tmp/sums
	done
	# so that the layer is the same for the same versions, and is stored once
	touch -d @0 . ./*
EOF

FROM scratch
COPY --link --from=systemd-source / /systemd
COPY --link --from=passt-source / /passt
COPY --link --from=glibc /glibc /glibc
# the files that control how the binaries are built from them
COPY --link Dockerfile docker-bake.hcl policy.rego /docker-systemd/
COPY --link passt/Dockerfile /docker-systemd/passt/
