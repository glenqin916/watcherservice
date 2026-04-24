#!/usr/bin/env bash
#
# deploy_gke.sh — Build, push, and deploy WatcherService to GKE
#
# Prerequisites:
#   - gcloud CLI authenticated with a project
#   - Docker authenticated to GCR: gcloud auth configure-docker
#   - A GKE cluster already created
#
# Usage:
#   export GCP_PROJECT=my-gcp-project
#   export GKE_CLUSTER=my-cluster
#   export GKE_ZONE=us-central1-a
#   ./deploy_gke.sh

set -euo pipefail

PROJECT="${GCP_PROJECT:?Set GCP_PROJECT}"
CLUSTER="${GKE_CLUSTER:?Set GKE_CLUSTER}"
ZONE="${GKE_ZONE:?Set GKE_ZONE}"
REGISTRY=us-central1-docker.pkg.dev/$GCP_PROJECT/watcherservice
TAG="$(date +%Y%m%d-%H%M%S)"

echo "==> Connecting to GKE cluster ${CLUSTER} in ${ZONE} …"
gcloud container clusters get-credentials "${CLUSTER}" --zone "${ZONE}" --project "${PROJECT}"

echo "==> Building and pushing Docker images …"
for svc in api poller evaluator notifier; do
    IMAGE="${REGISTRY}/watcherservice-${svc}:${TAG}"
    echo "    Building ${IMAGE} …"
    docker build -t "${IMAGE}" -f "Dockerfile.${svc}" .
    docker push "${IMAGE}"
    # Also tag as :latest
    docker tag "${IMAGE}" "${REGISTRY}/watcherservice-${svc}:latest"
    docker push "${REGISTRY}/watcherservice-${svc}:latest"
done

echo "==> Updating K8s manifests with project ID …"
cd k8s
for f in api.yaml poller.yaml evaluator.yaml notifier.yaml; do
    sed -i "s|gcr.io/PROJECT_ID|${REGISTRY}|g" "${f}"
done

echo "==> Applying Kubernetes manifests …"
kubectl apply -f namespace.yaml
kubectl apply -f config.yaml
kubectl apply -f postgres.yaml
kubectl apply -f redis.yaml
kubectl apply -f rabbitmq.yaml

echo "    Waiting for infra pods …"
kubectl -n watcherservice wait --for=condition=ready pod -l app=postgres --timeout=120s
kubectl -n watcherservice wait --for=condition=ready pod -l app=redis --timeout=60s
kubectl -n watcherservice wait --for=condition=ready pod -l app=rabbitmq --timeout=90s

kubectl apply -f api.yaml
kubectl apply -f poller.yaml
kubectl apply -f evaluator.yaml
kubectl apply -f notifier.yaml

echo "==> Deployment complete!  Pods:"
kubectl -n watcherservice get pods

echo ""
echo "API external IP (may take a minute to provision):"
kubectl -n watcherservice get svc api
