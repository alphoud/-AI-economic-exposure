from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import text

from app.batch.pipeline import persist_job_skills, reconcile_crawl_run
from app.models.company import Company, CompanySource
from app.models.crawl_run import CrawlRun
from app.schemas.extractor import ContractTypeEnum, ExperienceLevelEnum, LLMExtractionResult
from app.schemas.job import StandardJob


def _make_job(req_id: str, title: str = "Backend Engineer", content: str = "<p>Python SQL</p>") -> StandardJob:
    return StandardJob(
        requisition_id=req_id,
        title=title,
        source_url=f"https://boards.greenhouse.io/test/jobs/{req_id}",
        location="Paris, France",
        workplace_type="Hybrid",
        job_category="Engineering",
        text_content=content,
    )


async def _seed_company_source(db_session) -> int:
    company = Company(name="TestCorp", sector="Tech")
    db_session.add(company)
    await db_session.flush()

    source = CompanySource(
        company_id=company.id,
        ats_type="GREENHOUSE",
        tenant_identifier="testcorp",
        api_base_url="https://boards-api.greenhouse.io",
        country_code="FR",
    )
    db_session.add(source)
    await db_session.commit()
    return source.id


async def _create_success_run(db_session, source_id: int, count: int) -> int:
    now = datetime.now(timezone.utc)
    run = CrawlRun(
        company_source_id=source_id,
        status="SUCCESS",
        offers_found_count=count,
        started_at=now,
        finished_at=now,
    )
    db_session.add(run)
    await db_session.commit()
    return run.id


@pytest.mark.asyncio
async def test_reconcile_baseline_deduplicates_and_caps_enqueue(db_session):
    """
    Vérifie sur un baseline run :
    - Déduplication par requisition_id (pas de crash ON CONFLICT dans UNNEST)
    - Marquage is_baseline = TRUE et zéro alerte MATCH_WATCHLIST_ALERTS
    - Plafond à 5 tâches ENRICH_JOB_LLM enfilées dans task_queue
    """
    source_id = await _seed_company_source(db_session)
    jobs = [_make_job(f"req_{i}") for i in range(6)]
    jobs.append(_make_job("req_0", title="Duplicate Req 0"))  # Doublon volontaire

    run_id = await _create_success_run(db_session, source_id, len(jobs))
    ok = await reconcile_crawl_run(db_session, run_id, source_id, jobs)
    assert ok is True

    is_baseline = await db_session.scalar(text("SELECT is_baseline FROM crawl_runs WHERE id = :id"), {"id": run_id})
    offers_count = await db_session.scalar(text("SELECT COUNT(*) FROM job_offers"))
    appeared_count = await db_session.scalar(text("SELECT COUNT(*) FROM offer_events WHERE event_type = 'APPEARED'"))
    llm_tasks = await db_session.scalar(text("SELECT COUNT(*) FROM task_queue WHERE task_type = 'ENRICH_JOB_LLM'"))
    alert_tasks = await db_session.scalar(text("SELECT COUNT(*) FROM task_queue WHERE task_type = 'MATCH_WATCHLIST_ALERTS'"))

    assert is_baseline is True
    assert offers_count == 6
    assert appeared_count == 6
    assert llm_tasks == 5
    assert alert_tasks == 0


@pytest.mark.asyncio
async def test_reconcile_idempotent_enqueue_prevents_duplicates(db_session):
    """Vérifie qu'un 2e crawl ne crée pas de doublons ENRICH_JOB_LLM pour les mêmes offres."""
    source_id = await _seed_company_source(db_session)
    jobs = [_make_job("req_1"), _make_job("req_2")]

    run1 = await _create_success_run(db_session, source_id, 2)
    assert await reconcile_crawl_run(db_session, run1, source_id, jobs) is True

    # 2e run avec les 2 mêmes offres + 1 nouvelle offre
    run2 = await _create_success_run(db_session, source_id, 3)
    assert await reconcile_crawl_run(db_session, run2, source_id, [*jobs, _make_job("req_3")]) is True

    llm_tasks = await db_session.scalar(text("SELECT COUNT(*) FROM task_queue WHERE task_type = 'ENRICH_JOB_LLM'"))
    alert_tasks = await db_session.scalar(text("SELECT COUNT(*) FROM task_queue WHERE task_type = 'MATCH_WATCHLIST_ALERTS'"))

    assert llm_tasks == 3  # 2 du run1 + 1 seule nouvelle du run2
    assert alert_tasks == 1  # Seule req_3 est apparue sur le run non-baseline


