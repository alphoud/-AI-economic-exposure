"use client";

import React, { useEffect, useMemo, useState } from "react";
import { loadDashboardBundle, loadOfferDetail, type DashboardBundle } from "@/lib/api";
import type { EnrichedOfferDetail, OfferPreviewStat } from "@/lib/types";

const COMPANY_COLORS: Record<string, string> = {
  Cloudflare: "#F97316",
  Stripe: "#818CF8",
  Airbnb: "#FB7185",
  Anthropic: "#34D399",
};

const BOTTLENECK_LABELS: Record<string, string> = {
  ACCOUNTABILITY_COMPLIANCE: "Accountability & Compliance",
  STAKEHOLDER_NEGOTIATION: "Stakeholder Negotiation",
  AMBIGUOUS_JUDGMENT: "Ambiguous Judgment & R&D",
  PHYSICAL_OR_CLASSIFIED: "Physical / Classified Ops",
  NONE: "None (Automatable)",
};

function pct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${Math.round(value * 100)}%`;
}

function verdictStyle(verdict: string): string {
  switch (verdict) {
    case "PASS":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    case "REVISED":
      return "bg-amber-500/15 text-amber-300 border-amber-500/30";
    case "FLAGGED":
      return "bg-rose-500/15 text-rose-300 border-rose-500/30";
    case "REJECTED":
      return "bg-red-500/20 text-red-300 border-red-500/40";
    default:
      return "bg-slate-700/40 text-slate-300 border-slate-600/40";
  }
}

function modeStyle(mode: string): string {
  switch (mode) {
    case "AUTOMATION":
      return "bg-orange-500/15 text-orange-300 border-orange-500/30";
    case "AUGMENTATION":
      return "bg-sky-500/15 text-sky-300 border-sky-500/30";
    case "HUMAN_BOTTLENECK":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    default:
      return "bg-slate-700/40 text-slate-300 border-slate-600/40";
  }
}

export default function DashboardClient() {
  const [bundle, setBundle] = useState<DashboardBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [selectedCompany, setSelectedCompany] = useState<string>("ALL");
  const [selectedVerdict, setSelectedVerdict] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [hoveredOffer, setHoveredOffer] = useState<OfferPreviewStat | null>(null);

  const [selectedOfferId, setSelectedOfferId] = useState<number | null>(null);
  const [offerDetail, setOfferDetail] = useState<EnrichedOfferDetail | null>(null);
  const [detailErrorId, setDetailErrorId] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    loadDashboardBundle()
      .then((data) => {
        if (!active) return;
        setBundle(data);
        if (data.exposure.offers.length > 0) {
          const revisedFirst = data.exposure.offers.find((o) => o.was_revised) ?? data.exposure.offers[0];
          setSelectedOfferId(revisedFirst.id);
        }
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load analytics data");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!bundle || selectedOfferId === null) return;
    let active = true;
    loadOfferDetail(selectedOfferId, bundle.mode, bundle.snapshotDetails)
      .then((detail) => {
        if (active) {
          setOfferDetail(detail);
          setDetailErrorId(null);
        }
      })
      .catch(() => {
        if (active) {
          setOfferDetail(null);
          setDetailErrorId(selectedOfferId);
        }
      });
    return () => {
      active = false;
    };
  }, [bundle, selectedOfferId]);

  const detailLoading =
    selectedOfferId !== null &&
    detailErrorId !== selectedOfferId &&
    offerDetail?.id !== selectedOfferId;

  const companies = useMemo(() => {
    if (!bundle) return [];
    return Array.from(new Set(bundle.exposure.offers.map((o) => o.company_name))).sort();
  }, [bundle]);

  const filteredOffers = useMemo(() => {
    if (!bundle) return [];
    const q = searchQuery.trim().toLowerCase();
    return bundle.exposure.offers.filter((o) => {
      if (selectedCompany !== "ALL" && o.company_name !== selectedCompany) return false;
      if (selectedVerdict !== "ALL" && o.oversight_verdict !== selectedVerdict) return false;
      if (q) {
        const hay = `${o.title} ${o.normalized_role ?? ""} ${o.company_name} ${o.job_category ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [bundle, selectedCompany, selectedVerdict, searchQuery]);

  if (loading) {
    return (
      <div className="min-h-screen bg-[#0B0F17] text-slate-200 flex items-center justify-center">
        <div className="text-center space-y-3">
          <div className="h-8 w-8 mx-auto rounded-full border-2 border-orange-500 border-t-transparent animate-spin" />
          <p className="text-sm font-mono text-slate-400">
            Loading Labor Exposure &amp; Layered Oversight telemetry...
          </p>
        </div>
      </div>
    );
  }

  if (error || !bundle) {
    return (
      <div className="min-h-screen bg-[#0B0F17] text-slate-200 flex items-center justify-center p-6">
        <div className="max-w-lg rounded-xl border border-rose-500/30 bg-rose-950/20 p-6 space-y-2">
          <h1 className="text-lg font-semibold text-rose-300">Unable to load analytics</h1>
          <p className="text-sm text-slate-300">{error ?? "No data available."}</p>
          <p className="text-xs font-mono text-slate-400">
            Start FastAPI (`uvicorn app.api.main:app --reload`) or run `python -m scripts.export_snapshot`.
          </p>
        </div>
      </div>
    );
  }

  const { exposure, oversight } = bundle;
  const groundingLiftPts = Math.round(
    (oversight.avg_final_skill_grounding - oversight.avg_initial_skill_grounding) * 100
  );

  return (
    <div className="min-h-screen bg-[#0B0F17] text-slate-100 selection:bg-orange-500/30">
      {/* Top Bar */}
      <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-[#0B0F17]/90 backdrop-blur-md">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 py-4 flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="inline-flex h-2.5 w-2.5 rounded-full bg-orange-500 shadow-[0_0_12px_#F97316]" />
              <h1 className="text-lg sm:text-xl font-semibold tracking-tight text-white">
                Labor Exposure &amp; Layered Oversight Intelligence
              </h1>
            </div>
            <p className="text-xs sm:text-sm text-slate-400 mt-0.5">
              Task-level AI economic exposure &amp; human bottlenecks (Anthropic 2026) audited by a 2-layer independent monitor (OpenAI / DeepMind 2026)
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
            <span
              className={`px-2.5 py-1 rounded-full border ${
                bundle.mode === "LIVE"
                  ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                  : "bg-sky-500/15 text-sky-300 border-sky-500/30"
              }`}
            >
              {bundle.mode === "LIVE" ? "● LIVE FASTAPI + PG16" : "● EMPIRICAL SNAPSHOT"}
            </span>
            <span className="px-2.5 py-1 rounded-full border border-slate-700 bg-slate-900 text-slate-300">
              3NF · Zero Raw-Text Storage
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 sm:px-6 py-6 space-y-6">
        {/* KPI Strip */}
        <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs font-mono uppercase tracking-wider text-slate-400">
              ATS Corpus &amp; Sample
            </p>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-2xl font-semibold text-white">
                {exposure.enriched_offers_count}
              </span>
              <span className="text-xs text-slate-400">
                / {exposure.total_active_offers.toLocaleString()} active offers
              </span>
            </div>
            <p className="mt-2 text-xs text-slate-400">
              {exposure.total_tasks_analyzed} atomic tasks decomposed across {exposure.by_company.length} companies
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs font-mono uppercase tracking-wider text-slate-400">
              Mean AI Exposure Index
            </p>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-2xl font-semibold text-orange-400">
                {pct(exposure.avg_ai_exposure)}
              </span>
              <span className="text-xs font-mono text-slate-400">
                ({exposure.avg_ai_exposure.toFixed(3)})
              </span>
            </div>
            <div className="mt-2.5 h-2 w-full rounded-full overflow-hidden flex bg-slate-800">
              <div
                style={{ width: `${exposure.avg_automation_ratio * 100}%` }}
                className="bg-orange-500"
                title={`Automation: ${pct(exposure.avg_automation_ratio)}`}
              />
              <div
                style={{ width: `${exposure.avg_augmentation_ratio * 100}%` }}
                className="bg-sky-500"
                title={`Augmentation: ${pct(exposure.avg_augmentation_ratio)}`}
              />
              <div
                style={{ width: `${exposure.avg_bottleneck_ratio * 100}%` }}
                className="bg-emerald-500"
                title={`Human Bottleneck: ${pct(exposure.avg_bottleneck_ratio)}`}
              />
            </div>
            <div className="mt-1.5 flex justify-between text-[11px] font-mono text-slate-400">
              <span className="text-orange-300">Auto {pct(exposure.avg_automation_ratio)}</span>
              <span className="text-sky-300">Aug {pct(exposure.avg_augmentation_ratio)}</span>
              <span className="text-emerald-300">Bot {pct(exposure.avg_bottleneck_ratio)}</span>
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs font-mono uppercase tracking-wider text-slate-400">
              Human Bottleneck Share
            </p>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-2xl font-semibold text-emerald-400">
                {pct(exposure.avg_bottleneck_ratio)}
              </span>
              <span className="text-xs text-slate-400">irreducible tasks</span>
            </div>
            <p className="mt-2 text-xs text-slate-400 truncate">
              Top constraint:{" "}
              <span className="text-slate-200">
                {exposure.bottleneck_categories[0]
                  ? BOTTLENECK_LABELS[exposure.bottleneck_categories[0].category] ??
                    exposure.bottleneck_categories[0].category
                  : "—"}
              </span>
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs font-mono uppercase tracking-wider text-slate-400">
              Layered Oversight Integrity
            </p>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-2xl font-semibold text-sky-400">
                {pct(oversight.avg_final_skill_grounding)}
              </span>
              <span className="text-xs font-mono text-emerald-400">
                {groundingLiftPts >= 0 ? `+${groundingLiftPts}pp` : `${groundingLiftPts}pp`} grounding
              </span>
            </div>
            <p className="mt-2 text-xs text-slate-400">
              {oversight.total_hallucinated_skills_dropped} ungrounded skills purged ·{" "}
              {pct(oversight.revision_rate)} revised
            </p>
          </div>
        </section>

        {/* Track 1: Scatter Matrix + Company/Bottleneck Breakdown */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Interactive Scatter Matrix */}
          <div className="lg:col-span-7 rounded-xl border border-slate-800 bg-slate-900/60 p-5 flex flex-col">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
              <div>
                <h2 className="text-sm font-semibold text-white">
                  Exposure vs. Human Bottleneck Matrix
                </h2>
                <p className="text-xs text-slate-400">
                  Each point is a real ATS job posting. Click a dot to inspect atomic tasks &amp; audit trace.
                </p>
              </div>
              <div className="flex flex-wrap gap-2 text-[11px] font-mono">
                {companies.map((c) => (
                  <button
                    key={c}
                    onClick={() => setSelectedCompany(selectedCompany === c ? "ALL" : c)}
                    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border transition ${
                      selectedCompany === c
                        ? "border-white/50 bg-slate-800 text-white"
                        : "border-slate-700/80 bg-slate-900 text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: COMPANY_COLORS[c] ?? "#94A3B8" }}
                    />
                    {c}
                  </button>
                ))}
              </div>
            </div>

            <div className="relative w-full overflow-x-auto">
              <svg viewBox="0 0 560 300" className="w-full h-auto select-none">
                {/* Quadrant background hints */}
                <rect x="60" y="20" width="235" height="115" fill="#10B981" fillOpacity="0.04" />
                <rect x="295" y="135" width="235" height="115" fill="#F97316" fillOpacity="0.05" />

                {/* Grid lines */}
                {[0, 0.25, 0.5, 0.75, 1].map((tick) => {
                  const x = 60 + tick * 470;
                  const y = 250 - tick * 230;
                  return (
                    <g key={tick}>
                      <line x1={x} y1={20} x2={x} y2={250} stroke="#1E293B" strokeDasharray="3 3" />
                      <line x1={60} y1={y} x2={530} y2={y} stroke="#1E293B" strokeDasharray="3 3" />
                      <text x={x} y={268} textAnchor="middle" fill="#64748B" fontSize="10" fontFamily="monospace">
                        {Math.round(tick * 100)}%
                      </text>
                      <text x={50} y={y + 3} textAnchor="end" fill="#64748B" fontSize="10" fontFamily="monospace">
                        {Math.round(tick * 100)}%
                      </text>
                    </g>
                  );
                })}

                {/* Quadrant labels */}
                <text x="70" y="36" fill="#34D399" fontSize="10" fontFamily="monospace" opacity="0.8">
                  HUMAN MOAT (Low Exposure · High Bottleneck)
                </text>
                <text x="522" y="242" textAnchor="end" fill="#FB923C" fontSize="10" fontFamily="monospace" opacity="0.85">
                  AGENTIC FRONTIER (High Exposure · Low Bottleneck)
                </text>

                {/* Axis labels */}
                <text x="295" y="290" textAnchor="middle" fill="#94A3B8" fontSize="11" fontFamily="monospace">
                  Deterministic AI Exposure Index →
                </text>
                <text
                  x="16"
                  y="135"
                  textAnchor="middle"
                  fill="#94A3B8"
                  fontSize="11"
                  fontFamily="monospace"
                  transform="rotate(-90 16 135)"
                >
                  Human Bottleneck Ratio →
                </text>

                {/* Data points */}
                {filteredOffers.map((offer, idx) => {
                  // Deterministic tiny jitter so overlapping ratios remain clickable
                  const jitterX = ((offer.id * 17 + idx * 7) % 11 - 5) * 1.1;
                  const jitterY = ((offer.id * 31 + idx * 13) % 11 - 5) * 1.1;
                  const cx = Math.min(525, Math.max(65, 60 + offer.ai_exposure_index * 470 + jitterX));
                  const cy = Math.min(245, Math.max(25, 250 - offer.bottleneck_ratio * 230 + jitterY));
                  const isSelected = offer.id === selectedOfferId;
                  const fill = COMPANY_COLORS[offer.company_name] ?? "#94A3B8";

                  return (
                    <g
                      key={offer.id}
                      className="cursor-pointer"
                      onClick={() => setSelectedOfferId(offer.id)}
                      onMouseEnter={() => setHoveredOffer(offer)}
                      onMouseLeave={() => setHoveredOffer(null)}
                    >
                      {isSelected && (
                        <circle cx={cx} cy={cy} r={11} fill="none" stroke="#FFFFFF" strokeWidth="1.5" strokeDasharray="3 2" />
                      )}
                      <circle
                        cx={cx}
                        cy={cy}
                        r={isSelected ? 7 : 5.5}
                        fill={fill}
                        fillOpacity={isSelected ? 1 : 0.85}
                        stroke={offer.was_revised ? "#FBBF24" : "#0B0F17"}
                        strokeWidth={offer.was_revised ? 2 : 1}
                      />
                    </g>
                  );
                })}
              </svg>
            </div>

            <div className="mt-2 min-h-[28px] flex items-center justify-between text-xs text-slate-400 border-t border-slate-800/80 pt-2">
              {hoveredOffer ? (
                <div className="truncate">
                  <span className="font-semibold text-white">{hoveredOffer.company_name}</span> ·{" "}
                  <span>{hoveredOffer.normalized_role || hoveredOffer.title}</span> —{" "}
                  <span className="font-mono text-orange-300">Exp {pct(hoveredOffer.ai_exposure_index)}</span>,{" "}
                  <span className="font-mono text-emerald-300">Bot {pct(hoveredOffer.bottleneck_ratio)}</span>
                </div>
              ) : (
                <span>Gold ring = extraction revised by Layered Oversight monitor</span>
              )}
              <span className="font-mono text-[11px] text-slate-500">
                {filteredOffers.length} plotted
              </span>
            </div>
          </div>

          {/* Right Column: Company Breakdown + Bottleneck Taxonomy */}
          <div className="lg:col-span-5 flex flex-col gap-6">
            <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
              <h2 className="text-sm font-semibold text-white mb-3">
                Exposure Profile by Company
              </h2>
              <div className="space-y-3">
                {exposure.by_company.map((c) => (
                  <div key={c.segment} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: COMPANY_COLORS[c.segment] ?? "#94A3B8" }}
                        />
                        <span className="font-medium text-slate-100">{c.segment}</span>
                        <span className="text-[11px] text-slate-500">({c.offers_count})</span>
                      </div>
                      <span className="font-mono text-slate-300">
                        Exp <span className="text-orange-300">{pct(c.avg_ai_exposure)}</span> · Bot{" "}
                        <span className="text-emerald-300">{pct(c.avg_bottleneck_ratio)}</span>
                      </span>
                    </div>
                    <div className="h-2 w-full rounded-full overflow-hidden flex bg-slate-800">
                      <div style={{ width: `${c.avg_automation_ratio * 100}%` }} className="bg-orange-500" />
                      <div style={{ width: `${c.avg_augmentation_ratio * 100}%` }} className="bg-sky-500" />
                      <div style={{ width: `${c.avg_bottleneck_ratio * 100}%` }} className="bg-emerald-500" />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 flex-1">
              <h2 className="text-sm font-semibold text-white mb-3">
                Human Bottleneck Categories
              </h2>
              {exposure.bottleneck_categories.length === 0 ? (
                <p className="text-xs text-slate-400">No bottleneck tasks recorded yet.</p>
              ) : (
                <div className="space-y-2.5">
                  {exposure.bottleneck_categories.map((b) => (
                    <div key={b.category} className="space-y-1">
                      <div className="flex justify-between text-xs">
                        <span className="text-slate-200">
                          {BOTTLENECK_LABELS[b.category] ?? b.category}
                        </span>
                        <span className="font-mono text-emerald-300">
                          {b.task_count} ({pct(b.share)})
                        </span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                        <div
                          style={{ width: `${b.share * 100}%` }}
                          className="h-full bg-emerald-500/80 rounded-full"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* Track 1 Skills Polarity + Track 4 Layered Oversight Telemetry */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Skills Polarity */}
          <div className="lg:col-span-5 rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-white">
                3NF Skills Polarity (Audited Grounded Skills)
              </h2>
              <p className="text-xs text-slate-400">
                Skills correlated with the highest AI exposure vs. highest human bottleneck resistance.
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-orange-300 mb-2">
                  Most AI-Exposed
                </h3>
                <ul className="space-y-1.5">
                  {exposure.most_exposed_skills.slice(0, 6).map((s) => (
                    <li
                      key={s.skill}
                      className="flex items-center justify-between text-xs px-2.5 py-1.5 rounded-lg bg-slate-800/60 border border-slate-800"
                    >
                      <span className="truncate text-slate-200 pr-2">{s.skill}</span>
                      <span className="font-mono text-orange-300 shrink-0">{pct(s.avg_ai_exposure)}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-emerald-300 mb-2">
                  Most Human-Resilient
                </h3>
                <ul className="space-y-1.5">
                  {exposure.most_resilient_skills.slice(0, 6).map((s) => (
                    <li
                      key={s.skill}
                      className="flex items-center justify-between text-xs px-2.5 py-1.5 rounded-lg bg-slate-800/60 border border-slate-800"
                    >
                      <span className="truncate text-slate-200 pr-2">{s.skill}</span>
                      <span className="font-mono text-emerald-300 shrink-0">{pct(s.avg_ai_exposure)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>

          {/* Track 4: Layered Agent Oversight Telemetry */}
          <div className="lg:col-span-7 rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-white">
                  Layered Agent Oversight Telemetry (Layer 1 + Layer 2)
                </h2>
                <p className="text-xs text-slate-400">
                  Deterministic guardrails (0 ms) + independent LLM auditor verifying hallucinations &amp; score calibration.
                </p>
              </div>
              <div className="flex gap-1.5 text-[11px] font-mono">
                {(["PASS", "REVISED", "FLAGGED", "REJECTED"] as const).map((v) => (
                  <span key={v} className={`px-2 py-0.5 rounded border ${verdictStyle(v)}`}>
                    {v}: {oversight.verdict_counts[v] ?? 0}
                  </span>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="rounded-lg bg-slate-950/60 border border-slate-800 p-3">
                <p className="text-slate-400 font-mono text-[11px]">L1 Pass Rate</p>
                <p className="text-lg font-semibold text-white mt-1">{pct(oversight.layer1_pass_rate)}</p>
              </div>
              <div className="rounded-lg bg-slate-950/60 border border-slate-800 p-3">
                <p className="text-slate-400 font-mono text-[11px]">L2 Trigger Rate</p>
                <p className="text-lg font-semibold text-sky-300 mt-1">{pct(oversight.layer2_trigger_rate)}</p>
              </div>
              <div className="rounded-lg bg-slate-950/60 border border-slate-800 p-3">
                <p className="text-slate-400 font-mono text-[11px]">Mean |Δ Exposure|</p>
                <p className="text-lg font-semibold text-amber-300 mt-1">
                  {oversight.avg_abs_exposure_delta.toFixed(3)}
                </p>
              </div>
              <div className="rounded-lg bg-slate-950/60 border border-slate-800 p-3">
                <p className="text-slate-400 font-mono text-[11px]">Latency P1 / L2</p>
                <p className="text-sm font-mono font-semibold text-slate-200 mt-1.5">
                  {oversight.avg_primary_latency_ms ? `${Math.round(oversight.avg_primary_latency_ms)}ms` : "—"} /{" "}
                  {oversight.avg_layer2_latency_ms ? `${Math.round(oversight.avg_layer2_latency_ms)}ms` : "—"}
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
              <div>
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-2">
                  Layer-1 Policy Flags Detected
                </h3>
                {oversight.top_flags.length === 0 ? (
                  <p className="text-xs text-emerald-300">Zero Layer-1 violations across sample.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {oversight.top_flags.map((fl) => (
                      <li
                        key={fl.rule}
                        className="flex items-center justify-between text-xs font-mono px-2.5 py-1.5 rounded-lg bg-slate-800/60 border border-slate-800"
                      >
                        <span className="text-rose-300 truncate pr-2">{fl.rule}</span>
                        <span className="text-slate-200">{fl.count}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <h3 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-2">
                  Layer-2 Exposure Bias Assessment
                </h3>
                {Object.keys(oversight.score_bias_counts).length === 0 ? (
                  <p className="text-xs text-slate-400">No Layer-2 bias labels recorded yet.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {Object.entries(oversight.score_bias_counts).map(([bias, cnt]) => (
                      <li
                        key={bias}
                        className="flex items-center justify-between text-xs font-mono px-2.5 py-1.5 rounded-lg bg-slate-800/60 border border-slate-800"
                      >
                        <span className="text-sky-300 truncate pr-2">{bias}</span>
                        <span className="text-slate-200">{cnt}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Bottom Split: Offer Explorer Table + Deep Audit Trace Inspector */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Left: Filterable Offer List */}
          <div className="lg:col-span-5 rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">
                Audited Job Offers ({filteredOffers.length})
              </h2>
              <select
                value={selectedVerdict}
                onChange={(e) => setSelectedVerdict(e.target.value)}
                className="text-xs font-mono bg-slate-950 border border-slate-700 rounded-md px-2 py-1 text-slate-200"
              >
                <option value="ALL">All Verdicts</option>
                <option value="PASS">PASS</option>
                <option value="REVISED">REVISED</option>
                <option value="FLAGGED">FLAGGED</option>
              </select>
            </div>

            <input
              type="text"
              placeholder="Search role, company, or department..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full text-xs bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-orange-500/60"
            />

            <div className="max-h-[540px] overflow-y-auto space-y-2 pr-1">
              {filteredOffers.map((offer) => {
                const active = offer.id === selectedOfferId;
                return (
                  <button
                    key={offer.id}
                    onClick={() => setSelectedOfferId(offer.id)}
                    className={`w-full text-left rounded-lg border p-3 transition ${
                      active
                        ? "border-orange-500/70 bg-orange-500/10"
                        : "border-slate-800 bg-slate-950/50 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-white truncate">
                          {offer.normalized_role || offer.title}
                        </p>
                        <p className="text-[11px] text-slate-400 truncate mt-0.5">
                          <span style={{ color: COMPANY_COLORS[offer.company_name] ?? "#CBD5E1" }}>
                            {offer.company_name}
                          </span>{" "}
                          · {offer.job_category || "General"} · {offer.experience_level || "—"}
                        </p>
                      </div>
                      <span
                        className={`text-[10px] font-mono px-1.5 py-0.5 rounded border shrink-0 ${verdictStyle(
                          offer.oversight_verdict
                        )}`}
                      >
                        {offer.oversight_verdict}
                      </span>
                    </div>
                    <div className="mt-2 flex items-center justify-between text-[11px] font-mono text-slate-400">
                      <span>
                        Exp <strong className="text-orange-300">{pct(offer.ai_exposure_index)}</strong>
                      </span>
                      <span>
                        Bot <strong className="text-emerald-300">{pct(offer.bottleneck_ratio)}</strong>
                      </span>
                      <span>{offer.tasks_count} tasks · {offer.skills_count} skills</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right: Atomic Task + 2-Layer Oversight Trace Inspector */}
          <div className="lg:col-span-7 rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-5">
            {detailLoading ? (
              <div className="py-20 text-center text-xs font-mono text-slate-400">
                Loading offer decomposition &amp; oversight trace...
              </div>
            ) : !offerDetail ? (
              <div className="py-20 text-center text-xs text-slate-400">
                Select an offer on the left or in the scatter matrix to inspect its atomic tasks and audit report.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 text-xs font-mono">
                      <span
                        className="font-semibold"
                        style={{ color: COMPANY_COLORS[offerDetail.company_name] ?? "#E2E8F0" }}
                      >
                        {offerDetail.company_name}
                      </span>
                      <span className="text-slate-600">·</span>
                      <span className="text-slate-400">{offerDetail.job_category || offerDetail.sector}</span>
                      {offerDetail.experience_level && (
                        <>
                          <span className="text-slate-600">·</span>
                          <span className="text-slate-300">{offerDetail.experience_level}</span>
                        </>
                      )}
                    </div>
                    <h2 className="text-base font-semibold text-white">{offerDetail.title}</h2>
                    {offerDetail.summary && (
                      <p className="text-xs text-slate-300 leading-relaxed max-w-2xl">
                        {offerDetail.summary}
                      </p>
                    )}
                  </div>
                  <a
                    href={offerDetail.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs font-mono px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-950 text-slate-200 hover:border-orange-500/60 hover:text-orange-300 transition shrink-0"
                  >
                    ATS Source ↗
                  </a>
                </div>

                {/* Grounded 3NF Skills */}
                {offerDetail.skills.length > 0 && (
                  <div>
                    <h3 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-2">
                      Audited Grounded Skills (PostgreSQL 3NF)
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      {offerDetail.skills.map((skill) => (
                        <span
                          key={skill}
                          className="text-[11px] font-mono px-2 py-0.5 rounded-md bg-slate-800 text-slate-200 border border-slate-700"
                        >
                          {skill}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Atomic Task Decomposition */}
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-[11px] font-mono uppercase tracking-wider text-slate-400">
                      Atomic Task Decomposition ({offerDetail.tasks.length} tasks)
                    </h3>
                    <span className="text-xs font-mono text-slate-300">
                      Deterministic Score:{" "}
                      <strong className="text-orange-300">{pct(offerDetail.ai_exposure_index)}</strong>
                    </span>
                  </div>

                  {offerDetail.tasks.map((task, idx) => (
                    <div
                      key={`${task.task_label}-${idx}`}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs font-medium text-white">{task.task_label}</p>
                        <div className="flex items-center gap-2 font-mono text-[11px]">
                          <span className={`px-2 py-0.5 rounded border ${modeStyle(task.automation_mode)}`}>
                            {task.automation_mode}
                          </span>
                          <span className="text-slate-200 font-semibold">{pct(task.exposure_score)}</span>
                        </div>
                      </div>
                      <p className="text-xs text-slate-400">{task.bottleneck_rationale}</p>
                      <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px] font-mono">
                        {task.bottleneck_category && task.bottleneck_category !== "NONE" && (
                          <span className="text-emerald-300">
                            ⚑ {BOTTLENECK_LABELS[task.bottleneck_category] ?? task.bottleneck_category}
                          </span>
                        )}
                        {task.evidence_keywords?.map((kw) => (
                          <span key={kw} className="px-1.5 py-0.5 rounded bg-slate-800/80 text-slate-400">
                            #{kw}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Two-Layer Oversight Audit Trace */}
                {offerDetail.oversight && (
                  <div className="rounded-lg border border-slate-700/80 bg-slate-950/80 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-mono uppercase tracking-wider text-sky-300">
                        Two-Layer Oversight Audit Trace
                      </h3>
                      <div className="flex items-center gap-2 text-xs font-mono">
                        {offerDetail.oversight.exposure_delta !== 0 && (
                          <span className="text-amber-300">
                            Δ Exp {offerDetail.oversight.exposure_delta > 0 ? "+" : ""}
                            {offerDetail.oversight.exposure_delta.toFixed(3)}
                          </span>
                        )}
                        <span
                          className={`px-2 py-0.5 rounded border ${verdictStyle(
                            offerDetail.oversight.final_verdict
                          )}`}
                        >
                          {offerDetail.oversight.final_verdict}
                        </span>
                      </div>
                    </div>

                    {/* Layer 1 */}
                    <div className="text-xs space-y-1 border-l-2 border-slate-700 pl-3">
                      <p className="font-mono text-slate-300">
                        Layer 1 (Deterministic Guardrails · {offerDetail.oversight.layer1_initial.latency_ms}ms) —{" "}
                        <span
                          className={
                            offerDetail.oversight.layer1_initial.passed ? "text-emerald-300" : "text-rose-300"
                          }
                        >
                          {offerDetail.oversight.layer1_initial.passed ? "PASSED" : "FLAGGED"}
                        </span>{" "}
                        · Grounding {pct(offerDetail.oversight.layer1_initial.grounded_skill_ratio)} · Verbatim max{" "}
                        {offerDetail.oversight.layer1_initial.max_verbatim_ngram}w
                      </p>
                      {offerDetail.oversight.layer1_initial.flags.map((fl, i) => (
                        <p key={i} className="text-rose-300/90 font-mono text-[11px]">
                          [{fl.severity}] {fl.rule}: {fl.message}
                        </p>
                      ))}
                    </div>

                    {/* Layer 2 */}
                    <div className="text-xs space-y-1 border-l-2 border-sky-500/60 pl-3">
                      <p className="font-mono text-slate-300">
                        Layer 2 (Independent LLM Monitor) —{" "}
                        {offerDetail.oversight.layer2.triggered ? (
                          <span className="text-sky-300">
                            TRIGGERED ({offerDetail.oversight.layer2.trigger_reason}) ·{" "}
                            {offerDetail.oversight.layer2.model} · {offerDetail.oversight.layer2.latency_ms ?? "—"}ms
                          </span>
                        ) : (
                          <span className="text-slate-500">
                            SKIPPED ({offerDetail.oversight.layer2.trigger_reason})
                          </span>
                        )}
                      </p>
                      {offerDetail.oversight.layer2.drift_notes && (
                        <p className="text-slate-300">{offerDetail.oversight.layer2.drift_notes}</p>
                      )}
                      {offerDetail.oversight.layer2.score_bias_assessment && (
                        <p className="font-mono text-[11px] text-amber-300">
                          Calibration: {offerDetail.oversight.layer2.score_bias_assessment}
                          {offerDetail.oversight.layer2.confidence !== null &&
                            ` · Confidence ${pct(offerDetail.oversight.layer2.confidence)}`}
                        </p>
                      )}
                      {offerDetail.oversight.layer1_post_revision && (
                        <p className="font-mono text-[11px] text-emerald-300">
                          Post-revision Layer-1 verification:{" "}
                          {offerDetail.oversight.layer1_post_revision.passed ? "PASSED" : "STILL FLAGGED"} ·
                          Grounding {pct(offerDetail.oversight.layer1_post_revision.grounded_skill_ratio)} (
                          {offerDetail.oversight.skills_dropped_count} ungrounded skill(s) scrubbed)
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
