from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db
from app.api.main import app
from app.models.company import Company, CompanySource
from app.models.crawl_run import CrawlRun
from app.models.job_offer import JobOffer
from app.models.skill import JobSkill, Skill


@pytest.mark.asyncio
async def test_analytics_exposure_oversight_and_offer_detail(db_session, test_session_factory):
    """Vérifie les 3 endpoints /api/v1/analytics (exposure, oversight, offers/{id}) sur PostgreSQL."""
    now = datetime.now(UTC)
    company = Company(name="Stripe", sector="FinTech & Paiements")
    db_session.add(company)
    await db_session.flush()

    source = CompanySource(
        company_id=company.id,
        ats_type="GREENHOUSE",
        tenant_identifier="stripe",
        api_base_url="https://boards-api.greenhouse.io",
        country_code="GLOBAL",
    )
    db_session.add(source)
    await db_session.flush()

    run = CrawlRun(
        company_source_id=source.id,
        status="SUCCESS",
        offers_found_count=2,
        started_at=now,
        finished_at=now,
    )
    db_session.add(run)
    await db_session.flush()

    offer1 = JobOffer(
        company_source_id=source.id,
        ats_requisition_id="str_1",
        title="Backend Data Engineer",
        normalized_role="Data Engineer",
        experience_level="MID",
        contract_type="FULL_TIME",
        job_category="Engineering",
        location="Paris",
        workplace_type="Hybrid",
        source_url="https://boards.greenhouse.io/stripe/jobs/str_1",
        text_sha256="a" * 64,
        llm_output_json={
            "normalized_role": "Data Engineer",
            "summary": "Build ETL pipelines.",
            "skills": ["Python", "SQL"],
            "ai_exposure_index": 0.72,
            "bottleneck_ratio": 0.0,
            "automation_ratio": 0.5,
            "augmentation_ratio": 0.5,
            "tasks": [
                {
                    "task_label": "Write SQL pipelines",
                    "automation_mode": "AUTOMATION",
                    "exposure_score": 0.85,
                    "bottleneck_category": "NONE",
                    "bottleneck_rationale": "Automatable via coding agents.",
                    "evidence_keywords": ["SQL"],
                },
                {
                    "task_label": "Optimize Spark schemas",
                    "automation_mode": "AUGMENTATION",
                    "exposure_score": 0.59,
                    "bottleneck_category": "AMBIGUOUS_JUDGMENT",
                    "bottleneck_rationale": "AI assists but engineers validate.",
                    "evidence_keywords": ["Spark"],
                },
            ],
            "oversight": {
                "final_verdict": "PASS",
                "was_revised": False,
                "skills_dropped_count": 0,
                "exposure_delta": 0.0,
                "primary_telemetry": {"provider": "mistral", "model": "mistral-small-latest", "latency_ms": 620},
                "layer1_initial": {"passed": True, "flags": [], "grounded_skill_ratio": 1.0, "ungrounded_skills": []},
                "layer2": {"triggered": False, "trigger_reason": "SKIPPED"},
            },
        },
        first_seen_at=now,
        last_seen_at=now,
        first_seen_run_id=run.id,
    )

    offer2 = JobOffer(
        company_source_id=source.id,
        ats_requisition_id="str_2",
        title="Enterprise Compliance Counsel",
        normalized_role="Compliance Counsel",
        experience_level="SENIOR",
        contract_type="FULL_TIME",
        job_category="Legal",
        location="Dublin",
        workplace_type="On-site",
        source_url="https://boards.greenhouse.io/stripe/jobs/str_2",
        text_sha256="b" * 64,
        llm_output_json={
            "normalized_role": "Compliance Counsel",
            "summary": "Oversee EU payment regulation sign-offs.",
            "skills": ["GDPR", "PSD2"],
            "ai_exposure_index": 0.22,
            "bottleneck_ratio": 0.5,
            "automation_ratio": 0.0,
            "augmentation_ratio": 0.5,
            "tasks": [
                {
                    "task_label": "Sign off regulatory filings",
                    "automation_mode": "HUMAN_BOTTLENECK",
                    "exposure_score": 0.10,
                    "bottleneck_category": "ACCOUNTABILITY_COMPLIANCE",
                    "bottleneck_rationale": "Legal liability requires human counsel.",
                    "evidence_keywords": ["regulatory"],
                },
                {
                    "task_label": "Review vendor DPAs",
                    "automation_mode": "AUGMENTATION",
                    "exposure_score": 0.34,
                    "bottleneck_category": "ACCOUNTABILITY_COMPLIANCE",
                    "bottleneck_rationale": "AI summarizes clauses; counsel approves risk.",
                    "evidence_keywords": ["DPA"],
                },
            ],
            "oversight": {
                "final_verdict": "REVISED",
                "was_revised": True,
                "skills_dropped_count": 1,
                "exposure_delta": -0.12,
                "primary_telemetry": {"provider": "mistral", "model": "mistral-small-latest", "latency_ms": 740},
                "layer1_initial": {
                    "passed": False,
                    "flags": [{"rule": "UNGROUNDED_SKILLS", "severity": "MEDIUM", "message": "1 ungrounded"}],
                    "grounded_skill_ratio": 0.667,
                    "ungrounded_skills": ["SOX"],
                },
                "layer2": {
                    "triggered": True,
                    "trigger_reason": "LAYER1_FLAG",
                    "verdict": "REVISED",
                    "score_bias_assessment": "OVERESTIMATED_EXPOSURE",
                    "latency_ms": 910,
                },
                "layer1_post_revision": {"passed": True, "flags": [], "grounded_skill_ratio": 1.0, "ungrounded_skills": []},
            },
        },
        first_seen_at=now,
        last_seen_at=now,
        first_seen_run_id=run.id,
    )
    db_session.add_all([offer1, offer2])
    await db_session.flush()

    s_py = Skill(name="Python", category="TECHNICAL")
    s_gdpr = Skill(name="GDPR", category="TECHNICAL")
    db_session.add_all([s_py, s_gdpr])
    await db_session.flush()
    db_session.add_all([
        JobSkill(job_offer_id=offer1.id, skill_id=s_py.id),
        JobSkill(job_offer_id=offer2.id, skill_id=s_gdpr.id),
    ])
    await db_session.commit()

    async def override_get_db():
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res_exp = await client.get("/api/v1/analytics/exposure")
            res_ov = await client.get("/api/v1/analytics/oversight")
            res_det = await client.get(f"/api/v1/analytics/offers/{offer2.id}")
            res_404 = await client.get("/api/v1/analytics/offers/999999")
    finally:
        app.dependency_overrides.clear()

    assert res_exp.status_code == 200
    exp_data = res_exp.json()
    assert exp_data["total_active_offers"] == 2
    assert exp_data["enriched_offers_count"] == 2
    assert exp_data["total_tasks_analyzed"] == 4
    assert exp_data["avg_ai_exposure"] == pytest.approx(0.47, abs=0.001)
    assert exp_data["by_company"][0]["segment"] == "Stripe"
    assert exp_data["by_category"][0]["segment"] == "Engineering"
    assert exp_data["bottleneck_categories"][0]["category"] == "ACCOUNTABILITY_COMPLIANCE"
    assert exp_data["most_exposed_skills"][0]["skill"] == "Python"
    assert exp_data["most_resilient_skills"][0]["skill"] == "GDPR"

    assert res_ov.status_code == 200
    ov_data = res_ov.json()
    assert ov_data["total_audited"] == 2
    assert ov_data["verdict_counts"]["PASS"] == 1
    assert ov_data["verdict_counts"]["REVISED"] == 1
    assert ov_data["layer1_pass_rate"] == 0.5
    assert ov_data["layer2_trigger_rate"] == 0.5
    assert ov_data["revision_rate"] == 0.5
    assert ov_data["total_hallucinated_skills_dropped"] == 1
    assert ov_data["avg_final_skill_grounding"] == 1.0
    assert ov_data["top_flags"][0]["rule"] == "UNGROUNDED_SKILLS"

    assert res_det.status_code == 200
    det_data = res_det.json()
    assert det_data["company_name"] == "Stripe"
    assert det_data["skills"] == ["GDPR"]
    assert len(det_data["tasks"]) == 2
    assert det_data["oversight"]["final_verdict"] == "REVISED"

    assert res_404.status_code == 404
