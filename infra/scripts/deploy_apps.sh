#!/usr/bin/env bash
# Roll every backend container app + job in one environment to a new image.
#
#   deploy_apps.sh <resource-group> <image>     e.g. dalal-staging-rg myacr.azurecr.io/backend:abc123
#
# Order: migrate job (must succeed) -> MCP servers -> api + worker -> remaining jobs.
# Writes `provisioned=true|false` and `api_url=...` to $GITHUB_OUTPUT when set.
set -euo pipefail

RG="$1"
IMAGE="$2"
az config set extension.use_dynamic_install=yes_without_prompt --only-show-errors >/dev/null
out() { if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "$1" >> "$GITHUB_OUTPUT"; fi; }

if ! az containerapp show -g "$RG" -n ca-api --query name -o tsv >/dev/null 2>&1; then
  echo "::warning::Container apps are not provisioned in $RG yet (first deployment)."
  echo "::warning::The image is in ACR; now run the Terraform workflow with deploy_apps=true."
  out "provisioned=false"
  exit 0
fi

echo "==> migrate"
az containerapp job update -g "$RG" -n job-migrate --image "$IMAGE" --output none
EXEC=$(az containerapp job start -g "$RG" -n job-migrate --query name -o tsv)
for _ in $(seq 1 90); do
  STATUS=$(az containerapp job execution show -g "$RG" -n job-migrate \
    --job-execution-name "$EXEC" --query properties.status -o tsv)
  case "$STATUS" in
    Succeeded) echo "migration succeeded"; break ;;
    Failed|Stopped|Degraded)
      echo "::error::migration $EXEC ended with status $STATUS"
      az containerapp job logs show -g "$RG" -n job-migrate --execution "$EXEC" \
        --container job 2>/dev/null | tail -50 || true
      exit 1 ;;
  esac
  sleep 10
done
[ "${STATUS:-}" = "Succeeded" ] || { echo "::error::migration timed out ($STATUS)"; exit 1; }

update_app() {
  echo "==> $1"
  az containerapp update -g "$RG" -n "$1" --image "$IMAGE" \
    --revision-suffix "r$(date +%y%m%d%H%M%S)" --output none
}

for app in $(az containerapp list -g "$RG" --query "[?starts_with(name, 'mcp-')].name" -o tsv); do
  update_app "$app"
done
update_app ca-api
update_app ca-worker

for job in $(az containerapp job list -g "$RG" --query "[?name!='job-migrate'].name" -o tsv); do
  echo "==> $job"
  az containerapp job update -g "$RG" -n "$job" --image "$IMAGE" --output none
done

# wait until the new api revision is serving
for _ in $(seq 1 60); do
  STATE=$(az containerapp show -g "$RG" -n ca-api \
    --query "properties.runningStatus" -o tsv 2>/dev/null || echo "")
  REV=$(az containerapp revision list -g "$RG" -n ca-api \
    --query "[?properties.active] | [0].properties.healthState" -o tsv)
  [ "$REV" = "Healthy" ] && break
  echo "waiting for api revision (running=$STATE health=$REV)"; sleep 10
done
[ "$REV" = "Healthy" ] || { echo "::error::api revision not healthy ($REV)"; exit 1; }

FQDN=$(az containerapp show -g "$RG" -n ca-api --query properties.configuration.ingress.fqdn -o tsv)
out "provisioned=true"
out "api_url=https://$FQDN"
echo "deployed $IMAGE to $RG (https://$FQDN)"
