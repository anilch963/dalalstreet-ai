# ---- required ----------------------------------------------------------------------------

variable "subscription_id" {
  description = "Azure subscription ID to deploy into."
  type        = string
}

variable "environment" {
  description = "Environment name: staging or prod."
  type        = string
  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be staging or prod."
  }
}

# ---- general -----------------------------------------------------------------------------

variable "prefix" {
  description = "Short lowercase name prefix (letters/digits, max 8)."
  type        = string
  default     = "dalal"
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,7}$", var.prefix))
    error_message = "prefix must be 2-8 lowercase letters/digits, starting with a letter."
  }
}

variable "location" {
  description = "Azure region for everything except Static Web Apps."
  type        = string
  default     = "centralindia"
}

variable "static_web_app_location" {
  description = "Static Web Apps is only offered in a few regions (content is served globally)."
  type        = string
  default     = "eastasia"
}

variable "tags" {
  description = "Extra tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "alert_email" {
  description = "Email for the monthly budget alert. Empty = no budget resource."
  type        = string
  default     = ""
}

variable "monthly_budget_inr" {
  description = "Monthly budget (INR) for the resource group; alerts at 80% and 100% forecast."
  type        = number
  default     = 15000
}

# ---- application -------------------------------------------------------------------------

variable "deploy_apps" {
  description = "false on the very first apply (no image in ACR yet): creates only the foundation."
  type        = bool
  default     = true
}

variable "image_tag" {
  description = "Backend image tag used when apps are first created. CD rolls new tags afterwards."
  type        = string
  default     = "latest"
}

variable "log_level" {
  type    = string
  default = "INFO"
}

variable "extra_cors_origins" {
  description = "Allowed browser origins besides the Static Web App (e.g. a custom domain)."
  type        = list(string)
  default     = []
}

variable "rerank_enabled" {
  description = "Cross-encoder reranking in the filings MCP server. Needs the image built with EXTRAS='azure rerank' and ~4 GiB memory."
  type        = bool
  default     = false
}

variable "langsmith_tracing" {
  description = "Enable LangSmith tracing (set the langsmith-api-key secret in Key Vault)."
  type        = bool
  default     = false
}

variable "api_min_replicas" {
  type    = number
  default = 1
}

variable "api_max_replicas" {
  type    = number
  default = 3
}

variable "mcp_min_replicas" {
  description = "MCP servers hold SSE sessions; 1 avoids cold starts on the first analysis."
  type        = number
  default     = 1
}

# ---- data services -----------------------------------------------------------------------

variable "postgres_sku" {
  description = "Flexible Server SKU, e.g. B_Standard_B1ms (staging) or GP_Standard_D2ds_v5 (prod)."
  type        = string
  default     = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  type    = number
  default = 32768
}

variable "postgres_backup_retention_days" {
  type    = number
  default = 7
}

variable "postgres_high_availability" {
  description = "Zone-redundant HA (doubles the server cost; needs a General Purpose SKU)."
  type        = bool
  default     = false
}

variable "redis_sku" {
  description = "Azure Managed Redis SKU, e.g. Balanced_B0 (staging) or Balanced_B1 (prod)."
  type        = string
  default     = "Balanced_B0"
}

variable "acr_sku" {
  type    = string
  default = "Basic"
}

variable "static_web_app_sku" {
  description = "Free or Standard."
  type        = string
  default     = "Free"
}

# ---- network -----------------------------------------------------------------------------

variable "vnet_cidr" {
  type    = string
  default = "10.40.0.0/16"
}
