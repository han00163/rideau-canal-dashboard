# AI disclosure: drafted with help from Claude (Anthropic); reviewed by the student.
"""Offline tests: run with  python -m unittest discover tests

They use a fake Cosmos container (no Azure needed) that answers the same two
queries the dashboard sends, filled with documents shaped like the ones
Stream Analytics writes.
"""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cosmos_reader  # noqa: E402
from cosmos_reader import CosmosSummaries, asa_format  # noqa: E402


def make_doc(location, window_end, ice, surface, status):
    stamp = asa_format(window_end)
    return {
        "id": f"{location}-{stamp}", "location": location, "windowEnd": stamp,
        "avgIceThickness": ice, "minIceThickness": ice - 0.8, "maxIceThickness": ice + 0.9,
        "avgSurfaceTemperature": surface, "minSurfaceTemperature": surface - 0.7,
        "maxSurfaceTemperature": surface + 0.6, "maxSnowAccumulation": 6.0,
        "avgExternalTemperature": surface - 3, "readingCount": 30, "safetyStatus": status,
        "_rid": "x", "_etag": "y", "_ts": 1,
    }


class FakeContainer:
    """Answers the dashboard's two query shapes from an in-memory list."""

    def __init__(self, docs):
        self.docs = docs
        self.calls = []

    def query_items(self, query, parameters, partition_key=None, enable_cross_partition_query=False):
        self.calls.append((query, partition_key, enable_cross_partition_query))
        values = {p["name"]: p["value"] for p in parameters}
        docs = self.docs
        if "@loc" in values:
            docs = [d for d in docs if d["location"] == values["@loc"]]
        if "@since" in values:
            docs = [d for d in docs if d["windowEnd"] >= values["@since"]]
        if "DESC" in query:
            docs = sorted(docs, key=lambda d: d["windowEnd"], reverse=True)
        else:
            docs = sorted(docs, key=lambda d: d["windowEnd"])
        if "TOP 1" in query:
            docs = docs[:1]
        return iter(docs)


def sample_docs(now, windows=14):
    """windows x 3 locations, newest window ending 2 minutes ago."""
    newest = now.replace(second=0, microsecond=0) - timedelta(minutes=2)
    docs = []
    for i in range(windows):
        end = newest - timedelta(minutes=5 * i)
        docs.append(make_doc("dows-lake", end, 33.0 + (i % 3) * 0.2, -6.0, "Safe"))
        docs.append(make_doc("fifth-avenue", end, 27.4 - (i % 2) * 0.3, -1.2, "Caution"))
        docs.append(make_doc("nac", end, 25.1, 0.3 - (i % 4) * 0.2, "Unsafe"))
    return docs


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 11, 2, 30, tzinfo=timezone.utc)
        self.fake = FakeContainer(sample_docs(self.now))
        self.reader = CosmosSummaries(self.fake, cache_seconds=0, clock=lambda: self.now)

    def test_latest_is_one_per_location_newest_first(self):
        rows = self.reader.latest()
        self.assertEqual([r["location"] for r in rows], list(cosmos_reader.LOCATIONS))
        self.assertEqual(rows[0]["windowEnd"], "2026-12-11T02:28:00Z")
        self.assertNotIn("_rid", rows[0])
        self.assertEqual(rows[0]["displayName"], "Dow's Lake")
        # Single-partition queries only (cheap in RU/s).
        self.assertTrue(all(call[1] for call in self.fake.calls))

    def test_history_last_hour(self):
        rows = self.reader.history(60)
        # Windows ending 01:33 .. 02:28 -> 12 windows x 3 locations.
        self.assertEqual(len(rows), 36)
        self.assertEqual(rows[0]["windowEnd"], "2026-12-11T01:33:00Z")
        self.assertEqual(rows, sorted(rows, key=lambda r: r["windowEnd"]))

    def test_history_one_location(self):
        rows = self.reader.history(60, "nac")
        self.assertEqual({r["location"] for r in rows}, {"nac"})

    def test_overall_status_is_worst_and_live(self):
        status = self.reader.status()
        self.assertEqual(status["safety"], "Unsafe")
        self.assertEqual(status["pipeline"], "Live")
        self.assertEqual(status["counts"], {"Safe": 1, "Caution": 1, "Unsafe": 1})

    def test_stale_when_no_new_data(self):
        later = self.now + timedelta(minutes=30)
        reader = CosmosSummaries(self.fake, cache_seconds=0, clock=lambda: later)
        self.assertEqual(reader.status()["pipeline"], "Stale")

    def test_no_data(self):
        reader = CosmosSummaries(FakeContainer([]), cache_seconds=0, clock=lambda: self.now)
        self.assertEqual(reader.status()["safety"], "No data")


class ApiTests(unittest.TestCase):
    def setUp(self):
        import app as dashboard
        self.dashboard = dashboard
        now = datetime.now(timezone.utc)
        self.original = dashboard.summaries
        dashboard.summaries = CosmosSummaries(FakeContainer(sample_docs(now)), cache_seconds=0)
        self.client = dashboard.app.test_client()

    def tearDown(self):
        self.dashboard.summaries = self.original

    def test_endpoints(self):
        latest = self.client.get("/api/latest").get_json()
        self.assertEqual(len(latest["locations"]), 3)
        history = self.client.get("/api/history?minutes=60").get_json()
        self.assertEqual(set(history["series"]), {"dows-lake", "fifth-avenue", "nac"})
        self.assertEqual(self.client.get("/api/status").get_json()["safety"], "Unsafe")
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_bad_location(self):
        self.assertEqual(self.client.get("/api/history?location=ottawa").status_code, 400)

    def test_not_configured(self):
        self.dashboard.summaries = CosmosSummaries()
        response = self.client.get("/api/latest")
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()["configured"])


if __name__ == "__main__":
    unittest.main()
