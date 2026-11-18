# terraform init -backend-config=environments/staging.backend.hcl
# Created by infra/scripts/bootstrap.sh. CI overrides resource_group_name/storage_account_name
# from the TFSTATE_* repository variables; for local runs pass them with -backend-config.
resource_group_name  = "dalal-tfstate-rg"
storage_account_name = "REPLACE_ME"
container_name       = "tfstate"
key                  = "dalalstreet-staging.tfstate"
use_azuread_auth     = true
