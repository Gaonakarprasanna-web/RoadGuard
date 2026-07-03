import { API_BASE_URL } from "../config";

async function sendJson(url, options = {}) {
  const response = await fetch(`${API_BASE_URL}${url}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {})
    },
    ...options
  });

  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : { error: await response.text() };

  if (!response.ok) {
    throw new Error(data.error || `RoadGuard API request failed with status ${response.status}.`);
  }
  return data;
}

export async function fetchAnomalies() {
  return sendJson("/api/anomalies/", { method: "GET" });
}

export async function processFrame(frame) {
  return sendJson("/api/detection/process-frame/", {
    method: "POST",
    body: JSON.stringify({ frame })
  });
}

export async function saveAnomaly(payload) {
  return sendJson("/api/anomaly/save/", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}
