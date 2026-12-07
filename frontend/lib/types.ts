export interface SegmentExposureStat {
  segment: string;
  sector: string | null;
  offers_count: number;
  avg_ai_exposure: number;
  avg_bottleneck_ratio: number;
  avg_automation_ratio: number;
  avg_augmentation_ratio: number;
}

export interface SkillExposureStat {
  skill: string;
  offers_count: number;
  avg_ai_exposure: number;
  avg_bottleneck_ratio: number;
}

export interface BottleneckBreakdownStat {
  category: string;
  task_count: number;
  share: number;
}

export interface OfferPreviewStat {
  id: number;
  title: string;
  normalized_role: string | null;
  company_name: string;
  sector: string;
  job_category: string | null;
  experience_level: string | null;
  contract_type: string | null;
  location: string | null;
  workplace_type: string | null;
  ai_exposure_index: number;
  bottleneck_ratio: number;
  automation_ratio: number;
  augmentation_ratio: number;
  tasks_count: number;
  skills_count: number;
  oversight_verdict: string;
  was_revised: boolean;
  source_url: string;
  published_at: string | null;
}

export interface LaborExposureAnalytics {
  total_active_offers: number;
  enriched_offers_count: number;
  total_tasks_analyzed: number;
  avg_ai_exposure: number;
  avg_bottleneck_ratio: number;
  avg_automation_ratio: number;
  avg_augmentation_ratio: number;
  by_company: SegmentExposureStat[];
  by_category: SegmentExposureStat[];
  bottleneck_categories: BottleneckBreakdownStat[];
  most_exposed_skills: SkillExposureStat[];
  most_resilient_skills: SkillExposureStat[];
  offers: OfferPreviewStat[];
}

export interface RuleFlagStat {
  rule: string;
  count: number;
}

export interface OversightAnalytics {
  total_audited: number;
  verdict_counts: Record<string, number>;
  layer1_pass_rate: number;
  layer2_trigger_rate: number;
  revision_rate: number;
  avg_initial_skill_grounding: number;
  avg_final_skill_grounding: number;
  total_hallucinated_skills_dropped: number;
  avg_abs_exposure_delta: number;
  avg_primary_latency_ms: number | null;
  avg_layer2_latency_ms: number | null;
  top_flags: RuleFlagStat[];
  score_bias_counts: Record<string, number>;
}

export interface TaskExposureItem {
  task_label: string;
  automation_mode: "AUTOMATION" | "AUGMENTATION" | "HUMAN_BOTTLENECK";
  exposure_score: number;
  bottleneck_category: string;
  bottleneck_rationale: string;
  evidence_keywords: string[];
}

export interface AuditFlag {
  rule: string;
  severity: "LOW" | "MEDIUM" | "HIGH";
  message: string;
  details: string[];
}

export interface Layer1AuditResult {
  passed: boolean;
  flags: AuditFlag[];
  grounded_skill_ratio: number;
  ungrounded_skills: string[];
  max_verbatim_ngram: number;
  latency_ms: number;
}

export interface Layer2AuditResult {
  triggered: boolean;
  trigger_reason: string | null;
  provider: string | null;
  model: string | null;
  verdict: string | null;
  hallucinated_skills: string[];
  score_bias_assessment: string | null;
  drift_notes: string | null;
  confidence: number | null;
  latency_ms: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  error: string | null;
}

export interface OversightReport {
  final_verdict: string;
  was_revised: boolean;
  skills_dropped_count: number;
  exposure_delta: number;
  primary_telemetry: {
    provider: string;
    model: string;
    latency_ms: number;
    prompt_tokens?: number | null;
    completion_tokens?: number | null;
  } | null;
  layer1_initial: Layer1AuditResult;
  layer2: Layer2AuditResult;
  layer1_post_revision: Layer1AuditResult | null;
}

export interface EnrichedOfferDetail {
  id: number;
  title: string;
  company_name: string;
  sector: string;
  location: string | null;
  workplace_type: string | null;
  job_category: string | null;
  normalized_role: string | null;
  experience_level: string | null;
  contract_type: string | null;
  source_url: string;
  published_at: string | null;
  last_seen_at: string;
  summary: string | null;
  skills: string[];
  ai_exposure_index: number | null;
  bottleneck_ratio: number | null;
  automation_ratio: number | null;
  augmentation_ratio: number | null;
  tasks: TaskExposureItem[];
  oversight: OversightReport | null;
}

export interface SnapshotPayload {
  generated_at: string;
  exposure: LaborExposureAnalytics;
  oversight: OversightAnalytics;
  offer_details: Record<string, EnrichedOfferDetail>;
}
