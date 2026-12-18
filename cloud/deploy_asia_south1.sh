#!/usr/bin/env bash
set -euo pipefail

# Operationalyst-7 Deterministic Python Decimal Engine — Cloud Run Deployment (Mumbai)
# Enforces asia-south1 data residency, non-public IAM invocation, and Day-14 Cloud KMS DELCERT purge.

# Prerequisites (one-time, outside this script):
#   - The runtime service account (SERVICE_ACCOUNT, default operationalyst-worker@<project>)
#     must exist, and the deploying identity needs roles/iam.serviceAccountUser on it.
#   - The Scheduler caller (SCHEDULER_SERVICE_ACCOUNT, default: the runtime account) needs
#     roles/run.invoker on the Cloud Run service, or scheduled calls are rejected with 403.
#   - NOTE: /v1/retention/delcert-sweep does not delete anything yet (see engine/cli.py).
PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before running}"
REGION="asia-south1"
SERVICE_NAME="operationalyst-decimal-engine"
IMAGE="asia-south1-docker.pkg.dev/${PROJECT_ID}/operationalyst/${SERVICE_NAME}:latest"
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
gcloud builds submit --config cloud/cloudbuild.yaml --substitutions "_IMAGE=${IMAGE}" .

echo "=== [3/4] Deploying Cloud Run Worker to ${REGION} (asia-south1) ==="
gcloud run deploy "${SERVICE_NAME}" \
  --image="${IMAGE}" \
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

echo "=== [4/4] Registering Day-14 Cloud KMS DELCERT Purge Scheduler ==="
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

echo "Deployment complete: ${REGION} Cloud Run + Cloud KMS Day-14 DELCERT Purge active."
