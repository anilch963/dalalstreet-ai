# One backend image runs everything; the command differs per container.
#   api            external ingress (the only public backend endpoint)
#   worker         ARQ, alert monitor cron only (ingestion runs as Container Apps Jobs)
#   mcp-*          7 MCP servers, internal ingress only (reachable inside the environment)

resource "azurerm_container_app_environment" "main" {
  name                       = "${local.name}-cae"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  infrastructure_subnet_id   = azurerm_subnet.apps.id
  tags                       = local.tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  lifecycle {
    ignore_changes = [infrastructure_resource_group_name]
  }
}

resource "azurerm_container_app_environment_storage" "filings" {
  name                         = "filings"
  container_app_environment_id = azurerm_container_app_environment.main.id
  account_name                 = azurerm_storage_account.files.name
  share_name                   = azurerm_storage_share.filings.name
  access_key                   = azurerm_storage_account.files.primary_access_key
  access_mode                  = "ReadWrite"
}

locals {
  mcp_servers = {
    market_data  = { port = 8101, cpu = 0.5, memory = "1Gi", filings = false }
    technicals   = { port = 8102, cpu = 0.5, memory = "1Gi", filings = false }
    flows        = { port = 8103, cpu = 0.25, memory = "0.5Gi", filings = false }
    news         = { port = 8104, cpu = 0.25, memory = "0.5Gi", filings = false }
    fundamentals = { port = 8105, cpu = 0.25, memory = "0.5Gi", filings = false }
    filings = {
      port    = 8106
      cpu     = var.rerank_enabled ? 2 : 0.5
      memory  = var.rerank_enabled ? "4Gi" : "1Gi"
      filings = true
    }
    alerts = { port = 8107, cpu = 0.25, memory = "0.5Gi", filings = false }
  }

  # Internal FQDNs are deterministic, so clients don't depend on the MCP app resources.
  mcp_app_name = { for k, _ in local.mcp_servers : k => "mcp-${replace(k, "_", "-")}" }
  mcp_urls = {
    for k, _ in local.mcp_servers :
    k => "https://${local.mcp_app_name[k]}.internal.${azurerm_container_app_environment.main.default_domain}/sse"
  }

  web_origin = "https://${azurerm_static_web_app.web.default_host_name}"

  base_env = {
    ENVIRONMENT       = var.environment
    LOG_LEVEL         = var.log_level
    CHECKPOINTER      = "redis"
    FILINGS_STORE     = "postgres"
    FILINGS_DIR       = "/data/filings"
    RERANK_ENABLED    = tostring(var.rerank_enabled)
    LANGSMITH_TRACING = tostring(var.langsmith_tracing)
    MCP_HOST          = "0.0.0.0"
  }
  # api, worker and jobs call the MCP servers
  client_env = merge(local.base_env, {
    MCP_SERVERS  = jsonencode(local.mcp_urls)
    CORS_ORIGINS = jsonencode(concat([local.web_origin], var.extra_cors_origins))
  })
  # env var -> Key Vault secret name
  secret_env = {
    DATABASE_URL                          = "database-url"
    REDIS_URL                             = "redis-url"
    OPENAI_API_KEY                        = "openai-api-key"
    JWT_SECRET                            = "jwt-secret"
    APPLICATIONINSIGHTS_CONNECTION_STRING = "appinsights-connection-string"
    LANGSMITH_API_KEY                     = "langsmith-api-key"
  }

  backend_image = "${azurerm_container_registry.main.login_server}/backend:${var.image_tag}"
}

# ---- API (external) ----------------------------------------------------------------------

