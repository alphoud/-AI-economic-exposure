from enum import Enum

from pydantic import BaseModel, Field, model_validator


class ContractTypeEnum(str, Enum):
    """
    Standardized international labor contract types.
    Maps local terms (e.g. French 'Stage', 'Alternance', 'CDI') to universal categories.
    """
    FULL_TIME = "FULL_TIME"            # Permanent / CDI / Full-time
    FIXED_TERM = "FIXED_TERM"          # Temporary / CDD / Fixed-term
    INTERNSHIP = "INTERNSHIP"          # Student internship / Stage
    APPRENTICESHIP = "APPRENTICESHIP"  # Work-study / Alternance / Contrat d'apprentissage
    FREELANCE = "FREELANCE"            # Independent contractor / Freelance
    OTHER = "OTHER"                    # Undetermined


class ExperienceLevelEnum(str, Enum):
    """Standardized seniority levels."""
    JUNIOR = "JUNIOR"              # 0-2 years / Entry level / Graduate / Student
    MID = "MID"                    # 2-5 years / Intermediate
    SENIOR = "SENIOR"              # 5+ years / Experienced
    LEAD = "LEAD"                  # Lead / Manager / Staff / Principal
    INDETERMINE = "INDETERMINE"


class AutomationModeEnum(str, Enum):
    """
    Task-level AI economic impact taxonomy inspired by Anthropic's Economic Index
    and task-bottleneck labor market research (2026).
    """
    AUTOMATION = "AUTOMATION"                # End-to-end executable by current LLMs/agents
    AUGMENTATION = "AUGMENTATION"            # AI-assisted, human-directed & verified
    HUMAN_BOTTLENECK = "HUMAN_BOTTLENECK"    # Irreducible human accountability/context bottleneck


class BottleneckCategoryEnum(str, Enum):
    """Primary reason why a task resists full AI automation."""
    NONE = "NONE"
    ACCOUNTABILITY_COMPLIANCE = "ACCOUNTABILITY_COMPLIANCE"  # Legal, security, financial sign-off
    STAKEHOLDER_NEGOTIATION = "STAKEHOLDER_NEGOTIATION"      # Sales, executive alignment, hiring
    AMBIGUOUS_JUDGMENT = "AMBIGUOUS_JUDGMENT"                # Novel R&D, architecture, incident command
    PHYSICAL_OR_CLASSIFIED = "PHYSICAL_OR_CLASSIFIED"        # Hardware, on-site lab, restricted ops


class TaskExposureItem(BaseModel):
    """Atomic job task decomposed from a posting with calibrated AI exposure metrics."""
    task_label: str = Field(
        ...,
        min_length=3,
        max_length=140,
        description="Concise 4-12 word description of an atomic responsibility from the posting."
    )
    automation_mode: AutomationModeEnum = Field(
        ...,
        description="Whether current AI automates, augments, or hits a human bottleneck on this task."
    )
    exposure_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Rubric score in [0.0, 1.0]: 0.00-0.30 HUMAN_BOTTLENECK, 0.31-0.65 AUGMENTATION, 0.66-1.00 AUTOMATION."
    )
    bottleneck_category: BottleneckCategoryEnum = Field(
        default=BottleneckCategoryEnum.NONE,
        description="Primary human bottleneck category; must be NONE only when automation_mode is AUTOMATION."
    )
    bottleneck_rationale: str = Field(
        ...,
        min_length=5,
        max_length=240,
        description="1 concise sentence explaining why AI can automate this task or what human bottleneck constrains it."
    )
    evidence_keywords: list[str] = Field(
        default_factory=list,
        description="2-4 short keywords or brief phrases from the posting anchoring this task (never full verbatim sentences)."
    )


class LLMExtractionResult(BaseModel):
    """
    Strict machine-to-machine extraction schema for job postings.
    Combines structured recruitment entities with task-level AI labor exposure
    and deterministic aggregation from atomic tasks.
    """
    normalized_role: str = Field(
        ...,
        description="Canonical job title stripped of marketing buzzwords (e.g., 'Backend Software Engineer', 'Account Executive')."
    )
    contract_type: ContractTypeEnum = Field(
        default=ContractTypeEnum.OTHER,
        description="Universal contract type. Map French 'Stage' to INTERNSHIP, 'Alternance/Apprentissage' to APPRENTICESHIP, 'CDI' to FULL_TIME, 'CDD' to FIXED_TERM."
    )
    experience_level: ExperienceLevelEnum = Field(
        default=ExperienceLevelEnum.INDETERMINE,
        description="Seniority level required for the position. Use JUNIOR for internships, apprenticeships, or 0-2 years of experience."
    )
    skills: list[str] = Field(
        default_factory=list,
        description="Explicit technical tools, languages, frameworks, certifications, or domain methods mentioned in the posting."
    )
    summary: str = Field(
        ...,
        description="Concise 1-2 sentence neutral summary of the primary mission. Never copy full sentences verbatim."
    )
    tasks: list[TaskExposureItem] = Field(
        default_factory=list,
        description="3 to 6 distinct atomic job tasks extracted from the posting with AI exposure and bottleneck classification."
    )

    # Agrégats calculés de façon déterministe depuis tasks[] (jamais inventés par le LLM)
    ai_exposure_index: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Deterministic mean of task exposure_score values."
    )
    bottleneck_ratio: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Deterministic share of tasks classified as HUMAN_BOTTLENECK."
    )
    automation_ratio: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Deterministic share of tasks classified as AUTOMATION."
    )
    augmentation_ratio: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Deterministic share of tasks classified as AUGMENTATION."
    )

    @model_validator(mode="after")
    def recompute_deterministic_metrics(self) -> "LLMExtractionResult":
        """Recalcule systématiquement les métriques économiques à partir de tasks[]."""
        if self.tasks:
            n = len(self.tasks)
            self.ai_exposure_index = round(sum(t.exposure_score for t in self.tasks) / n, 3)
            self.bottleneck_ratio = round(
                sum(1 for t in self.tasks if t.automation_mode == AutomationModeEnum.HUMAN_BOTTLENECK) / n, 3
            )
            self.automation_ratio = round(
                sum(1 for t in self.tasks if t.automation_mode == AutomationModeEnum.AUTOMATION) / n, 3
            )
            self.augmentation_ratio = round(
                sum(1 for t in self.tasks if t.automation_mode == AutomationModeEnum.AUGMENTATION) / n, 3
            )
        return self


class ExtractionTelemetry(BaseModel):
    """Lightweight operational telemetry captured on each LLM call."""
    provider: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
