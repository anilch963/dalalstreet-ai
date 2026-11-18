# Every runtime secret lives here. Container Apps read them by reference through the
# user-assigned identity, so secret values never appear in app definitions or the repo.
#
# Values Terraform generates: database-url, redis-url, jwt-secret, appinsights-connection-string.
# Values YOU set once (Terraform only creates a placeholder and never overwrites them):
#   az keyvault secret set --vault-name <kv> --name openai-api-key   --value "sk-..."
#   az keyvault secret set --vault-name <kv> --name langsmith-api-key --value "..."   (optional)

resource "azurerm_key_vault" "main" {
  name                       = substr("${local.flat}kv", 0, 24)
  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  enable_rbac_authorization  = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = var.environment == "prod"
  tags                       = local.tags
}

# Whoever runs Terraform (you locally, or the GitHub OIDC identity) writes secrets.
resource "azurerm_role_assignment" "deployer_kv_officer" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "apps_kv_reader" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
}

# RBAC assignments take a minute to propagate before data-plane writes succeed.
resource "time_sleep" "kv_rbac" {
  depends_on      = [azurerm_role_assignment.deployer_kv_officer]
  create_duration = "60s"
}

resource "random_password" "jwt" {
  length  = 64
  special = false
}

locals {
  generated_secrets = {
    "database-url"                  = local.database_url
    "redis-url"                     = local.redis_url
    "jwt-secret"                    = random_password.jwt.result
    "appinsights-connection-string" = azurerm_application_insights.main.connection_string
  }
  manual_secrets = ["openai-api-key", "langsmith-api-key"]
}

resource "azurerm_key_vault_secret" "generated" {
  # keys only: for_each may not carry sensitive values
  for_each     = toset(["database-url", "redis-url", "jwt-secret", "appinsights-connection-string"])
  name         = each.key
  value        = local.generated_secrets[each.key]
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [time_sleep.kv_rbac]
}

resource "azurerm_key_vault_secret" "manual" {
  for_each     = toset(local.manual_secrets)
  name         = each.key
  value        = "set-me" # placeholder; set the real value with `az keyvault secret set`
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [time_sleep.kv_rbac]

  lifecycle {
    ignore_changes = [value, tags]
  }
}

locals {
  # name -> versionless secret id (apps always pick up the latest version on restart)
  kv_secret_ids = merge(
    { for k, s in azurerm_key_vault_secret.generated : k => s.versionless_id },
    { for k, s in azurerm_key_vault_secret.manual : k => s.versionless_id },
  )
}
