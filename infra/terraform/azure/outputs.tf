output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "acr_name" {
  value = azurerm_container_registry.main.name
}

output "acr_login_server" {
  value = azurerm_container_registry.main.login_server
}

output "key_vault_name" {
  value = azurerm_key_vault.main.name
}

output "api_url" {
  value = try("https://${azurerm_container_app.api[0].ingress[0].fqdn}", null)
}

output "web_url" {
  value = local.web_origin
}

output "static_web_app_name" {
  value = azurerm_static_web_app.web.name
}

output "mcp_urls" {
  description = "Internal-only MCP endpoints (resolvable inside the Container Apps environment)."
  value       = local.mcp_urls
}

output "postgres_fqdn" {
  value = azurerm_postgresql_flexible_server.main.fqdn
}

output "redis_host" {
  value = local.redis_host
}

output "filings_share" {
  value = {
    storage_account = azurerm_storage_account.files.name
    share           = azurerm_storage_share.filings.name
  }
}

output "app_insights_name" {
  value = azurerm_application_insights.main.name
}
