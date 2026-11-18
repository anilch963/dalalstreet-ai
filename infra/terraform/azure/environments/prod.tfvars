# terraform plan -var-file=environments/prod.tfvars -var subscription_id=<SUBSCRIPTION_ID>
environment             = "prod"
prefix                  = "dalal"
location                = "centralindia"
static_web_app_location = "eastasia"
vnet_cidr               = "10.41.0.0/16"

postgres_sku                   = "GP_Standard_D2ds_v5"
postgres_backup_retention_days = 14
postgres_high_availability     = false # true doubles the DB cost
redis_sku                      = "Balanced_B1"
acr_sku                        = "Standard"
static_web_app_sku             = "Standard"

api_min_replicas = 1
api_max_replicas = 5
mcp_min_replicas = 1

extra_cors_origins = [] # e.g. ["https://app.example.in"] for a custom domain
alert_email        = ""
monthly_budget_inr = 50000
