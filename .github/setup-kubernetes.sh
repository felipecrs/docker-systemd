#!/bin/sh
# Installs Kubernetes with writable cgroups for test_kubernetes.py. It changes
# the system, so only run it on a throwaway machine, such as the runners of ci.
set -eux

# TODO: drop CRI-O once k3s ships a containerd with
# https://github.com/containerd/containerd/pull/14039, expected in 2.5, and the
# feature gate once https://github.com/kubernetes/enhancements/issues/5474 is
# beta, planned for 1.39

# no release of a container runtime has the field yet, but CRI-O publishes a
# build of each commit, and this branch has https://github.com/cri-o/cri-o/pull/10384
# renovate: datasource=git-refs depName=https://github.com/cri-o/cri-o currentValue=release-1.38
CRIO_REVISION=eeb163d3207ec3cf7be68c8b5ca6f2b73965a56a

# renovate: datasource=github-releases depName=k3s-io/k3s
K3S_VERSION=v1.38.0-rc3+k3s1

curl -sSfL "https://storage.googleapis.com/cri-o/artifacts/cri-o.$(dpkg --print-architecture).$CRIO_REVISION.tar.gz" |
	tar -xz -C /tmp
(cd /tmp/cri-o && sudo ./install)
# where k3s puts its network. CRI-O refuses writable cgroups while it can
# checkpoint, which it can on the runners, as they have CRIU
sudo tee /etc/crio/crio.conf.d/20-k3s.conf <<-'EOF'
	[crio.network]
	network_dir = "/var/lib/rancher/k3s/agent/etc/cni/net.d"
	plugin_dirs = ["/var/lib/rancher/k3s/data/cni"]
	[crio.checkpoint_restore]
	container_level_enabled = "none"
EOF
sudo systemctl daemon-reload
sudo systemctl start crio

curl -sSfL "https://raw.githubusercontent.com/k3s-io/k3s/$K3S_VERSION/install.sh" |
	INSTALL_K3S_VERSION=$K3S_VERSION sh -s - \
		--container-runtime-endpoint=unix:///var/run/crio/crio.sock \
		--kube-apiserver-arg=feature-gates=CgroupOptions=true \
		--kubelet-arg=feature-gates=CgroupOptions=true \
		--disable=traefik --disable=servicelb --disable=metrics-server \
		--write-kubeconfig-mode=644

# the node only declares the feature if both the kubelet and the runtime have it
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
timeout 180 sh -c '
	until kubectl get node -o "jsonpath={.items[*].status.declaredFeatures}" | grep -q CgroupOptions; do
		sleep 1
	done
'
kubectl wait --for=condition=Ready node --all --timeout=180s
# pods are rejected until it exists
kubectl wait --for=create serviceaccount/default --timeout=180s