resource "azurerm_container_app" "api" {
  count                        = var.deploy_apps ? 1 : 0
  name                         = "ca-api"
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  dynamic "secret" {
    for_each = local.kv_secret_ids
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = azurerm_user_assigned_identity.apps.id
    }
  }

  ingress {
    external_enabled           = true
    target_port                = 8000
    transport                  = "auto"
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.api_min_replicas
    max_replicas = var.api_max_replicas

    http_scale_rule {
      name                = "http"
      concurrent_requests = "20"
    }

    container {
      name   = "api"
      image  = local.backend_image
      cpu    = 1
      memory = "2Gi"

      dynamic "env" {
        for_each = merge(local.client_env, { OTEL_SERVICE_NAME = "api" })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secret_env
        content {
          name        = env.key
          secret_name = env.value
        }
      }

      startup_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health"
        interval_seconds        = 5
        failure_count_threshold = 24
      }
      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"
      }

      volume_mounts {
        name = "filings"
        path = "/data/filings"
      }
    }

    volume {
      name         = "filings"
      storage_name = azurerm_container_app_environment_storage.filings.name
      storage_type = "AzureFile"
    }
  }

  # apps must not start before they can pull images and read secrets
  depends_on = [
    azurerm_role_assignment.apps_acr_pull,
    azurerm_role_assignment.apps_kv_reader,
    azurerm_key_vault_secret.generated,
    azurerm_key_vault_secret.manual,
    azurerm_postgresql_flexible_server_configuration.extensions,
    azurerm_private_endpoint.redis,
  ]

  lifecycle {
    ignore_changes = [template[0].container[0].image] # rolled by the deploy workflow
  }
}

# ---- worker (no ingress) ---------------------------------------------------------------

resource "azurerm_container_app" "worker" {
  count                        = var.deploy_apps ? 1 : 0
  name                         = "ca-worker"
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  dynamic "secret" {
    for_each = local.kv_secret_ids
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = azurerm_user_assigned_identity.apps.id
    }
  }

  template {
    min_replicas = 1 # crons need exactly one always-on scheduler
    max_replicas = 1

    container {
      name    = "worker"
      image   = local.backend_image
      cpu     = 0.5
      memory  = "1Gi"
      command = ["arq", "app.workers.settings.WorkerSettings"]

      dynamic "env" {
        for_each = merge(local.client_env, {
          OTEL_SERVICE_NAME = "worker"
          WORKER_CRON_JOBS  = jsonencode(["monitor_alerts_job"])
        })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secret_env
        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }

  # apps must not start before they can pull images and read secrets
  depends_on = [
    azurerm_role_assignment.apps_acr_pull,
    azurerm_role_assignment.apps_kv_reader,
    azurerm_key_vault_secret.generated,
    azurerm_key_vault_secret.manual,
    azurerm_postgresql_flexible_server_configuration.extensions,
    azurerm_private_endpoint.redis,
  ]

  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }
}

# ---- MCP servers (internal ingress only) -----------------------------------------------

resource "azurerm_container_app" "mcp" {
  for_each                     = var.deploy_apps ? local.mcp_servers : {}
  name                         = local.mcp_app_name[each.key]
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = merge(local.tags, { component = "mcp" })

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  dynamic "secret" {
    for_each = local.kv_secret_ids
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = azurerm_user_assigned_identity.apps.id
    }
  }

  ingress {
    external_enabled           = false # internal only: not reachable from the internet
    target_port                = each.value.port
    transport                  = "http"
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.mcp_min_replicas
    max_replicas = 1 # SSE sessions are pinned to a replica

    container {
      name    = "mcp"
      image   = local.backend_image
      cpu     = each.value.cpu
      memory  = each.value.memory
      command = ["python", "-m", "mcp_servers.${each.key}"]

      dynamic "env" {
        for_each = merge(local.base_env, {
          MCP_PORT          = tostring(each.value.port)
          OTEL_SERVICE_NAME = local.mcp_app_name[each.key]
        })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secret_env
        content {
          name        = env.key
          secret_name = env.value
        }
      }

      startup_probe {
        transport               = "TCP"
        port                    = each.value.port
        interval_seconds        = 5
        failure_count_threshold = 24
      }
      liveness_probe {
        transport = "TCP"
        port      = each.value.port
      }

      dynamic "volume_mounts" {
        for_each = each.value.filings ? [1] : []
        content {
          name = "filings"
          path = "/data/filings"
        }
      }
    }

    dynamic "volume" {
      for_each = each.value.filings ? [1] : []
      content {
        name         = "filings"
        storage_name = azurerm_container_app_environment_storage.filings.name
        storage_type = "AzureFile"
      }
    }
  }

  # apps must not start before they can pull images and read secrets
  depends_on = [
    azurerm_role_assignment.apps_acr_pull,
    azurerm_role_assignment.apps_kv_reader,
    azurerm_key_vault_secret.generated,
    azurerm_key_vault_secret.manual,
    azurerm_postgresql_flexible_server_configuration.extensions,
    azurerm_private_endpoint.redis,
  ]

  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }
}
