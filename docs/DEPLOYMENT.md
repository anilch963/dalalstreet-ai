# Deploying DalalStreet AI to Azure

Two environments, **staging** and **prod**, each in its own resource group, both created from
the Terraform in `infra/terraform/azure`. GitHub Actions builds once, deploys to staging,
smoke-tests it, waits for a manual approval, then promotes the **same image** to prod.
Azure authentication uses OIDC federated credentials, so no Azure secret is stored in GitHub.

## 1. Architecture

```
                 Internet
                    │
   ┌────────────────┴───────────────┐
   │ Static Web App (React build)   │──── browser calls ───┐
   └────────────────────────────────┘                      │ HTTPS + CORS
                                                           ▼
 ┌─────────────────── Container Apps environment (VNet) ─────────────────────┐
 │  ca-api (external ingress :8000)   ca-worker (ARQ: alert monitor only)    │
 │      │  https://mcp-*.internal.<env-domain>/sse   (internal ingress only) │
 │  mcp-market-data mcp-technicals mcp-flows mcp-news mcp-fundamentals       │
 │  mcp-filings (Azure Files /data/filings)  mcp-alerts                      │
 │  Jobs: job-prices job-fii-dii job-news job-fundamentals job-digests       │
 │        job-migrate (manual, run by CD)   job-ingest-filings (manual)      │
 └───────────┬──────────────────────────────┬─────────────────────────────────┘
             │ delegated subnet              │ private endpoint
   PostgreSQL Flexible Server 16       Azure Managed Redis
   (pgvector, no public access)        (RediSearch + RedisJSON, no public access)

 Key Vault (all secrets, read by the apps' managed identity) · ACR (pull by managed identity)
 Log Analytics + Application Insights · Azure Files share `filings`
```

| Component | Azure service | Notes |
|---|---|---|
| API | Container App `ca-api` | Only public backend endpoint; 1–N replicas (HTTP scaling) |
| MCP servers ×7 | Container Apps `mcp-*` | `external_enabled = false`, so they can't be reached from the internet |
| Worker | Container App `ca-worker` | `WORKER_CRON_JOBS=["monitor_alerts_job"]` |
| Scheduled ingestion | Container Apps Jobs | Cron is evaluated in UTC (see the table below); `--scheduled` skips NSE holidays |
| Database | PostgreSQL Flexible Server 16 | `azure.extensions=VECTOR` allow-lists pgvector for migration 0003 |
| Cache, checkpoints, alerts | Azure Managed Redis | Azure Cache for Redis can no longer be created, so Managed Redis is the only option. LangGraph checkpoints and the semantic cache need RediSearch + RedisJSON. Created with AzAPI |
| Secrets | Key Vault (RBAC) | Apps reference secrets through the user-assigned identity |
| Images | ACR (one per environment) | Prod receives images only through `az acr import` from staging |
| Telemetry | Log Analytics + App Insights | Container stdout goes to Log Analytics; traces go to App Insights (`azure` extra) |
| Frontend | Static Web Apps | SPA fallback configured in `frontend/public/staticwebapp.config.json` |

Job schedules (IST → UTC):

| Job | IST | UTC cron |
|---|---|---|
| job-prices | 16:00 Mon–Fri | `30 10 * * 1-5` |
| job-fii-dii | 18:30 Mon–Fri | `0 13 * * 1-5` |
| job-news | every 10 min | `*/10 * * * *` |
| job-fundamentals | 07:30 Mon–Fri | `0 2 * * 1-5` |
| job-digests | 16:35 Mon–Fri | `5 11 * * 1-5` |
| ca-worker alert monitor | every minute, 09:15–15:30 | ARQ in IST, inside the worker |

## 2. Values you need to provide

| Value | Where it goes | Example |
|---|---|---|
| Azure **subscription ID** | `bootstrap.sh`, GitHub variable | `xxxxxxxx-...` |
| Azure **tenant ID** | printed by `bootstrap.sh` → GitHub variable | |
| **GitHub repo** `owner/repo` | `bootstrap.sh` (OIDC subjects) | `your-user/dalalstreet-ai` |
| **OpenAI API key** | Key Vault secret `openai-api-key` (both environments) | `sk-...` |
| Region | `environments/*.tfvars` → `location` | `centralindia` (default) |
| Name prefix | tfvars `prefix` **and** `PREFIX` in `deploy.yml` (must match) | `dalal` (default) |
| Production approvers | GitHub environment `production` → required reviewers | your GitHub user |
| *Optional:* budget email | tfvars `alert_email` | |
| *Optional:* LangSmith key | Key Vault secret `langsmith-api-key` + `langsmith_tracing = true` | |
| *Optional:* custom domain | Static Web App custom domain + tfvars `extra_cors_origins` | `https://app.example.in` |

Everything else is generated: the Postgres password, JWT secret, Redis key and App Insights
connection string are created by Terraform and stored only in Key Vault (and the Terraform
state, which lives in a private, Entra-auth-only storage account).

