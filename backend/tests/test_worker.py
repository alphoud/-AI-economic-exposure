from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
import pytest
from sqlalchemy import text

from app.batch.worker import process_enrichment_queue
from app.models.company import Company, CompanySource
from app.models.crawl_run import CrawlRun
from app.models.job_offer import JobOffer
from app.schemas.extractor import ContractTypeEnum, ExperienceLevelEnum, LLMExtractionResult


async def _seed_offer_with_task(db_session, llm_json: dict | None = None, attempts: int = 0) -> tuple[int, int]:
    """Crée une offre et une tâche ENRICH_JOB_LLM associée dans job_market_test."""
    now = datetime.now(timezone.utc)
    company = Company(name="WorkerCorp", sector="Tech")
    db_session.add(company)
    await db_session.flush()

    source = CompanySource(
        company_id=company.id,
        ats_type="GREENHOUSE",
        tenant_identifier="workercorp",
        api_base_url="https://boards-api.greenhouse.io",
        country_code="FR",
    )
    db_session.add(source)
    await db_session.flush()

    run = CrawlRun(
        company_source_id=source.id,
        status="SUCCESS",
        offers_found_count=1,
        started_at=now,
        finished_at=now,
    )
    db_session.add(run)
    await db_session.flush()

    offer = JobOffer(
        company_source_id=source.id,
        ats_requisition_id="w_req_1",
        title="Data Engineer",
        source_url="https://boards.greenhouse.io/test/jobs/w_req_1",
        text_sha256="a" * 64,
        llm_output_json=llm_json,
        first_seen_at=now,
        last_seen_at=now,
        first_seen_run_id=run.id,
    )
    db_session.add(offer)
    await db_session.flush()

    task_res = await db_session.execute(
        text("""
            INSERT INTO task_queue (task_type, payload, status, attempts, run_at)
            VALUES (
                'ENRICH_JOB_LLM',
                jsonb_build_object(
                    'job_offer_id', CAST(:job_id AS BIGINT),
                    'title', 'Data Engineer',
                    'text_content', 'Proprietary job description with Python and PostgreSQL.'
                ),
                'PENDING',
                :attempts,
                CURRENT_TIMESTAMP - INTERVAL '1 second'
            )
            RETURNING id;
        """),
        {"job_id": offer.id, "attempts": attempts},
    )
    task_id = task_res.scalar_one()
    await db_session.commit()
    return offer.id, task_id


@pytest.mark.asyncio
async def test_worker_enriches_persists_skills_and_purges_payload(db_session, test_session_factory, monkeypatch):
    """Vérifie le succès complet du worker : enrichissement, skills 3NF et purge du texte brut."""
    job_id, task_id = await _seed_offer_with_task(db_session)

    fake_result = LLMExtractionResult(
        normalized_role="Data Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.MID,
        skills=["Python", "PostgreSQL"],
        summary="Build reliable data pipelines.",
    )
    fake_extractor = MagicMock()
    fake_extractor.extract_metadata = AsyncMock(return_value=fake_result)

    monkeypatch.setattr("app.batch.worker.AsyncSessionLocal", test_session_factory)
    monkeypatch.setattr("app.batch.worker.JobExtractor", lambda: fake_extractor)

    processed = await process_enrichment_queue(batch_size=5)
    assert processed == 1

    offer_row = (
        await db_session.execute(
            text("SELECT normalized_role, experience_level, contract_type, llm_output_json FROM job_offers WHERE id = :id"),
            {"id": job_id},
        )
    ).fetchone()
    assert offer_row[0] == "Data Engineer"
    assert offer_row[1] == "MID"
    assert offer_row[2] == "FULL_TIME"
    assert offer_row[3]["normalized_role"] == "Data Engineer"

    skills_count = await db_session.scalar(
        text("SELECT COUNT(*) FROM job_skills WHERE job_offer_id = :id"),
        {"id": job_id},
    )
    assert skills_count == 2

    task_row = (
        await db_session.execute(
            text("SELECT status, payload FROM task_queue WHERE id = :id"),
            {"id": task_id},
        )
    ).fetchone()
    assert task_row[0] == "COMPLETED"
    assert "text_content" not in task_row[1]
    assert task_row[1] == {"job_offer_id": job_id}


@pytest.mark.asyncio
async def test_worker_skips_already_enriched_offer_without_calling_llm(db_session, test_session_factory, monkeypatch):
    """Vérifie que si l'offre a déjà llm_output_json, Gemini n'est pas appelé et la tâche est purgée."""
    job_id, task_id = await _seed_offer_with_task(db_session, llm_json={"normalized_role": "Existing"})

    fake_extractor = MagicMock()
    fake_extractor.extract_metadata = AsyncMock()

    monkeypatch.setattr("app.batch.worker.AsyncSessionLocal", test_session_factory)
    monkeypatch.setattr("app.batch.worker.JobExtractor", lambda: fake_extractor)

    processed = await process_enrichment_queue(batch_size=5)
    assert processed == 1
    fake_extractor.extract_metadata.assert_not_awaited()

    task_row = (
        await db_session.execute(
            text("SELECT status, payload FROM task_queue WHERE id = :id"),
            {"id": task_id},
        )
    ).fetchone()
    assert task_row[0] == "COMPLETED"
    assert "text_content" not in task_row[1]


@pytest.mark.asyncio
async def test_worker_transient_503_backoff_and_permanent_failure_purge(db_session, test_session_factory, monkeypatch):
    """Vérifie le backoff exponentiel sur erreur 503 puis la purge finale à MAX_ATTEMPTS=3."""
    _, task_id = await _seed_offer_with_task(db_session, attempts=0)

    fake_extractor = MagicMock()
    fake_extractor.extract_metadata = AsyncMock(side_effect=RuntimeError("503 UNAVAILABLE"))

    monkeypatch.setattr("app.batch.worker.AsyncSessionLocal", test_session_factory)
    monkeypatch.setattr("app.batch.worker.JobExtractor", lambda: fake_extractor)

    # 1er échec -> replanification PENDING avec attempts=1 et run_at dans le futur
    await process_enrichment_queue(batch_size=5)
    row1 = (
        await db_session.execute(
            text("SELECT status, attempts, run_at > CURRENT_TIMESTAMP, error_message, payload FROM task_queue WHERE id = :id"),
            {"id": task_id},
        )
    ).fetchone()
    assert row1[0] == "PENDING"
    assert row1[1] == 1
    assert row1[2] is True
    assert "503 UNAVAILABLE" in row1[3]
    assert "text_content" in row1[4]

    # Simule la 3e et dernière tentative échue (attempts=2 -> 3)
    await db_session.execute(
        text("UPDATE task_queue SET attempts = 2, run_at = CURRENT_TIMESTAMP - INTERVAL '1 second' WHERE id = :id"),
        {"id": task_id},
    )
    await db_session.commit()

    await process_enrichment_queue(batch_size=5)
    row3 = (
        await db_session.execute(
            text("SELECT status, attempts, payload FROM task_queue WHERE id = :id"),
            {"id": task_id},
        )
    ).fetchone()
    assert row3[0] == "FAILED"
    assert row3[1] == 3
    assert "text_content" not in row3[2]