@pytest.mark.asyncio
async def test_reconcile_anomaly_guardrail_and_recovery(db_session):
    """Vérifie le blocage ANOMALY (> 50% de chute, plancher 15) puis restauration HEALTHY."""
    source_id = await _seed_company_source(db_session)
    jobs_20 = [_make_job(f"req_{i}") for i in range(20)]

    run1 = await _create_success_run(db_session, source_id, 20)
    assert await reconcile_crawl_run(db_session, run1, source_id, jobs_20) is True

    # Chute brutale à 4 offres (< 50% de 20)
    run2 = await _create_success_run(db_session, source_id, 4)
    ok_anomaly = await reconcile_crawl_run(db_session, run2, source_id, jobs_20[:4])
    assert ok_anomaly is False

    run2_status = await db_session.scalar(text("SELECT status FROM crawl_runs WHERE id = :id"), {"id": run2})
    source_health = await db_session.scalar(text("SELECT health_status FROM company_sources WHERE id = :id"), {"id": source_id})
    absent_max = await db_session.scalar(text("SELECT MAX(consecutive_absent_count) FROM job_offers"))

    assert run2_status == "ANOMALY"
    assert source_health == "DEGRADED"
    assert absent_max == 0  # Les offres existantes n'ont pas été altérées

    # Retour à la normale -> restauration automatique HEALTHY
    run3 = await _create_success_run(db_session, source_id, 20)
    assert await reconcile_crawl_run(db_session, run3, source_id, jobs_20) is True
    source_health_after = await db_session.scalar(text("SELECT health_status FROM company_sources WHERE id = :id"), {"id": source_id})
    assert source_health_after == "HEALTHY"


@pytest.mark.asyncio
async def test_reconcile_closure_requires_3_absences_and_72h_and_reopens(db_session):
    """Vérifie la règle stricte (3 absences ET > 72h), closed_at = last_seen_at, et REOPENED."""
    source_id = await _seed_company_source(db_session)
    run1 = await _create_success_run(db_session, source_id, 3)
    await reconcile_crawl_run(
        db_session,
        run1,
        source_id,
        [_make_job("keep"), _make_job("old_absent"), _make_job("recent_absent")],
    )

    now = datetime.now(timezone.utc)
    old_last_seen = now - timedelta(hours=80)
    recent_last_seen = now - timedelta(hours=10)

    # On simule 2 absences déjà comptées : old_absent (> 72h) vs recent_absent (< 72h)
    await db_session.execute(
        text("""
            UPDATE job_offers
            SET consecutive_absent_count = 2, last_seen_at = :ts
            WHERE ats_requisition_id = 'old_absent'
        """),
        {"ts": old_last_seen},
    )
    await db_session.execute(
        text("""
            UPDATE job_offers
            SET consecutive_absent_count = 2, last_seen_at = :ts
            WHERE ats_requisition_id = 'recent_absent'
        """),
        {"ts": recent_last_seen},
    )
    await db_session.commit()

    # Run 2 : seule 'keep' est présente -> les deux autres passent à 3 absences
    run2 = await _create_success_run(db_session, source_id, 1)
    assert await reconcile_crawl_run(db_session, run2, source_id, [_make_job("keep")]) is True

    old_closed_at = await db_session.scalar(text("SELECT closed_at FROM job_offers WHERE ats_requisition_id = 'old_absent'"))
    recent_closed_at = await db_session.scalar(text("SELECT closed_at FROM job_offers WHERE ats_requisition_id = 'recent_absent'"))
    closed_events = await db_session.scalar(text("SELECT COUNT(*) FROM offer_events WHERE event_type = 'CLOSED'"))

    assert old_closed_at is not None
    assert abs((old_closed_at - old_last_seen).total_seconds()) < 1
    assert recent_closed_at is None  # Protégée par la règle des 72h
    assert closed_events == 1

    # Run 3 : 'old_absent' réapparaît -> réouverture automatique + REOPENED
    run3 = await _create_success_run(db_session, source_id, 2)
    assert await reconcile_crawl_run(db_session, run3, source_id, [_make_job("keep"), _make_job("old_absent")]) is True

    reopened_row = (
        await db_session.execute(
            text("SELECT closed_at, consecutive_absent_count FROM job_offers WHERE ats_requisition_id = 'old_absent'")
        )
    ).fetchone()
    reopened_events = await db_session.scalar(text("SELECT COUNT(*) FROM offer_events WHERE event_type = 'REOPENED'"))

    assert reopened_row == (None, 0)
    assert reopened_events == 1


@pytest.mark.asyncio
async def test_persist_job_skills_unnest_idempotent(db_session):
    """Vérifie l'insertion en masse UNNEST et la déduplication des compétences."""
    source_id = await _seed_company_source(db_session)
    run1 = await _create_success_run(db_session, source_id, 1)
    await reconcile_crawl_run(db_session, run1, source_id, [_make_job("req_skill")])
    job_id = await db_session.scalar(text("SELECT id FROM job_offers WHERE ats_requisition_id = 'req_skill'"))

    ext1 = LLMExtractionResult(
        normalized_role="Backend Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.MID,
        skills=["Python", " Python ", "PostgreSQL", ""],
        summary="Build services.",
    )
    ext2 = LLMExtractionResult(
        normalized_role="Backend Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.MID,
        skills=["PostgreSQL", "Docker"],
        summary="Build services.",
    )

    await persist_job_skills(db_session, job_id, ext1)
    await persist_job_skills(db_session, job_id, ext2)
    await db_session.commit()

    skills_count = await db_session.scalar(text("SELECT COUNT(*) FROM skills"))
    links_count = await db_session.scalar(text("SELECT COUNT(*) FROM job_skills WHERE job_offer_id = :id"), {"id": job_id})

    assert skills_count == 3  # Python, PostgreSQL, Docker
    assert links_count == 3
