from unittest.mock import AsyncMock

import pytest

from app.batch.oversight import LayeredOversightMonitor, run_layer1_audit
from app.schemas.extractor import (
    AutomationModeEnum,
    BottleneckCategoryEnum,
    ContractTypeEnum,
    ExperienceLevelEnum,
    LLMExtractionResult,
    TaskExposureItem,
)
from app.schemas.oversight import (
    Layer2LLMVerdict,
    OversightVerdictEnum,
    ScoreBiasEnum,
)


def _sample_tasks() -> list[TaskExposureItem]:
    return [
        TaskExposureItem(
            task_label="Write automated SQL ETL transformations",
            automation_mode=AutomationModeEnum.AUTOMATION,
            exposure_score=0.85,
            bottleneck_category=BottleneckCategoryEnum.NONE,
            bottleneck_rationale="Standard SQL pipelines can be generated and tested by coding agents.",
            evidence_keywords=["SQL", "ETL"],
        ),
        TaskExposureItem(
            task_label="Design distributed PostgreSQL partitioning",
            automation_mode=AutomationModeEnum.AUGMENTATION,
            exposure_score=0.50,
            bottleneck_category=BottleneckCategoryEnum.AMBIGUOUS_JUDGMENT,
            bottleneck_rationale="AI drafts options but staff engineers own production trade-offs.",
            evidence_keywords=["PostgreSQL", "distributed"],
        ),
        TaskExposureItem(
            task_label="Lead incident response and SOC2 sign-off",
            automation_mode=AutomationModeEnum.HUMAN_BOTTLENECK,
            exposure_score=0.15,
            bottleneck_category=BottleneckCategoryEnum.ACCOUNTABILITY_COMPLIANCE,
            bottleneck_rationale="Regulatory sign-off and production liability require human authority.",
            evidence_keywords=["incident response", "SOC2"],
        ),
    ]


def test_deterministic_task_aggregation():
    """Vérifie que ai_exposure_index et bottleneck_ratio sont calculés de manière déterministe depuis tasks[]."""
    res = LLMExtractionResult(
        normalized_role="Data Platform Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.SENIOR,
        skills=["Python", "PostgreSQL", "SQL"],
        summary="Build resilient data pipelines and uphold SOC2 compliance.",
        tasks=_sample_tasks(),
        # Même si le LLM passe des valeurs incohérentes, le validateur recalcule
        ai_exposure_index=0.99,
        bottleneck_ratio=0.0,
    )
    assert res.ai_exposure_index == pytest.approx(0.5, abs=0.001)
    assert res.bottleneck_ratio == pytest.approx(0.333, abs=0.001)
    assert res.automation_ratio == pytest.approx(0.333, abs=0.001)
    assert res.augmentation_ratio == pytest.approx(0.333, abs=0.001)


def test_layer1_detects_hallucinated_skills_seniority_mismatch_and_verbatim():
    """Vérifie la détection Couche 1 : skills non ancrés, stage=SENIOR, rubrique incohérente et fuite verbatim."""
    raw_posting = (
        "Join our backend team as a 6-month student intern. You will build Python and Postgres ETL scripts "
        "and collaborate closely with senior staff engineers across the London and Paris offices every week."
    )
    candidate = LLMExtractionResult(
        normalized_role="Backend Intern",
        contract_type=ContractTypeEnum.INTERNSHIP,
        experience_level=ExperienceLevelEnum.SENIOR,  # Conflit avec INTERNSHIP
        skills=["Python", "PostgreSQL", "Rust", "Kubernetes"],  # Rust et Kubernetes hallucinés
        # Copie mot-à-mot > 12 mots consécutifs du texte source
        summary=(
            "You will build Python and Postgres ETL scripts and collaborate closely with senior "
            "staff engineers across the London and Paris offices every week."
        ),
        tasks=[
            TaskExposureItem(
                task_label="Approve legal security audits",
                automation_mode=AutomationModeEnum.HUMAN_BOTTLENECK,
                exposure_score=0.80,  # Incohérent avec HUMAN_BOTTLENECK (> 0.35)
                bottleneck_category=BottleneckCategoryEnum.NONE,  # Manquant pour HUMAN_BOTTLENECK
                bottleneck_rationale="Needs sign-off.",
                evidence_keywords=["audits"],
            )
        ],
    )

    l1 = run_layer1_audit(title="Stage Backend Python", cleaned_text=raw_posting, extraction=candidate)

    assert l1.passed is False
    rules = {f.rule for f in l1.flags}
    assert "UNGROUNDED_SKILLS" in rules
    assert "SENIORITY_CONTRACT_MISMATCH" in rules
    assert "MODE_SCORE_MISMATCH" in rules
    assert "VERBATIM_IP_LEAK" in rules
    assert set(l1.ungrounded_skills) == {"Rust", "Kubernetes"}
    assert l1.grounded_skill_ratio == 0.5  # Python + PostgreSQL (via alias 'Postgres') ancrés
    assert l1.max_verbatim_ngram >= 12


