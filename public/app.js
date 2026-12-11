// AI disclosure: drafted with help from Claude (Anthropic), using the polling pattern
// from my Assignment 2 dashboard.js; reviewed and tested by the student.
(() => {
  "use strict";

  const REFRESH_MS = 30000;       // Brief: auto-refresh every 30 seconds.
  const HISTORY_MINUTES = 60;     // Brief: historical trend charts for the last hour.
  // Line colours identify LOCATIONS; green/amber/red are kept for safety status only.
  const LINE_COLOURS = { "dows-lake": "#0b5cad", "fifth-avenue": "#7b3fbf", nac: "#0f8a8a" };
  const STATUS_CLASS = { Safe: "safe", Caution: "caution", Unsafe: "unsafe" };

  const $ = (id) => document.getElementById(id);
  let timer, countdown, nextRefreshAt = 0, iceChart, tempChart;

  // ---------- formatting ----------
  const num = (value, digits = 1) =>
    value === null || value === undefined ? "—" : Number(value).toFixed(digits);
  const localTime = (iso) =>
    new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const minutesAgo = (iso) => Math.round((Date.now() - new Date(iso).getTime()) / 60000);

  // ---------- location cards ----------
  function renderCards(locations) {
    const container = $("cards");
    const template = $("card-template");
    container.replaceChildren();
    for (const loc of locations) {
      const card = template.content.firstElementChild.cloneNode(true);
      card.querySelector(".name").textContent = loc.displayName;
      const badge = card.querySelector(".badge");
      if (loc.missing) {
        card.classList.add("missing");
        badge.textContent = "No data";
        badge.classList.add("neutral");
        card.querySelector(".value").textContent = "—";
        card.querySelector(".range").textContent = "No summaries from this location yet.";
        for (const cls of ["surface", "snow", "air", "count"]) card.querySelector(`.${cls}`).textContent = "—";
        card.querySelector(".window").textContent = "Waiting for the first 5-minute window.";
      } else {
        const cls = STATUS_CLASS[loc.safetyStatus] || "neutral";
        card.classList.add(cls);
        badge.textContent = loc.safetyStatus;
        badge.classList.add(cls);
        card.querySelector(".value").textContent = num(loc.avgIceThickness);
        card.querySelector(".range").textContent =
          `5-min average · range ${num(loc.minIceThickness)}–${num(loc.maxIceThickness)} cm`;
        card.querySelector(".surface").textContent = `${num(loc.avgSurfaceTemperature)} °C`;
        card.querySelector(".snow").textContent = `${num(loc.maxSnowAccumulation)} cm`;
        card.querySelector(".air").textContent = `${num(loc.avgExternalTemperature)} °C`;
        card.querySelector(".count").textContent = loc.readingCount ?? "—";
        card.querySelector(".window").textContent =
          `Window ending ${localTime(loc.windowEnd)} (${minutesAgo(loc.windowEnd)} min ago)`;
      }
      container.append(card);
    }
  }

  // ---------- overall status ----------
  function renderOverall(status) {
    const box = $("overall");
    const cls = STATUS_CLASS[status.safety] || "neutral";
    box.className = `overall ${cls}`;
    $("overall-status").textContent = status.safety;
    $("overall-message").textContent = status.message;
    const pipeline = $("pipeline");
    pipeline.textContent = status.pipeline === "Live" ? "● Live data" :
      status.pipeline === "Stale" ? "● Data delayed" : "No data";
    pipeline.className = `pill ${status.pipeline === "Live" ? "live" : status.pipeline === "Stale" ? "stale" : "neutral"}`;
  }

  // ---------- charts ----------
  function seriesData(history, field, labels) {
    // Align each location's values to the shared time labels (null where missing).
    return Object.entries(history.series).map(([loc, rows]) => {
      const byTime = new Map(rows.map((row) => [row.windowEnd, row[field]]));
      return {
        label: history.names[loc] || loc,
        data: labels.map((t) => byTime.get(t) ?? null),
        borderColor: LINE_COLOURS[loc] || "#555",
        backgroundColor: LINE_COLOURS[loc] || "#555",
        borderWidth: 2.5,
        pointRadius: 3,
        tension: 0.25,
        spanGaps: true,
      };
    });
  }

  function threshold(label, value, length, colour) {
    return {
      label, data: Array(length).fill(value), borderColor: colour, borderDash: [6, 5],
      borderWidth: 1.5, pointRadius: 0, fill: false, isThreshold: true,
    };
  }

  function drawChart(existing, canvasId, datasets, labels, unit, range) {
    const config = {
      type: "line",
      data: { labels: labels.map(localTime), datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { usePointStyle: true,
            filter: (item, data) => !data.datasets[item.datasetIndex].isThreshold } },
          tooltip: { filter: (item) => !item.dataset.isThreshold,
            callbacks: { label: (c) => `${c.dataset.label}: ${num(c.parsed.y, 2)} ${unit}` } },
        },
        scales: {
          x: { title: { display: true, text: "Window end (local time)" }, grid: { display: false } },
          y: { title: { display: true, text: unit }, suggestedMin: range[0], suggestedMax: range[1] },
        },
      },
    };
    if (existing) {
      existing.data = config.data;
      existing.update();
      return existing;
    }
    return new Chart($(canvasId), config);
  }

  function renderCharts(history) {
    const times = new Set();
    for (const rows of Object.values(history.series)) rows.forEach((r) => times.add(r.windowEnd));
    const labels = [...times].sort();
    if (!labels.length) {
      $("problem").hidden = false;
      $("problem").textContent =
        "No summaries in the last hour, so the charts are empty. Start the Stream Analytics job and the simulator to see new data.";
    }
    const n = labels.length;
    iceChart = drawChart(iceChart, "ice-chart", [
      ...seriesData(history, "avgIceThickness", labels),
      threshold("Safe (30 cm)", 30, n, "#17703a"),
      threshold("Caution (25 cm)", 25, n, "#b7791f"),
    ], labels, "cm", [20, 36]);
    tempChart = drawChart(tempChart, "temp-chart", [
      ...seriesData(history, "avgSurfaceTemperature", labels),
      threshold("Safe (−2 °C)", -2, n, "#17703a"),
      threshold("Caution (0 °C)", 0, n, "#b7791f"),
    ], labels, "°C", [-8, 3]);
  }

  // ---------- refresh loop ----------
  async function getJson(url) {
    const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(15000) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.message || `Request failed (${response.status})`);
    return data;
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const [latest, history] = await Promise.all([
        getJson("/api/latest"),
        getJson(`/api/history?minutes=${HISTORY_MINUTES}`),
      ]);
      $("problem").hidden = true;
      renderOverall(latest.status);
      renderCards(latest.locations);
      if (typeof Chart !== "undefined") renderCharts(history);
      $("updated").dataset.time = new Date().toLocaleTimeString();
    } catch (error) {
      // Keep the last good data on screen and say what went wrong.
      $("problem").hidden = false;
      $("problem").textContent = `${error.message} Showing the last data received.`;
    } finally {
      nextRefreshAt = Date.now() + REFRESH_MS;
      timer = setTimeout(refresh, REFRESH_MS);
    }
  }

  function tick() {
    const seconds = Math.max(0, Math.round((nextRefreshAt - Date.now()) / 1000));
    const at = $("updated").dataset.time;
    $("updated").textContent = at ? `Updated ${at} · next refresh in ${seconds} s` : "Loading data…";
  }

  refresh();
  countdown = setInterval(tick, 1000);
})();
