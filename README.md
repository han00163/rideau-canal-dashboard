# Rideau Canal Skateway – Web Dashboard

Part of the CST8916 final project: a real-time monitoring system for the Rideau Canal Skateway.
- Main documentation repository: [rideau-canal-monitoring](https://github.com/han00163/rideau-canal-monitoring)
- Sensor simulator: [rideau-canal-sensor-simulation](https://github.com/han00163/rideau-canal-sensor-simulation)
- **Live dashboard:** https://rideau-dashboard-han00163-ejemh6f2e0cyhnc6.mexicocentral-01.azurewebsites.net

## 1. Overview

### Dashboard features
- **Three location cards** (Dow's Lake, Fifth Avenue, NAC) showing the latest 5-minute average ice thickness with its min–max range, surface temperature, maximum snow, air temperature, number of readings and when the window ended
- **Safety status badges** (Safe / Caution / Unsafe), coloured green, amber and red
- **Overall system status** banner: the worst status across the three locations, plus a **Live / Data delayed** indicator that warns when no new summary has arrived for 12 minutes
- **Trend charts for the last hour**: average ice thickness and average surface temperature per location, with dashed lines at the safety thresholds (30 cm / 25 cm and −2 °C / 0 °C)
- **Auto-refresh every 30 seconds**, with a countdown; if a refresh fails, the last data stays on screen with a message
- Works on desktop and mobile screens

### Technologies used
- **Backend:** Python 3.12, Flask, Azure Cosmos DB SDK for Python (`azure-cosmos`), Gunicorn (on Azure)
- **Frontend:** HTML, CSS and JavaScript, with [Chart.js](https://www.chartjs.org/) 4.4 for the charts
- **Hosting:** Azure App Service (Linux, Python 3.12)

The brief suggests Node.js/Express; Flask was chosen instead (any framework is allowed) to keep the whole project in Python and reuse patterns from Assignment 2. The repository layout mirrors the suggested one: `app.py` instead of `server.js`, `requirements.txt` instead of `package.json`.

### How it works
```
Browser (public/app.js) --every 30 s--> Flask API (app.py) --> cosmos_reader.py --> Cosmos DB
                                                                                   ^
                                       Stream Analytics writes a summary per location every 5 min
```
The Cosmos DB key stays on the server; the browser only calls the dashboard's own `/api/*` endpoints.

## 2. Prerequisites
- Python 3.10+ (3.12 recommended)
- The Cosmos DB account `RideauCanalDB` / `SensorAggregations` filled by the Stream Analytics job
- The Cosmos DB **URI** and **PRIMARY KEY** (Cosmos DB account → Settings → Keys)

## 3. Installation

Windows PowerShell:
```powershell
git clone https://github.com/han00163/rideau-canal-dashboard.git
cd rideau-canal-dashboard
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
macOS / Linux: use `python3 -m venv .venv` and `source .venv/bin/activate`.

## 4. Configuration

Copy `.env.example` to `.env` and fill in:

| Variable | Value |
|---|---|
| `COSMOS_ENDPOINT` | Cosmos DB URI, e.g. `https://<account>.documents.azure.com:443/` |
| `COSMOS_KEY` | Cosmos DB primary key |
| `COSMOS_DATABASE` | `RideauCanalDB` |
| `COSMOS_CONTAINER` | `SensorAggregations` |

`.env` is in `.gitignore` and must never be committed. In Azure, the same names are set as App Service app settings.

Run locally:
```bash
python app.py
```
Open http://localhost:8000. Check the backend directly at http://localhost:8000/api/latest.

Run the offline tests (no Azure needed):
```bash
python -m unittest discover tests
```

## 5. API Endpoints

| Endpoint | Description |
|---|---|
| `GET /api/latest` | Newest 5-minute summary for each location + overall status |
| `GET /api/history?minutes=60&location=nac` | Summaries for the charts (default last 60 minutes, all locations) |
| `GET /api/status` | Overall safety status and whether data is still arriving |
| `GET /health` | App running / Cosmos DB configured |

Full descriptions with example requests and responses: [docs/api-documentation.md](docs/api-documentation.md).

## 6. Deployment to Azure App Service

1. **Create the web app:** Azure portal → App Services → **+ Create → Web App**
   - Resource group: `cst8916-final-rg`
   - Name: e.g. `rideau-dashboard-han00163` 
   - Publish: **Code** · Runtime stack: **Python 3.12** · Operating system: **Linux**
   - Region: same as Cosmos DB (Mexico Central)
   - Pricing plan: **Free F1**
2. **Add app settings:** web app → Settings → **Environment variables** → App settings → add
   `COSMOS_ENDPOINT`, `COSMOS_KEY`, `COSMOS_DATABASE`, `COSMOS_CONTAINER` and
   `SCM_DO_BUILD_DURING_DEPLOYMENT = true`, then **Apply**.
3. **Connect GitHub:** Deployment → **Deployment Center** → Source: **GitHub** → this repository, branch `main`. Authentication type: **User-assigned identity** with a new identity (Azure creates a managed identity and federates it with GitHub through OIDC, so no Azure password is stored in GitHub) → **Save**. Azure commits a workflow file to `.github/workflows/`; run `git pull` locally afterwards. Every push to `main` now redeploys.
   - If the first run fails at **Login to Azure** with *"No subscriptions found"*, the identity's role assignment has not spread yet: wait a few minutes and use **Re-run failed jobs**. (This happened in this project; the re-run succeeded.) If it keeps failing, check web app → **Access control (IAM)** for the identity with the **Website Contributor** role.
4. **Startup:** App Service detects `app.py` and runs it with Gunicorn (`app:app`) automatically. If it doesn't, set Settings → Configuration → Startup Command to
   `gunicorn --bind=0.0.0.0 --timeout 600 app:app`.
5. **Verify:** open `https://<app-name>.azurewebsites.net/health` (expect `"cosmosConfigured": true`), then `/api/latest`, then the page itself.

Note: on the Free F1 plan the app sleeps when idle, so the first request after a pause can take 20–30 seconds.

## 7. Dashboard Features (details)

Screenshots: [running locally](https://github.com/han00163/rideau-canal-monitoring/blob/main/screenshots/07-dashboard-local.png) · [deployed on Azure](https://github.com/han00163/rideau-canal-monitoring/blob/main/screenshots/08-dashboard-azure.png)


| Feature | Where | Notes |
|---|---|---|
| Real-time updates | `public/app.js` → `refresh()` | Calls `/api/latest` and `/api/history` together every 30 s; countdown in the header |
| Location cards | `renderCards()` | Built from an HTML `<template>`; values inserted with `textContent` |
| Safety indicators | badges + coloured card tops | Green/amber/red used only for safety status; chart lines use other colours for locations |
| Overall status | `renderOverall()` | Worst status across locations; "Data delayed" after 12 minutes without new data |
| Charts | `renderCharts()` | Chart.js line charts, one line per location, dashed threshold lines; charts are updated in place rather than redrawn |

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| Page says "Set COSMOS_ENDPOINT and COSMOS_KEY…" | `.env` missing locally, or app settings missing in App Service. After adding app settings click **Apply** (the app restarts) |
| "Unable to read from Cosmos DB (CosmosHttpResponseError)" | Wrong key or endpoint, or database/container name misspelled (names are case-sensitive) |
| Status shows **Data delayed**, charts empty | No summaries in the last 12 min / hour: start the Stream Analytics job and the simulator, then wait for a 5-minute window to close |
| Cards show data but charts don't appear | Chart.js loads from cdn.jsdelivr.net; check the browser console and network access |
| Azure shows "Application Error" | Web app → Monitoring → **Log stream**; usually a missing package (check `requirements.txt`) or a startup command problem |
| GitHub Actions: *"No subscriptions found"* at Login to Azure | The new managed identity's permission hasn't spread yet. Wait a few minutes, then **Re-run failed jobs** |
| Deployment succeeded but old version shows | Hard-refresh the browser (Ctrl+F5); check the GitHub Actions run finished |

## AI Tools Disclosure
- **Tool:** Claude (Anthropic)
- **Purpose:** Drafting the backend, frontend, tests and documentation
- **Extent:** the code, tests and documentation were drafted with AI assistance, then reviewed, run and tested by me: offline tests, local runs against my Cosmos DB, and the Azure deployment. 
