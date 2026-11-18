#!/usr/bin/env bash
# One-time Azure bootstrap for DalalStreet AI (run in Azure Cloud Shell or anywhere with `az`).
#
#   SUBSCRIPTION_ID=<sub-id> GITHUB_REPO=<owner>/<repo> ./infra/scripts/bootstrap.sh
#
# Creates:
#   1. Terraform remote state: resource group + storage account + `tfstate` container (Entra auth)
#   2. An Entra app registration + service principal for GitHub Actions, with OIDC federated
#      credentials (no client secret is ever created)
#   3. Role assignments for that principal:
#        Contributor + Role Based Access Control Administrator on the subscription
#        (Terraform creates resource groups and role assignments for the apps' identity)
#        Storage Blob Data Contributor on the state storage account
# Prints the values to store as GitHub repository variables.
set -euo pipefail

: "${SUBSCRIPTION_ID:?set SUBSCRIPTION_ID}"
: "${GITHUB_REPO:?set GITHUB_REPO=owner/repo}"
LOCATION="${LOCATION:-centralindia}"
PREFIX="${PREFIX:-dalal}"
STATE_RG="${STATE_RG:-${PREFIX}-tfstate-rg}"
APP_NAME="${APP_NAME:-dalalstreet-github-deploy}"

az account set --subscription "$SUBSCRIPTION_ID"
TENANT_ID=$(az account show --query tenantId -o tsv)

for rp in Microsoft.App Microsoft.ContainerRegistry Microsoft.DBforPostgreSQL Microsoft.Cache \
          Microsoft.KeyVault Microsoft.OperationalInsights Microsoft.Insights Microsoft.Web \
          Microsoft.Storage Microsoft.Network Microsoft.Consumption; do
  az provider register --namespace "$rp" --output none
done

echo "==> Terraform state"
az group create --name "$STATE_RG" --location "$LOCATION" --output none
STATE_SA=$(az storage account list -g "$STATE_RG" --query "[0].name" -o tsv)
if [ -z "$STATE_SA" ]; then
  STATE_SA="${PREFIX}tfstate$(tr -dc 'a-z0-9' </dev/urandom | head -c 6)"
  az storage account create -g "$STATE_RG" -n "$STATE_SA" -l "$LOCATION" \
    --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
    --allow-blob-public-access false --allow-shared-key-access false --output none
  az storage account blob-service-properties update -g "$STATE_RG" --account-name "$STATE_SA" \
    --enable-versioning true --enable-delete-retention true --delete-retention-days 14 \
    --output none
fi
STATE_SA_ID=$(az storage account show -g "$STATE_RG" -n "$STATE_SA" --query id -o tsv)
# the person running this script also gets state access (for `terraform output` locally)
ME=$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)
if [ -n "$ME" ]; then
  az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
    --role "Storage Blob Data Contributor" --scope "$STATE_SA_ID" --output none || true
fi
sleep 30 # RBAC propagation before the data-plane call below
az storage container create --name tfstate --account-name "$STATE_SA" --auth-mode login \
  --output none

echo "==> GitHub OIDC identity"
APP_ID=$(az ad app list --display-name "$APP_NAME" --query "[0].appId" -o tsv)
if [ -z "$APP_ID" ]; then
  APP_ID=$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)
fi
SP_ID=$(az ad sp list --filter "appId eq '$APP_ID'" --query "[0].id" -o tsv)
if [ -z "$SP_ID" ]; then
  SP_ID=$(az ad sp create --id "$APP_ID" --query id -o tsv)
fi

add_fic() { # name subject
  if ! az ad app federated-credential list --id "$APP_ID" --query "[].name" -o tsv | grep -qx "$1"; then
    az ad app federated-credential create --id "$APP_ID" --parameters "{
      \"name\": \"$1\",
      \"issuer\": \"https://token.actions.githubusercontent.com\",
      \"subject\": \"$2\",
      \"audiences\": [\"api://AzureADTokenExchange\"]
    }" --output none
  fi
}
add_fic gh-env-staging     "repo:${GITHUB_REPO}:environment:staging"
add_fic gh-env-production  "repo:${GITHUB_REPO}:environment:production"
add_fic gh-pull-request    "repo:${GITHUB_REPO}:pull_request"
add_fic gh-main            "repo:${GITHUB_REPO}:ref:refs/heads/main"

echo "==> Role assignments"
SUB_SCOPE="/subscriptions/${SUBSCRIPTION_ID}"
for role in "Contributor" "Role Based Access Control Administrator"; do
  az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
    --role "$role" --scope "$SUB_SCOPE" --output none || true
done
az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
  --role "Storage Blob Data Contributor" --scope "$STATE_SA_ID" --output none || true

cat <<EOF

Done. Add these as GitHub *repository variables* (Settings > Secrets and variables > Actions >
Variables). They are identifiers, not secrets:

  AZURE_CLIENT_ID          = $APP_ID
  AZURE_TENANT_ID          = $TENANT_ID
  AZURE_SUBSCRIPTION_ID    = $SUBSCRIPTION_ID
  TFSTATE_RESOURCE_GROUP   = $STATE_RG
  TFSTATE_STORAGE_ACCOUNT  = $STATE_SA

Then create GitHub environments `staging` and `production` (add required reviewers to
`production`). See docs/DEPLOYMENT.md.
EOF
