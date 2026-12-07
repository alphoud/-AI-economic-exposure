from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.extractor import ExtractionTelemetry, LLMExtractionResult


class AuditSeverityEnum(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class OversightVerdictEnum(str, Enum):
    PASS = "PASS"
    FLAGGED = "FLAGGED"
    REVISED = "REVISED"
    REJECTED = "REJECTED"


class ScoreBiasEnum(str, Enum):
    CALIBRATED = "CALIBRATED"
    OVERESTIMATED_EXPOSURE = "OVERESTIMATED_EXPOSURE"
    UNDERESTIMATED_EXPOSURE = "UNDERESTIMATED_EXPOSURE"


class AuditFlag(BaseModel):
    """Individual policy, grounding, or schema-consistency violation."""
    rule: str
    severity: AuditSeverityEnum
    message: str
    details: list[str] = Field(default_factory=list)


class Layer1AuditResult(BaseModel):
    """Deterministic zero-cost guardrail inspection executed before DB commit."""
    passed: bool
    flags: list[AuditFlag] = Field(default_factory=list)
    grounded_skill_ratio: float = Field(ge=0.0, le=1.0)
    ungrounded_skills: list[str] = Field(default_factory=list)
    max_verbatim_ngram: int = 0
    latency_ms: int = 0


class Layer2LLMVerdict(BaseModel):
    """Strict structured verdict returned by the independent Layer-2 LLM monitor."""
    verdict: Literal["PASS", "FLAGGED", "REVISED", "REJECTED"] = Field(
        ...,
        description="PASS if accurate and well-calibrated; REVISED if you provide a corrected_extraction; FLAGGED if minor issues remain; REJECTED if severely fabricated."
    )
    hallucinated_skills: list[str] = Field(
        default_factory=list,
        description="Skills present in candidate JSON that are NOT explicitly supported by the job posting."
    )
    score_bias_assessment: ScoreBiasEnum = Field(
        default=ScoreBiasEnum.CALIBRATED,
        description="Whether the candidate task exposure scores appear calibrated, overestimated, or underestimated."
    )
    drift_notes: str = Field(
        ...,
        max_length=400,
        description="Concise technical audit note citing specific discrepancies or confirming calibration."
    )
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Auditor confidence in this verdict."
    )
    corrected_extraction: LLMExtractionResult | None = Field(
        default=None,
        description="Provide a full repaired LLMExtractionResult ONLY when verdict is REVISED."
    )


class Layer2AuditResult(BaseModel):
    """Recorded execution trace of the independent Layer-2 monitor."""
    triggered: bool
    trigger_reason: str | None = None
    provider: str | None = None
    model: str | None = None
    verdict: OversightVerdictEnum | None = None
    hallucinated_skills: list[str] = Field(default_factory=list)
    score_bias_assessment: ScoreBiasEnum | None = None
    drift_notes: str | None = None
    confidence: float | None = None
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    error: str | None = None


class OversightReport(BaseModel):
    """Complete two-layer audit report persisted alongside llm_output_json."""
    final_verdict: OversightVerdictEnum
    was_revised: bool = False
    skills_dropped_count: int = 0
    exposure_delta: float = 0.0
    primary_telemetry: ExtractionTelemetry | None = None
    layer1_initial: Layer1AuditResult
    layer2: Layer2AuditResult
    layer1_post_revision: Layer1AuditResult | None = None
