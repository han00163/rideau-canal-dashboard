# API Documentation – Rideau Canal Dashboard

All endpoints return JSON and are read-only (`GET`). Times are UTC in ISO 8601 (`2026-12-11T03:10:00Z`); the page converts them to local time. Data comes from Azure Cosmos DB (`RideauCanalDB` / `SensorAggregations`), where Azure Stream Analytics writes one summary per location every 5 minutes. Responses are cached on the server for 10 seconds to limit Cosmos DB requests.

| Endpoint | Purpose | Used by |
|---|---|---|
| `GET /api/latest` | Newest summary for each location + overall status | Location cards, status banner |
| `GET /api/history` | Summaries over a time range, grouped by location | Trend charts |
| `GET /api/status` | Overall system status only | Monitoring / quick checks |
| `GET /health` | Is the web app running and configured? | App Service health checks, troubleshooting |
| `GET /` | The dashboard page (`public/index.html`) | Browser |

Location ids: `dows-lake` (Dow's Lake), `fifth-avenue` (Fifth Avenue), `nac` (NAC).

---

## `GET /api/latest`

Returns the newest 5-minute summary for each of the three locations, in a fixed order, plus the overall status. Uses one single-partition Cosmos DB query per location (`SELECT TOP 1 … ORDER BY c.windowEnd DESC`).

**Example request:** `GET /api/latest`

**Example response (200)** – one location shown, the real response has three:
```json
{
  "configured": true,
  "locations": [
    {
      "location": "dows-lake",
      "displayName": "Dow's Lake",
      "windowEnd": "2026-12-11T03:10:00Z",
      "avgIceThickness": 33.0,
      "minIceThickness": 32.2,
      "maxIceThickness": 33.9,
      "avgSurfaceTemperature": -6.0,
      "minSurfaceTemperature": -6.7,
      "maxSurfaceTemperature": -5.4,
      "maxSnowAccumulation": 6.0,
      "avgExternalTemperature": -9.0,
      "readingCount": 30,
      "safetyStatus": "Safe"
    }
  ],
  "status": {
    "safety": "Unsafe",
    "pipeline": "Live",
    "newestWindowEnd": "2026-12-11T03:10:00Z",
    "counts": { "Safe": 1, "Caution": 1, "Unsafe": 1 },
    "message": "1 safe, 1 caution, 1 unsafe across 3 of 3 locations."
  },
  "readAt": "2026-12-11T03:13:04Z"
}
```
A location with no data yet appears as `{"location": "nac", "displayName": "NAC", "missing": true}`.

| Field | Unit | Meaning |
|---|---|---|
| `windowEnd` | UTC | End of the 5-minute tumbling window |
| `avgIceThickness`, `minIceThickness`, `maxIceThickness` | cm | Ice thickness over the window |
| `avgSurfaceTemperature`, `min…`, `max…` | °C | Ice surface temperature over the window |
| `maxSnowAccumulation` | cm | Highest snow reading in the window |
| `avgExternalTemperature` | °C | Average air temperature |
| `readingCount` | – | Readings in the window (30 when the sensor sent every 10 s) |
| `safetyStatus` | – | `Safe`, `Caution` or `Unsafe`, calculated by Stream Analytics |

---

## `GET /api/history`

Returns all summaries from the last *N* minutes, oldest first, grouped by location.

| Query parameter | Default | Allowed |
|---|---|---|
| `minutes` | `60` | 5 – 1440 |
| `location` | all | `dows-lake`, `fifth-avenue`, `nac` |

**Example request:** `GET /api/history?minutes=10&location=nac`

**Example response (200):**
```json
{
  "configured": true,
  "minutes": 10,
  "names": { "dows-lake": "Dow's Lake", "fifth-avenue": "Fifth Avenue", "nac": "NAC" },
  "series": {
    "nac": [
      {
        "location": "nac", "displayName": "NAC", "windowEnd": "2026-12-11T03:05:00Z",
        "avgIceThickness": 25.1, "minIceThickness": 24.3, "maxIceThickness": 26.0,
        "avgSurfaceTemperature": 0.1, "minSurfaceTemperature": -0.6, "maxSurfaceTemperature": 0.7,
        "maxSnowAccumulation": 6.0, "avgExternalTemperature": -2.9,
        "readingCount": 30, "safetyStatus": "Unsafe"
      },
      {
        "location": "nac", "displayName": "NAC", "windowEnd": "2026-12-11T03:10:00Z",
        "avgIceThickness": 25.1, "avgSurfaceTemperature": 0.3, "readingCount": 30,
        "safetyStatus": "Unsafe", "…": "same fields as above"
      }
    ]
  },
  "readAt": "2026-12-11T03:13:04Z"
}
```

**Error (400)** – unknown location:
```json
{ "error": true, "message": "Unknown location. Use one of: dows-lake, fifth-avenue, nac." }
```

---

## `GET /api/status`

Overall system status, derived from each location's newest summary.

- `safety`: the **worst** current status across the locations (`Unsafe` > `Caution` > `Safe`), or `No data`.
- `pipeline`: `Live` if the newest summary ended within the last 12 minutes, otherwise `Stale` (the simulator or the Stream Analytics job has probably stopped).

**Example response (200):**
```json
{
  "configured": true,
  "safety": "Unsafe",
  "pipeline": "Live",
  "newestWindowEnd": "2026-12-11T03:10:00Z",
  "counts": { "Safe": 1, "Caution": 1, "Unsafe": 1 },
  "message": "1 safe, 1 caution, 1 unsafe across 3 of 3 locations.",
  "readAt": "2026-12-11T03:13:04Z"
}
```

---

## `GET /health`

Does not query Cosmos DB; shows whether the app is running and has its settings.

```json
{ "status": "running", "cosmosConfigured": true, "time": "2026-12-11T03:13:04Z" }
```

---

## Errors common to the `/api/*` endpoints

| Status | When | Body |
|---|---|---|
| 503 | `COSMOS_ENDPOINT` or `COSMOS_KEY` not set | `{"configured": false, "message": "Set COSMOS_ENDPOINT and COSMOS_KEY to read data from Cosmos DB."}` |
| 503 | Cosmos DB could not be read (wrong key, network) | `{"configured": true, "error": true, "message": "Unable to read from Cosmos DB (CosmosHttpResponseError). Retrying automatically."}` |

The real error is written to the server log; keys and SDK details are never sent to the browser.
