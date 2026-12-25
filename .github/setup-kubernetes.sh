#!/bin/sh
# Installs Kubernetes with CRI-O for test_kubernetes.py. It changes the system,
# so only run it on a throwaway machine, such as the runners of ci.
# Takes the minor release of Kubernetes: 1.37 or 1.38
set -eux

version=$1
case $version in
1.37)
	# released software, which the READMEs say also runs the images
	# TODO: drop together with their CRI-O 1.37 sections, once
	# https://github.com/cri-o/cri-o/releases has v1.38.0
	# renovate: datasource=github-releases depName=cri-o/cri-o
	CRIO_REVISION=v1.37.5
	# renovate: datasource=github-tags depName=k3s-io/k3s
	K3S_VERSION=v1.37.4+k3s1
	K3S_REVISION=7543011913203918f19d4049d8cc58ab42d67605
	set --
	;;
1.38)
	# TODO: drop CRI-O once k3s ships a containerd with
	# https://github.com/containerd/containerd/pull/14039, expected in 2.5, and
	# the feature gate once https://github.com/kubernetes/enhancements/issues/5474
	# is beta, planned for 1.39. The VolumeBindMountOptions one, for nosuid and
	# nodev on /run, once https://github.com/kubernetes/enhancements/issues/5855 is
	# beta and on by default

	# no release of a container runtime has the field yet, but CRI-O builds the
	# head of its branches once a day, and this one has
	# https://github.com/cri-o/cri-o/pull/10384
	# TODO: use the release once https://github.com/cri-o/cri-o/releases has v1.38.0
	# renovate: datasource=custom.cri-o depName=cri-o/cri-o currentValue=release-1.38
	CRIO_REVISION=eeb163d3207ec3cf7be68c8b5ca6f2b73965a56a
	# renovate: datasource=github-tags depName=k3s-io/k3s
	K3S_VERSION=v1.38.0-rc3+k3s1
	K3S_REVISION=8f727a30f68acd00f9ceb2e0cab5a988887ee30e
	set -- --kube-apiserver-arg=feature-gates=CgroupOptions=true,VolumeBindMountOptions=true \
		--kubelet-arg=feature-gates=CgroupOptions=true,VolumeBindMountOptions=true
	;;
*)
	echo "usage: $0 1.37|1.38" >&2
	exit 2
	;;
esac

download=$(mktemp -d)
for file in tar.gz tar.gz.bundle; do
	curl -sSfL -o "$download/cri-o.$file" \
		"https://storage.googleapis.com/cri-o/artifacts/cri-o.$(dpkg --print-architecture).$CRIO_REVISION.$file"
done
# signed by the workflow that builds it
cosign verify-blob "$download/cri-o.tar.gz" --bundle "$download/cri-o.tar.gz.bundle" \
	--certificate-identity https://github.com/cri-o/packaging/.github/workflows/obs.yml@refs/heads/main \
	--certificate-oidc-issuer https://token.actions.githubusercontent.com
tar -xzf "$download/cri-o.tar.gz" -C "$download"
# the signature does not say what was built
"$download/cri-o/bin/crio" version | grep -E "^(Version|GitCommit): *${CRIO_REVISION#v}\$"
(cd "$download/cri-o" && sudo ./install)
# where k3s puts its network
sudo tee /etc/crio/crio.conf.d/20-k3s.conf <<-'EOF'
	[crio.network]
	network_dir = "/var/lib/rancher/k3s/agent/etc/cni/net.d"
	plugin_dirs = ["/var/lib/rancher/k3s/data/cni"]
EOF
if [ "$version" = 1.38 ]; then
	# CRI-O refuses writable cgroups while it can checkpoint, which it can on the
	# runners, as they have CRIU
	sudo tee /etc/crio/crio.conf.d/30-checkpoint.conf <<-'EOF'
		[crio.checkpoint_restore]
		container_level_enabled = "none"
	EOF
fi
sudo systemctl daemon-reload
sudo systemctl start crio

# pinned to the commit of the release, and not piped, so that a download that
# fails does not go unnoticed. The installer checks the k3s binary against the
# checksums of its release, which is enough for a throwaway machine
curl -sSfL -o "$download/install-k3s.sh" \
	"https://raw.githubusercontent.com/k3s-io/k3s/$K3S_REVISION/install.sh"
INSTALL_K3S_VERSION=$K3S_VERSION sh "$download/install-k3s.sh" "$@" \
		--container-runtime-endpoint=unix:///var/run/crio/crio.sock \
		--disable=traefik --disable=servicelb --disable=metrics-server \
		--write-kubeconfig-mode=644

export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
if [ "$version" = 1.38 ]; then
	# the node only declares the feature if both the kubelet and the runtime have it
	timeout 180 sh -c '
		until kubectl get node -o "jsonpath={.items[*].status.declaredFeatures}" | grep -q CgroupOptions; do
			sleep 1
		done
	'
fi
# the node registers a while after k3s starts
kubectl wait --for=create node --all --timeout=180s
kubectl wait --for=condition=Ready node --all --timeout=180s
# pods are rejected until it exists
kubectl wait --for=create serviceaccount/default --timeout=180s
