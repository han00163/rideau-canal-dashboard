# AI disclosure: drafted with help from Claude (Anthropic), adapted from my Assignment 2
# analytics_results.py; reviewed and tested by the student.
"""Read Stream Analytics summaries from Azure Cosmos DB for the dashboard.

Stream Analytics writes one document per location per 5-minute window into
RideauCanalDB / SensorAggregations (partition key /location), for example:

    {
      "id": "dows-lake-2026-12-11T02:15:00.0000000Z",
      "location": "dows-lake",
      "windowEnd": "2026-12-11T02:15:00.0000000Z",
      "avgIceThickness": 33.18, "minIceThickness": 32.3, "maxIceThickness": 34.1,
      "avgSurfaceTemperature": -5.98, "minSurfaceTemperature": -6.8, "maxSurfaceTemperature": -5.3,
      "maxSnowAccumulation": 5.7, "avgExternalTemperature": -8.94,
      "readingCount": 30, "safetyStatus": "Safe"
    }

The key stays on the server (app setting / .env) and is never sent to the browser.
Results are cached for a few seconds so dashboard polling does not query Cosmos
DB on every request.
"""

import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

# Location ids sent by the simulator, in display order, with friendly names.
LOCATIONS = {
    "dows-lake": "Dow's Lake",
    "fifth-avenue": "Fifth Avenue",
    "nac": "NAC",
}

# Fields copied from each Cosmos document into API responses (Cosmos system
# fields such as _rid, _etag and _ts are left out).
SUMMARY_FIELDS = (
    "location", "windowEnd", "avgIceThickness", "minIceThickness", "maxIceThickness",
    "avgSurfaceTemperature", "minSurfaceTemperature", "maxSurfaceTemperature",
    "maxSnowAccumulation", "avgExternalTemperature", "readingCount", "safetyStatus",
)

# Worst status wins when combining locations into one overall status.
STATUS_RANK = {"Safe": 0, "Caution": 1, "Unsafe": 2}

# A new summary is expected every 5 minutes; allow time for the window to close
# and be written before calling the data stale.
STALE_AFTER = timedelta(minutes=12)

_FRACTION = re.compile(r"\.(\d+)")


def parse_time(value):
    """Parse an ASA datetime such as 2026-12-11T02:15:00.0000000Z (7 fraction digits)."""
    if not isinstance(value, str):
        return None
    text = _FRACTION.sub(lambda m: "." + m.group(1)[:6], value.strip()).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def iso_z(moment):
    """2026-12-11T02:15:00Z: short UTC form for the browser."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def asa_format(moment):
    """Same string format Stream Analytics stores, so string comparison in
    Cosmos queries orders times correctly."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


def clean(document):
    """Keep only the summary fields, add the display name and a short timestamp."""
    row = {field: document.get(field) for field in SUMMARY_FIELDS}
    row["displayName"] = LOCATIONS.get(row["location"], row["location"])
    moment = parse_time(row["windowEnd"])
    row["windowEnd"] = iso_z(moment) if moment else row["windowEnd"]
    return row


def overall_status(latest, now):
    """Combine the newest summary of each location into one system status."""
    present = [row for row in latest if row]
    if not present:
        return {"safety": "No data", "pipeline": "No data",
                "message": "No summaries in Cosmos DB yet. Start the Stream Analytics job and the simulator."}

    newest = max(parse_time(row["windowEnd"]) for row in present)
    live = now - newest <= STALE_AFTER
    worst = max(present, key=lambda row: STATUS_RANK.get(row["safetyStatus"], 2))["safetyStatus"]
    counts = {status: sum(1 for row in present if row["safetyStatus"] == status)
              for status in ("Safe", "Caution", "Unsafe")}
    message = (f"{counts['Safe']} safe, {counts['Caution']} caution, {counts['Unsafe']} unsafe"
               f" across {len(present)} of {len(LOCATIONS)} locations.")
    if not live:
        message += " No new data for over 12 minutes: check the simulator and the Stream Analytics job."
    return {"safety": worst, "pipeline": "Live" if live else "Stale",
            "newestWindowEnd": iso_z(newest), "counts": counts, "message": message}


class CosmosSummaries:
    """Cached reader for the SensorAggregations container."""

    def __init__(self, container=None, cache_seconds=10, clock=None):
        self.container = container
        self.cache_seconds = cache_seconds
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._cache = {}  # key -> (time stored, result)

    @classmethod
    def from_environment(cls):
        endpoint = os.environ.get("COSMOS_ENDPOINT", "").strip()
        key = os.environ.get("COSMOS_KEY", "").strip()
        if not endpoint or not key:
            return cls()  # Not configured: endpoints explain what's missing.
        from azure.cosmos import CosmosClient  # Imported only when configured.
        client = CosmosClient(endpoint, credential=key)
        database = client.get_database_client(os.environ.get("COSMOS_DATABASE", "RideauCanalDB"))
        container = database.get_container_client(
            os.environ.get("COSMOS_CONTAINER", "SensorAggregations"))
        return cls(container)

    @property
    def configured(self):
        return self.container is not None

    def _cached(self, key, compute):
        with self._lock:
            stored = self._cache.get(key)
            if stored and time.monotonic() - stored[0] < self.cache_seconds:
                return stored[1]
        result = compute()
        with self._lock:
            self._cache[key] = (time.monotonic(), result)
        return result

    def latest(self):
        """Newest summary per location: one single-partition query each (cheap)."""
        def compute():
            rows = []
            for location in LOCATIONS:
                items = list(self.container.query_items(
                    query="SELECT TOP 1 * FROM c WHERE c.location = @loc ORDER BY c.windowEnd DESC",
                    parameters=[{"name": "@loc", "value": location}],
                    partition_key=location,
                ))
                rows.append(clean(items[0]) if items else None)
            return rows
        return self._cached("latest", compute)

    def history(self, minutes=60, location=None):
        """Summaries from the last `minutes`, oldest first, optionally for one location."""
        def compute():
            since = asa_format(self.clock() - timedelta(minutes=minutes))
            query = "SELECT * FROM c WHERE c.windowEnd >= @since"
            parameters = [{"name": "@since", "value": since}]
            options = {"enable_cross_partition_query": True}
            if location:
                query += " AND c.location = @loc"
                parameters.append({"name": "@loc", "value": location})
                options = {"partition_key": location}
            query += " ORDER BY c.windowEnd ASC"
            items = self.container.query_items(query=query, parameters=parameters, **options)
            return [clean(item) for item in items]
        return self._cached(("history", minutes, location), compute)

    def status(self):
        latest = self.latest()
        return overall_status(latest, self.clock())
