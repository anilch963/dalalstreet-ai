# React build is deployed here by the deploy workflow (deployment token fetched at runtime
# with `az staticwebapp secrets list`, so no token is stored in GitHub).
resource "azurerm_static_web_app" "web" {
  name                = "${local.name}-web"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.static_web_app_location
  sku_tier            = var.static_web_app_sku
  sku_size            = var.static_web_app_sku
  tags                = local.tags
}
