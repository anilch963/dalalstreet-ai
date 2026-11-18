# terraform plan -var-file=environments/staging.tfvars -var subscription_id=<SUBSCRIPTION_ID>
environment             = "staging"
prefix                  = "dalal"
location                = "centralindia"
static_web_app_location = "eastasia"

postgres_sku                   = "B_Standard_B1ms"
postgres_backup_retention_days = 7
redis_sku                      = "Balanced_B0"
acr_sku                        = "Basic"
static_web_app_sku             = "Free"

api_min_replicas = 1
api_max_replicas = 2
mcp_min_replicas = 1

alert_email        = "" # set to get budget alerts
monthly_budget_inr = 25000
