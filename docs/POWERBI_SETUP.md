# Power BI Setup — Connection Methods, Permissions, Limitations

## 1. Local test mode (default) — no credentials

```bash
PBI_MODE=local
```

Loads `data/sample/*.csv` into DuckDB. Use it to develop, demo and test
the agent with zero Power BI access.

## 2. Power BI REST API — `executeQueries`

```bash
PBI_MODE=rest
PBI_DATASET_ID=<dataset-guid>
PBI_WORKSPACE_ID=<workspace-guid, optional — omit for "My workspace">
PBI_ACCESS_TOKEN=<Azure AD bearer token>
```

Get a token (no token is ever stored in the repo):

```bash
# interactive (device code) — see connectors/rest_api.py:get_token_device_code
# or service principal:
#   PBI_TENANT_ID, PBI_CLIENT_ID, PBI_CLIENT_SECRET  (client-credentials flow)
```

| Requirement | Detail |
|---|---|
| Licence | Any Power BI licence that can host the dataset (Pro/PPU/Premium/Fabric). `executeQueries` works on Pro datasets too. |
| Permissions (delegated) | `Dataset.Read.All` (Azure AD app) + workspace access (Viewer+). |
| Permissions (service principal) | `Dataset.Read.All` application permission + workspace access; tenant setting "Allow service principals to use Power BI APIs" must be on. |
| RLS | Respected — queries run as the caller / effective identity. The agent cannot bypass it. |
| Limitations | No full schema via REST — metadata is read with DMV queries over `executeQueries` (`$SYSTEM.TMSCHEMA_*`); very large results are capped (`DAX_MAX_ROWS`). |

## 3. XMLA endpoint — Premium / Fabric capacities only

```bash
PBI_MODE=xmla
PBI_XMLA_ENDPOINT=powerbi://api.powerbi.com/v1.0/myorg/<workspace-name>
PBI_DATASET_ID=<dataset name>
PBI_ACCESS_TOKEN=<token>
```

| Requirement | Detail |
|---|---|
| Licence | Premium capacity, Premium Per User, or Fabric capacity. **Not available on Pro-only workspaces.** |
| Tenant setting | "XMLA endpoint" read (or read/write) must be enabled by a tenant admin. |
| Driver | `pip install pyadomd` + Microsoft ADOMD.NET / MSOLAP OLE DB provider (Windows). Without it the connector raises a clear `NotSupportedError`. |
| RLS | Respected by Analysis Services. |

## 4. Power BI Desktop local model (Windows only)

```bash
PBI_MODE=desktop
PBI_DATASET_ID=<pbix file name, e.g. MyModel>
```

Desktop must be running with the model open; it exposes a local
Analysis Services instance on a dynamic localhost port (the connector
scans 50000–60000). Same driver requirements as XMLA.

## Live-verification status

- **REST**: implemented + mocked-HTTP unit tests. Live execution **pending
  credentials** (no dataset/token was available in the build environment).
- **XMLA / Desktop**: implemented; live verification **pending** a
  Premium/Fabric capacity (XMLA) or a Windows machine with Desktop
  running.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| 401 from REST | Expired token / missing `Dataset.Read.All` |
| 403 from REST | No workspace access for the caller / service principal |
| 404 from REST | Wrong dataset or workspace ID |
| XMLA `NotSupportedError` | `pyadomd` / MSOLAP provider not installed |
| Desktop "no instance found" | Desktop not running, or model not open |
| Empty result, no error | The filters match no rows (e.g. a year with no data) — the agent says so explicitly |
