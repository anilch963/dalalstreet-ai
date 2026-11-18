# Container Apps Jobs. Cron expressions are evaluated in UTC; IST = UTC+05:30.
# `--scheduled` makes a job skip NSE holidays/weekends (same as the ARQ crons).

locals {
  scheduled_jobs = {
    prices = { # 16:00 IST Mon-Fri, after the close
      cron    = "30 10 * * 1-5"
      args    = ["python", "-m", "app.scripts.ingest", "prices", "--scheduled"]
      timeout = 1800
    }
    "fii-dii" = { # 18:30 IST Mon-Fri, after NSE publishes provisional flows
      cron    = "0 13 * * 1-5"
      args    = ["python", "-m", "app.scripts.ingest", "fii-dii", "--scheduled"]
      timeout = 600
    }
    news = { # every 10 minutes
      cron    = "*/10 * * * *"
      args    = ["python", "-m", "app.scripts.ingest", "news"]
      timeout = 300
    }
    fundamentals = { # 07:30 IST Mon-Fri
      cron    = "0 2 * * 1-5"
      args    = ["python", "-m", "app.scripts.ingest", "fundamentals"]
      timeout = 1800
    }
    digests = { # 16:35 IST Mon-Fri, after prices land
      cron    = "5 11 * * 1-5"
      args    = ["python", "-m", "app.scripts.ingest", "digests", "--scheduled"]
      timeout = 1800
    }
  }

  manual_jobs = {
    # Run by the deploy workflow before rolling new app revisions.
    migrate = {
      args    = ["sh", "-c", "alembic upgrade head && python -m app.scripts.seed_symbols"]
      timeout = 900
      memory  = "1Gi"
      cpu     = 0.5
    }
    # Upload PDFs + manifest.yaml to the `filings` file share, then start this job.
    "ingest-filings" = {
      args    = ["python", "-m", "app.scripts.ingest_filings"]
      timeout = 3600
      memory  = "2Gi"
      cpu     = 1
    }
  }

  jobs = merge(
    {
      for k, j in local.scheduled_jobs : k => merge(j, {
        scheduled = true
        cpu       = 0.5
        memory    = "1Gi"
      })
    },
    { for k, j in local.manual_jobs : k => merge(j, { scheduled = false, cron = null }) },
  )
}

resource "azurerm_container_app_job" "main" {
  for_each                     = var.deploy_apps ? local.jobs : {}
  name                         = "job-${each.key}"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.main.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = each.value.timeout
  replica_retry_limit          = each.value.scheduled ? 1 : 0
  tags                         = merge(local.tags, { component = "job" })

  dynamic "schedule_trigger_config" {
    for_each = each.value.scheduled ? [1] : []
    content {
      cron_expression          = each.value.cron
      parallelism              = 1
      replica_completion_count = 1
    }
  }

  dynamic "manual_trigger_config" {
    for_each = each.value.scheduled ? [] : [1]
    content {
      parallelism              = 1
      replica_completion_count = 1
    }
  }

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
    container {
      name    = "job"
      image   = local.backend_image
      cpu     = each.value.cpu
      memory  = each.value.memory
      command = each.value.args

      dynamic "env" {
        for_each = merge(local.client_env, { OTEL_SERVICE_NAME = "job-${each.key}" })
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
    ignore_changes = [template[0].container[0].image]
  }
}
