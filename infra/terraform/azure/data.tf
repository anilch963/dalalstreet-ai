# ---- PostgreSQL Flexible Server 16 + pgvector (private access only) ------------------

resource "random_password" "postgres" {
  length  = 32
  special = false # goes into a URL
}

resource "azurerm_private_dns_zone" "postgres" {
  name                = "${local.name}.private.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "postgres-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = azurerm_virtual_network.main.id
}

resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "${local.unique}-pg"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  version                       = "16"
  sku_name                      = var.postgres_sku
  storage_mb                    = var.postgres_storage_mb
  auto_grow_enabled             = true
  backup_retention_days         = var.postgres_backup_retention_days
  delegated_subnet_id           = azurerm_subnet.postgres.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false
  administrator_login           = "dalaladmin"
  administrator_password        = random_password.postgres.result
  tags                          = local.tags

  dynamic "high_availability" {
    for_each = var.postgres_high_availability ? [1] : []
    content {
      mode = "ZoneRedundant"
    }
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]

  lifecycle {
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = "dalalstreet"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# pgvector must be allow-listed before `CREATE EXTENSION vector` (run by migration 0003).
resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.main.id
  value     = "VECTOR"
}

# ---- Azure Managed Redis (RediSearch + RedisJSON) via AzAPI -------------------------
# LangGraph's Redis checkpointer and the RedisVL semantic cache need RediSearch + RedisJSON.
# Modules can only be chosen at creation; combining them needs the EnterpriseCluster policy,
# and RediSearch requires NoEviction. Azure Cache for Redis (classic) can no longer be created.

resource "azapi_resource" "redis" {
  type      = "Microsoft.Cache/redisEnterprise@2025-05-01-preview"
  name      = "${local.unique}-redis"
  parent_id = azurerm_resource_group.main.id
  location  = var.location
  tags      = local.tags

  body = {
    sku = {
      name = var.redis_sku
    }
    properties = {
      minimumTlsVersion   = "1.2"
      publicNetworkAccess = "Disabled"
    }
  }

  response_export_values = ["properties.hostName"]
}

resource "azapi_resource" "redis_db" {
  type      = "Microsoft.Cache/redisEnterprise/databases@2025-05-01-preview"
  name      = "default"
  parent_id = azapi_resource.redis.id

  body = {
    properties = {
      clientProtocol           = "Encrypted"
      port                     = 10000
      clusteringPolicy         = "EnterpriseCluster"
      evictionPolicy           = "NoEviction"
      accessKeysAuthentication = "Enabled"
      modules = [
        { name = "RediSearch" },
        { name = "RedisJSON" },
      ]
    }
  }
}

data "azapi_resource_action" "redis_keys" {
  type                   = "Microsoft.Cache/redisEnterprise/databases@2025-05-01-preview"
  resource_id            = azapi_resource.redis_db.id
  action                 = "listKeys"
  response_export_values = ["primaryKey"]
}

resource "azurerm_private_dns_zone" "redis" {
  name                = "privatelink.redis.azure.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "redis" {
  name                  = "redis-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.redis.name
  virtual_network_id    = azurerm_virtual_network.main.id
}

resource "azurerm_private_endpoint" "redis" {
  name                = "${local.name}-redis-pe"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  subnet_id           = azurerm_subnet.endpoints.id
  tags                = local.tags

  private_service_connection {
    name                           = "redis"
    private_connection_resource_id = azapi_resource.redis.id
    subresource_names              = ["redisEnterprise"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "redis"
    private_dns_zone_ids = [azurerm_private_dns_zone.redis.id]
  }

  depends_on = [azapi_resource.redis_db]
}

locals {
  database_url = format(
    "postgresql+asyncpg://%s:%s@%s:5432/%s?ssl=require",
    azurerm_postgresql_flexible_server.main.administrator_login,
    random_password.postgres.result,
    azurerm_postgresql_flexible_server.main.fqdn,
    azurerm_postgresql_flexible_server_database.app.name,
  )
  redis_host = azapi_resource.redis.output.properties.hostName
  redis_url = format(
    "rediss://:%s@%s:10000/0",
    urlencode(data.azapi_resource_action.redis_keys.output.primaryKey),
    local.redis_host,
  )
}

# ---- Azure Files share for filings PDFs (mounted at /data/filings) ------------------

resource "azurerm_storage_account" "files" {
  name                            = substr("${local.flat}st", 0, 24)
  resource_group_name             = azurerm_resource_group.main.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  # SMB mounts from Container Apps use the account key.
  shared_access_key_enabled = true
  tags                      = local.tags
}

resource "azurerm_storage_share" "filings" {
  name               = "filings"
  storage_account_id = azurerm_storage_account.files.id
  quota              = 20 # GiB
}