## 3. Prerequisites

- An Azure subscription where you are **Owner** (bootstrap creates role assignments).
- The repo pushed to GitHub.
- The `az` CLI. Azure Cloud Shell (https://shell.azure.com) has it, as well as Terraform,
  if you'd rather not install anything locally. You don't need Docker or Terraform on your
  machine: images are built and Terraform is applied in GitHub Actions.

## 4. First-time setup

### 4.1 Bootstrap: state storage + GitHub OIDC identity (once)

```bash
az login
git clone https://github.com/<owner>/<repo>.git && cd <repo>
SUBSCRIPTION_ID=<subscription-id> GITHUB_REPO=<owner>/<repo> bash infra/scripts/bootstrap.sh
```

It prints five values. Add them in GitHub under **Settings → Secrets and variables → Actions →
Variables** (they are identifiers, not secrets):
`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `TFSTATE_RESOURCE_GROUP`,
`TFSTATE_STORAGE_ACCOUNT`.

### 4.2 GitHub environments

**Settings → Environments**:
- `staging`: no protection rules.
- `production`: add **Required reviewers** (yourself). This is the manual approval gate for
  prod deploys and prod Terraform applies. Optionally restrict deployment branches to `main`.

### 4.3 Foundation infrastructure (no apps yet: no image exists)

GitHub → **Actions → Terraform → Run workflow**: `environment = staging`,
`deploy_apps = false`. Repeat for `prod` (this one waits for your approval).

This takes about 20–30 minutes; Managed Redis and Postgres are the slow parts. It creates
everything except the container apps and jobs.

### 4.4 Put the OpenAI key in Key Vault (each environment)

```bash
KV=$(az keyvault list -g dalal-staging-rg --query "[0].name" -o tsv)
az role assignment create --assignee "$(az ad signed-in-user show --query id -o tsv)" \
  --role "Key Vault Secrets Officer" --scope "$(az keyvault show -n $KV --query id -o tsv)"
az keyvault secret set --vault-name "$KV" --name openai-api-key --value "sk-..."
# same for dalal-prod-rg (the prod key can be a separate OpenAI project key)
```

Terraform only ever writes a `set-me` placeholder for this secret and ignores later changes,
so your key is never in Git or in Terraform variables.

### 4.5 Build the first image

**Actions → Deploy → Run workflow** (on `main`). The build job pushes `backend:<sha>` and
`backend:latest` to the staging ACR. The deploy jobs then report *"apps are not provisioned yet"*
and skip. After you approve the prod job, it copies the image into the prod ACR.

### 4.6 Create the apps

**Actions → Terraform → Run workflow**: `environment = staging`, `deploy_apps = true`, then
the same for `prod`. The apps start from `backend:latest`.

### 4.7 First real deploy

Run **Deploy** again (or push to `main`). The flow is:

```
test → build → deploy-staging → smoke-staging → [approve] → deploy-prod → smoke-prod
```

`deploy-staging` and `deploy-prod` each run these steps:
1. `job-migrate`, which runs `alembic upgrade head` and seeds the NIFTY 50 symbols. It must
   succeed before anything else changes.
2. Roll the MCP apps, then `ca-api` and `ca-worker`, then the other jobs, all to the new image.
3. Wait until the new API revision is Healthy.
4. Build the frontend with `VITE_API_BASE_URL=https://<api-fqdn>` and upload it to the Static
   Web App. The deployment token is fetched at runtime and masked; it is never stored.

The smoke test (`infra/scripts/smoke_test.sh`) checks:
- `/health` reports `status: ok` (Postgres + Redis reachable)
- symbol search returns TCS (API → internal MCP → Postgres)
- CORS allows the frontend origin
- the SPA index and client-side route fallback load

It makes no LLM calls.

### 4.8 Load initial data (optional, once per environment)

The scheduled jobs fill data over time. To backfill now:

```bash
RG=dalal-staging-rg
az containerapp job start -g $RG -n job-prices        # ~2y OHLCV backfill for NIFTY 50
az containerapp job start -g $RG -n job-fundamentals
az containerapp job start -g $RG -n job-news
# Filings RAG: upload PDFs + manifest.yaml to the `filings` share, then ingest
SA=$(az storage account list -g $RG --query "[0].name" -o tsv)
az storage file upload-batch --account-name $SA --destination filings --source data/filings
az containerapp job start -g $RG -n job-ingest-filings
# follow any execution
az containerapp job execution list -g $RG -n job-prices -o table
```

## 5. Day-to-day

| Task | How |
|---|---|
| Deploy | Merge to `main` → Deploy runs → approve **production** in the run page |
| Infra change | Open a PR (Terraform posts fmt/validate + plans for both environments) → merge → run **Terraform** for staging, then prod |
| Rotate the OpenAI key | `az keyvault secret set ...`, then `az containerapp revision restart` (or deploy) |
| Logs | Portal → Container App → Log stream, or Log Analytics: `ContainerAppConsoleLogs_CL \| where ContainerAppName_s == "ca-api"` |
| Traces / failures | Application Insights → Transaction search / Failures |
| Roll back | Re-run an older successful **Deploy** run (images are immutable per SHA), or `az containerapp update -g <rg> -n ca-api --image <acr>/backend:<old-sha>` |
| Enable reranking | tfvars `rerank_enabled = true`, `BACKEND_EXTRAS: azure rerank` in deploy.yml (image grows ~1 GB; mcp-filings gets 2 vCPU / 4 GiB) |

## 6. Estimated monthly cost

**These are estimates.** They are based on Azure list prices (pay-as-you-go, USD) as I know
them, not fetched live, and are for light traffic. Region prices differ slightly. Check them
with the [Azure Pricing Calculator](https://azure.microsoft.com/pricing/calculator/) before you
commit; the budget alert (`alert_email`) warns you if actual spend crosses 80%.

| Resource | Staging | Prod |
|---|---|---|
| Container Apps: api 1 vCPU/2 GiB, worker 0.5/1, 7 MCP ≈ 2.5 vCPU/5 GiB, all min 1 replica | $95–320 ¹ | $110–380 ¹ |
| Container Apps Jobs (news every 10 min + 4 daily) | ~$5 | ~$5 |
| PostgreSQL Flexible Server: B1ms (staging) / D2ds_v5 (prod), 32 GiB | ~$20 | ~$150 |
| Azure Managed Redis: Balanced B0 (staging) / B1 (prod) | ~$15–30 | ~$30–60 |
| Container Registry: Basic / Standard | $5 | $20 |
| Log Analytics + App Insights (staging capped at 1 GB/day) | $5–30 | $15–60 |
| Static Web Apps: Free / Standard | $0 | $9 |
| Private endpoint, private DNS, Key Vault, Azure Files | ~$10 | ~$10 |
| **Azure total** | **≈ $155–420** | **≈ $350–700** |
| OpenAI (pay per use) | ~$0.017 per full stock report (gpt-4o + gpt-4o-mini; measured in the evals) | same |

¹ Container Apps bill a replica at the cheaper *idle* rate only when it is not handling
requests. The MCP servers hold long-lived SSE connections, which may be billed as active. The
upper bound assumes everything is billed active all month.

How to cut staging costs:
- Set `mcp_min_replicas = 0` and `api_min_replicas = 0` in `staging.tfvars`. Apps scale to
  zero when idle, and the first request after idle takes about 10–20 s. The toolbox reconnects
  dropped MCP sessions.
- Stop the staging database when you aren't using it:
  `az postgres flexible-server stop -g dalal-staging-rg -n <server>`. A stopped server
  restarts automatically after 7 days.
- Or destroy staging between test cycles: `terraform destroy -var-file=environments/staging.tfvars`.

## 7. Known limits and caveats

- **Container Apps ingress closes HTTP requests after about 240 s.** This applies to long-lived
  MCP SSE streams; the toolbox reconnects once on a dead session. AI analysis SSE responses
  finish well within the limit (~16 s typical).
- **Managed Redis `EnterpriseCluster` policy:** RediSearch and RedisJSON together require it.
  Small SKUs are effectively single-shard; if you scale to a multi-shard SKU, check the
  checkpointer's multi-key operations first.
- **Postgres HA** (`postgres_high_availability = true`) needs a General Purpose SKU and roughly
  doubles the DB cost.
- **NSE / Yahoo** rate-limit cloud IP ranges more aggressively than home IPs. The jobs keep
  partial results and retry on the next schedule; the FII/DII CSV import path still works
  (`python -m app.scripts.ingest fii-dii --csv`).
- **Compliance:** every report still carries "For educational purposes only. Not investment
  advice." Production doesn't change the guardrail.
- **Reranker:** disabled by default on Azure (PyTorch needs about 1.5 GB). Without it, the RAG
  context-precision eval scored 0.64–0.77 against the 0.70 threshold.

## 8. File map

| Path | Purpose |
|---|---|
| `backend/Dockerfile` | Multi-stage, non-root (uid 10001) image; `EXTRAS` build arg |
| `frontend/Dockerfile` | `dev` target (compose) and `prod` target (non-root nginx on 8080) |
| `frontend/public/staticwebapp.config.json` | SPA fallback + cache headers on SWA |
| `infra/terraform/azure/*.tf` | All Azure resources |
| `infra/terraform/azure/environments/` | `staging` / `prod` tfvars + backend configs |
| `infra/scripts/bootstrap.sh` | State storage + OIDC app + role assignments |
| `infra/scripts/deploy_apps.sh` | Migrate, then roll apps and jobs to an image |
| `infra/scripts/smoke_test.sh` | Post-deploy checks |
| `.github/workflows/deploy.yml` | Build → staging → smoke → approval → prod |
| `.github/workflows/terraform.yml` | fmt/validate/plan on PRs, manual apply |
| `.github/actions/deploy-frontend` | Vite build + Static Web Apps upload |