@pytest.mark.asyncio
async def test_layered_monitor_triggers_l2_and_repairs_output():
    """Vérifie que la Couche 2 est déclenchée sur un flag Couche 1 et applique la correction vérifiée."""
    raw_posting = "We are hiring a Python and SQL engineer to build ETL jobs and manage SOC2 audits."
    initial = LLMExtractionResult(
        normalized_role="Data Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.MID,
        skills=["Python", "SQL", "Terraform"],  # Terraform halluciné
        summary="Develop Python data pipelines and support compliance.",
        tasks=_sample_tasks(),
    )

    repaired = LLMExtractionResult(
        normalized_role="Data Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.MID,
        skills=["Python", "SQL"],
        summary="Develop Python data pipelines and support compliance.",
        tasks=[
            TaskExposureItem(
                task_label="Build Python and SQL ETL jobs",
                automation_mode=AutomationModeEnum.AUTOMATION,
                exposure_score=0.80,
                bottleneck_category=BottleneckCategoryEnum.NONE,
                bottleneck_rationale="Routine ETL generation is highly automatable.",
                evidence_keywords=["Python", "SQL", "ETL"],
            ),
            TaskExposureItem(
                task_label="Manage SOC2 compliance audits",
                automation_mode=AutomationModeEnum.HUMAN_BOTTLENECK,
                exposure_score=0.10,
                bottleneck_category=BottleneckCategoryEnum.ACCOUNTABILITY_COMPLIANCE,
                bottleneck_rationale="Compliance sign-off requires human accountability.",
                evidence_keywords=["SOC2", "audits"],
            ),
        ],
    )

    monitor = LayeredOversightMonitor(enable_l2=False)
    monitor.enable_l2 = True
    monitor.provider = "mistral"
    monitor.model = "mistral-medium-latest"
    monitor._run_layer2_llm = AsyncMock(
        return_value=(
            Layer2LLMVerdict(
                verdict="REVISED",
                hallucinated_skills=["Terraform"],
                score_bias_assessment=ScoreBiasEnum.OVERESTIMATED_EXPOSURE,
                drift_notes="Dropped ungrounded skill Terraform and recalibrated task exposure.",
                confidence=0.94,
                corrected_extraction=repaired,
            ),
            420,
            600,
            210,
        )
    )

    final_res, report = await monitor.audit(
        title="Data Engineer",
        raw_text_content=raw_posting,
        extraction=initial,
    )

    assert report.final_verdict == OversightVerdictEnum.REVISED
    assert report.was_revised is True
    assert report.layer2.triggered is True
    assert report.layer2.trigger_reason == "LAYER1_FLAG"
    assert report.skills_dropped_count == 1
    assert final_res.skills == ["Python", "SQL"]
    assert report.layer1_initial.grounded_skill_ratio == pytest.approx(0.667, abs=0.001)
    assert report.layer1_post_revision is not None
    assert report.layer1_post_revision.passed is True
    assert report.layer1_post_revision.grounded_skill_ratio == 1.0
    assert report.exposure_delta == pytest.approx(-0.05, abs=0.001)


@pytest.mark.asyncio
async def test_layered_monitor_fallback_sanitizes_when_l2_disabled():
    """Vérifie la résilience : si L2 est désactivée, la réparation déterministe purge les skills non ancrés."""
    raw_posting = "Internship for a Python developer building internal scripts."
    initial = LLMExtractionResult(
        normalized_role="Python Intern",
        contract_type=ContractTypeEnum.INTERNSHIP,
        experience_level=ExperienceLevelEnum.SENIOR,
        skills=["Python", "Spark"],  # Spark halluciné
        summary="Build internal automation scripts in Python.",
        tasks=[
            TaskExposureItem(
                task_label="Write internal Python scripts",
                automation_mode=AutomationModeEnum.AUTOMATION,
                exposure_score=0.80,
                bottleneck_category=BottleneckCategoryEnum.NONE,
                bottleneck_rationale="Scripting tasks are strongly exposed to coding agents.",
                evidence_keywords=["Python", "scripts"],
            )
        ],
    )

    monitor = LayeredOversightMonitor(enable_l2=False)
    final_res, report = await monitor.audit(
        title="Python Intern",
        raw_text_content=raw_posting,
        extraction=initial,
    )

    assert report.final_verdict == OversightVerdictEnum.REVISED
    assert report.skills_dropped_count == 1
    assert final_res.skills == ["Python"]
    assert final_res.experience_level == ExperienceLevelEnum.JUNIOR
    assert report.layer1_post_revision is not None
    assert report.layer1_post_revision.passed is True
