#!/usr/bin/env bash
set -euo pipefail

# Operationalyst-7 Deterministic Python Decimal Engine — Cloud Run Deployment (Mumbai)
# Enforces asia-south1 data residency, non-public IAM invocation, and Day-14 Cloud KMS DELCERT purge.

# Prerequisites (one-time, outside this script):
#   - The runtime service account (SERVICE_ACCOUNT, default operationalyst-worker@<project>)
#     must exist, and the deploying identity needs roles/iam.serviceAccountUser on it.
#   - The Scheduler caller (SCHEDULER_SERVICE_ACCOUNT, default: the runtime account) needs
#     roles/run.invoker on the Cloud Run service, or scheduled calls are rejected with 403.
#   - NOTE: /v1/retention/delcert-sweep returns 501 (the engine stores no client data), so the
#     nightly Scheduler job is only registered when ENABLE_DELCERT_SCHEDULER=1.
PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before running}"
REGION="asia-south1"
SERVICE_NAME="operationalyst-decimal-engine"
IMAGE_REPO="asia-south1-docker.pkg.dev/${PROJECT_ID}/operationalyst/${SERVICE_NAME}"
# Tag each build with its commit, then deploy the exact digest that was built, so
# the release is the artifact CI checked even if a tag is moved in the meantime.
IMAGE_TAG="${IMAGE_TAG:-${GITHUB_SHA:-$(git rev-parse HEAD 2>/dev/null || date -u +%Y%m%d%H%M%S)}}"
IMAGE="${IMAGE_REPO}:${IMAGE_TAG}"
KMS_KEYRING="operationalyst-kms-mum"
KMS_KEY="audit-ephemeral-dek"
KMS_KEY_RESOURCE="projects/${PROJECT_ID}/locations/${REGION}/keyRings/${KMS_KEYRING}/cryptoKeys/${KMS_KEY}"
SERVICE_ACCOUNT="${SERVICE_ACCOUNT:-operationalyst-worker@${PROJECT_ID}.iam.gserviceaccount.com}"
# Identity Cloud Scheduler uses to call the service (defaults to the runtime account).
SCHEDULER_SERVICE_ACCOUNT="${SCHEDULER_SERVICE_ACCOUNT:-${SERVICE_ACCOUNT}}"

echo "=== [1/4] Verifying Cloud KMS KeyRing & DEK in ${REGION} ==="
gcloud kms keyrings describe "${KMS_KEYRING}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud kms keyrings create "${KMS_KEYRING}" --location="${REGION}" --project="${PROJECT_ID}"

gcloud kms keys describe "${KMS_KEY}" --keyring="${KMS_KEYRING}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud kms keys create "${KMS_KEY}" \
    --keyring="${KMS_KEYRING}" \
    --location="${REGION}" \
    --purpose="encryption" \
    --rotation-period="30d" \
    --next-rotation-time="$(date -u -d '+30 days' +%Y-%m-%dT%H:%M:%SZ)" \
    --project="${PROJECT_ID}"

echo "=== [2/4] Building & Pushing Container Image ==="
# Take the digest from this build's own result (not a later tag lookup), so the
# release is exactly what this invocation built even if the tag is reassigned.
# --suppress-logs keeps stdout to the formatted result; full logs stay in Cloud Build.
IMAGE_DIGEST="$(gcloud builds submit --config cloud/cloudbuild.yaml --substitutions "_IMAGE=${IMAGE}" \
  --project="${PROJECT_ID}" --suppress-logs --format='value(results.images[0].digest)' .)"
if [[ ! "${IMAGE_DIGEST}" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Could not read a valid image digest from this build (got: '${IMAGE_DIGEST}'); refusing to deploy." >&2
  exit 1
fi
DEPLOY_IMAGE="${IMAGE_REPO}@${IMAGE_DIGEST}"
echo "Built ${IMAGE} -> ${DEPLOY_IMAGE}"

echo "=== [3/4] Deploying Cloud Run Worker to ${REGION} (asia-south1) ==="
gcloud run deploy "${SERVICE_NAME}" \
  --image="${DEPLOY_IMAGE}" \
  --region="${REGION}" \
  --platform="managed" \
  --no-allow-unauthenticated \
  --service-account="${SERVICE_ACCOUNT}" \
  --set-env-vars="CLOUD_REGION=${REGION},TZ=Asia/Kolkata,DELCERT_RETENTION_DAYS=14,CLOUD_KMS_KEY=${KMS_KEY_RESOURCE}" \
  --memory="1Gi" \
  --cpu="1" \
  --max-instances="10" \
  --project="${PROJECT_ID}"

SERVICE_URL="$(gcloud run services describe "${SERVICE_NAME}" --region="${REGION}" --project="${PROJECT_ID}" --format='value(status.url)')"
echo "Deployed ${SERVICE_NAME} at ${SERVICE_URL}"

# The engine stores no client data and /v1/retention/delcert-sweep answers 501, so
# registering a nightly job would only schedule failures. Opt in once a real purge
# exists where client data is stored.
if [ "${ENABLE_DELCERT_SCHEDULER:-0}" = "1" ]; then
echo "=== [4/4] Registering Day-14 DELCERT sweep scheduler ==="
gcloud scheduler jobs create http operationalyst-delcert-day14-purge \
  --location="${REGION}" \
  --schedule="0 2 * * *" \
  --time-zone="Asia/Kolkata" \
  --uri="${SERVICE_URL}/v1/retention/delcert-sweep" \
  --http-method="POST" \
  --oidc-service-account-email="${SCHEDULER_SERVICE_ACCOUNT}" \
  --oidc-token-audience="${SERVICE_URL}" \
  --project="${PROJECT_ID}" \
  || gcloud scheduler jobs update http operationalyst-delcert-day14-purge \
    --location="${REGION}" \
    --schedule="0 2 * * *" \
    --time-zone="Asia/Kolkata" \
    --uri="${SERVICE_URL}/v1/retention/delcert-sweep" \
    --http-method="POST" \
    --oidc-service-account-email="${SCHEDULER_SERVICE_ACCOUNT}" \
    --oidc-token-audience="${SERVICE_URL}" \
    --project="${PROJECT_ID}"
else
  echo "=== [4/4] Skipping the Day-14 DELCERT sweep scheduler ==="
  echo "WARNING: no Day-14 purge is active. This engine stores no client data and its sweep endpoint performs no deletion." >&2
  echo "Run Day-14 deletion where client data is stored; set ENABLE_DELCERT_SCHEDULER=1 only once that exists." >&2
  # A job created by an earlier run of this script would keep calling the endpoint
  # (now 501), so pause it if it exists; a missing job is fine.
  if gcloud scheduler jobs describe operationalyst-delcert-day14-purge \
      --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    gcloud scheduler jobs pause operationalyst-delcert-day14-purge \
      --location="${REGION}" --project="${PROJECT_ID}" \
      && echo "Paused the existing operationalyst-delcert-day14-purge job." >&2 \
      || echo "WARNING: could not pause the existing operationalyst-delcert-day14-purge job." >&2
  fi
fi

echo "Deployment complete: ${SERVICE_NAME} in ${REGION} running ${DEPLOY_IMAGE}."
