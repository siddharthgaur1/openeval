#!/bin/bash
# Build OpenEval and run all of it on a local kind cluster. Free: no cloud, no API keys.
# Needs docker, kind and kubectl. Run it again after a code change to redeploy.
#   infra/k8s/up.sh            create or update
#   kind delete cluster --name openeval     remove everything
set -euo pipefail
cd "$(dirname "$0")/../.."
cluster=${CLUSTER:-openeval}
kubectl="kubectl --context kind-$cluster"
keda=v2.21.2

if ! kind get clusters 2>/dev/null | grep -qx "$cluster"; then
  kind create cluster --name "$cluster" --config infra/k8s/overlays/kind/kind-config.yaml --image kindest/node:v1.32.2
fi

if [ -z "${SKIP_BUILD:-}" ]; then
  docker build -t openeval-backend:kind --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu backend
  docker build -t openeval-frontend:kind --build-arg NEXT_PUBLIC_API_URL=http://localhost:8000 frontend
fi
kind load docker-image --name "$cluster" openeval-backend:kind openeval-frontend:kind

# Server-side apply, because KEDA's CRDs are too large for the client-side annotation.
$kubectl apply --server-side -f "https://github.com/kedacore/keda/releases/download/$keda/keda-${keda#v}.yaml" >/dev/null
$kubectl -n keda wait --for=condition=Available deployment --all --timeout=300s

existing=$($kubectl -n openeval get deployment openeval-backend --ignore-not-found -o name 2>/dev/null || true)
# A Job can't be updated in place; replacing it reruns the (idempotent) migrations.
if [ -n "$existing" ]; then $kubectl -n openeval delete job openeval-migrate --ignore-not-found; fi
$kubectl apply -k infra/k8s/overlays/kind
# The :kind tag never changes, so tell running pods to pick up the image just loaded.
if [ -n "$existing" ]; then
  $kubectl -n openeval rollout restart deployment openeval-backend openeval-worker openeval-frontend
fi
$kubectl -n openeval wait --for=condition=Complete job/openeval-migrate --timeout=300s
for d in llama-server jaeger openeval-backend openeval-worker openeval-frontend; do
  $kubectl -n openeval rollout status "deployment/$d" --timeout=600s
done
echo "UI http://localhost:3000   API http://localhost:8000/docs   traces http://localhost:16686"
