from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class SegmentExposureStat(BaseModel):
    """Agrégat d'exposition IA et de tâches goulots par segment (métier ou entreprise)."""
    segment: str
    sector: str | None = None
    offers_count: int
    avg_ai_exposure: float
    avg_bottleneck_ratio: float
    avg_automation_ratio: float
    avg_augmentation_ratio: float


class SkillExposureStat(BaseModel):
    """Profil d'exposition IA moyen associé à une compétence 3NF."""
    skill: str
    offers_count: int
    avg_ai_exposure: float
    avg_bottleneck_ratio: float


class BottleneckBreakdownStat(BaseModel):
    """Distribution des catégories de goulots d'étranglement humains."""
    category: str
    task_count: int
    share: float


class OfferPreviewStat(BaseModel):
    """Résumé d'offre enrichie pour la matrice interactive et le sélecteur d'audit."""
    id: int
    title: str
    normalized_role: str | None = None
    company_name: str
    sector: str
    job_category: str | None = None
    experience_level: str | None = None
    contract_type: str | None = None
    location: str | None = None
    workplace_type: str | None = None
    ai_exposure_index: float
    bottleneck_ratio: float
    automation_ratio: float
    augmentation_ratio: float
    tasks_count: int
    skills_count: int
    oversight_verdict: str
    was_revised: bool
    source_url: str
    published_at: date | None = None


class LaborExposureAnalyticsResponse(BaseModel):
    """Réponse complète de GET /api/v1/analytics/exposure."""
    total_active_offers: int
    enriched_offers_count: int
    total_tasks_analyzed: int
    avg_ai_exposure: float
    avg_bottleneck_ratio: float
    avg_automation_ratio: float
    avg_augmentation_ratio: float
    by_company: list[SegmentExposureStat] = Field(default_factory=list)
    by_category: list[SegmentExposureStat] = Field(default_factory=list)
    bottleneck_categories: list[BottleneckBreakdownStat] = Field(default_factory=list)
    most_exposed_skills: list[SkillExposureStat] = Field(default_factory=list)
    most_resilient_skills: list[SkillExposureStat] = Field(default_factory=list)
    offers: list[OfferPreviewStat] = Field(default_factory=list)


class RuleFlagStat(BaseModel):
    rule: str
    count: int


class OversightAnalyticsResponse(BaseModel):
    """Réponse complète de GET /api/v1/analytics/oversight (métriques Piste #4)."""
    total_audited: int
    verdict_counts: dict[str, int]
    layer1_pass_rate: float
    layer2_trigger_rate: float
    revision_rate: float
    avg_initial_skill_grounding: float
    avg_final_skill_grounding: float
    total_hallucinated_skills_dropped: int
    avg_abs_exposure_delta: float
    avg_primary_latency_ms: float | None = None
    avg_layer2_latency_ms: float | None = None
    top_flags: list[RuleFlagStat] = Field(default_factory=list)
    score_bias_counts: dict[str, int] = Field(default_factory=dict)


class EnrichedOfferDetailResponse(BaseModel):
    """Vue détaillée d'une offre : tâches atomiques + skills 3NF + trace complète d'audit 2 couches."""
    id: int
    title: str
    company_name: str
    sector: str
    location: str | None = None
    workplace_type: str | None = None
    job_category: str | None = None
    normalized_role: str | None = None
    experience_level: str | None = None
    contract_type: str | None = None
    source_url: str
    published_at: date | None = None
    last_seen_at: datetime
    summary: str | None = None
    skills: list[str] = Field(default_factory=list)
    ai_exposure_index: float | None = None
    bottleneck_ratio: float | None = None
    automation_ratio: float | None = None
    augmentation_ratio: float | None = None
    tasks: list[dict[str, Any]] = Field(default_factory=list)
    oversight: dict[str, Any] | None = None
