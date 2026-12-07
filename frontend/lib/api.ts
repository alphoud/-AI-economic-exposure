import type {
  EnrichedOfferDetail,
  LaborExposureAnalytics,
  OversightAnalytics,
  SnapshotPayload,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

export interface DashboardBundle {
  mode: "LIVE" | "SNAPSHOT";
  generatedAt?: string;
  exposure: LaborExposureAnalytics;
  oversight: OversightAnalytics;
  snapshotDetails?: Record<string, EnrichedOfferDetail>;
}

async function fetchJsonWithTimeout<T>(url: string, timeoutMs = 4000): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { signal: controller.signal, cache: "no-store" });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} on ${url}`);
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export async function loadDashboardBundle(): Promise<DashboardBundle> {
  try {
    const [exposure, oversight] = await Promise.all([
      fetchJsonWithTimeout<LaborExposureAnalytics>(`${API_BASE}/analytics/exposure`, 3500),
      fetchJsonWithTimeout<OversightAnalytics>(`${API_BASE}/analytics/oversight`, 3500),
    ]);
    if (exposure.enriched_offers_count > 0) {
      return { mode: "LIVE", exposure, oversight };
    }
  } catch {
    // Fallback transparent vers le snapshot empirique statique si FastAPI n'est pas lancé
  }

  const snapshot = await fetchJsonWithTimeout<SnapshotPayload>("/data/snapshot.json", 5000);
  return {
    mode: "SNAPSHOT",
    generatedAt: snapshot.generated_at,
    exposure: snapshot.exposure,
    oversight: snapshot.oversight,
    snapshotDetails: snapshot.offer_details,
  };
}

export async function loadOfferDetail(
  jobId: number,
  mode: "LIVE" | "SNAPSHOT",
  snapshotDetails?: Record<string, EnrichedOfferDetail>
): Promise<EnrichedOfferDetail> {
  if (mode === "LIVE") {
    try {
      return await fetchJsonWithTimeout<EnrichedOfferDetail>(
        `${API_BASE}/analytics/offers/${jobId}`,
        3500
      );
    } catch {
      if (snapshotDetails && snapshotDetails[String(jobId)]) {
        return snapshotDetails[String(jobId)];
      }
      throw new Error(`Impossible de charger le détail de l'offre #${jobId}`);
    }
  }
  const detail = snapshotDetails?.[String(jobId)];
  if (!detail) {
    throw new Error(`Offre #${jobId} introuvable dans le snapshot.`);
  }
  return detail;
}
