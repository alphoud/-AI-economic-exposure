from datetime import datetime, timedelta, timezone
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_db
from app.api.main import app
from app.models.company import Company, CompanySource
from app.models.crawl_run import CrawlRun
from app.models.job_offer import JobOffer


@pytest.mark.asyncio
async def test_health_check():
    """Vérifie que la route /health répond 200 et HEALTHY."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "HEALTHY", "service": "api"}


@pytest.mark.asyncio
async def test_get_jobs_endpoint_filters_and_excludes_closed(db_session, test_session_factory):
    """
    Vérifie sur la base de test isolée :
    - La structure paginée de GET /api/v1/jobs
    - L'exclusion automatique des offres closes (closed_at IS NOT NULL)
    - Le filtrage par location et workplace_type
    """
    now = datetime.now(timezone.utc)
    company = Company(name="ApiCorp", sector="Tech")
    db_session.add(company)
    await db_session.flush()

    source = CompanySource(
        company_id=company.id,
        ats_type="GREENHOUSE",
        tenant_identifier="apicorp",
        api_base_url="https://boards-api.greenhouse.io",
        country_code="FR",
    )
    db_session.add(source)
    await db_session.flush()

    run = CrawlRun(company_source_id=source.id, status="SUCCESS", offers_found_count=3, started_at=now, finished_at=now)
    db_session.add(run)
    await db_session.flush()

    db_session.add_all([
        JobOffer(
            company_source_id=source.id,
            ats_requisition_id="api_1",
            title="Backend Python",
            location="Paris, France",
            workplace_type="Hybrid",
            job_category="Engineering",
            source_url="https://example.com/1",
            text_sha256="1" * 64,
            llm_output_json={"normalized_role": "Backend Engineer"},
            first_seen_at=now,
            last_seen_at=now,
            first_seen_run_id=run.id,
        ),
        JobOffer(
            company_source_id=source.id,
            ats_requisition_id="api_2",
            title="Sales Lead",
            location="Lyon, France",
            workplace_type="Remote",
            job_category="Sales",
            source_url="https://example.com/2",
            text_sha256="2" * 64,
            first_seen_at=now,
            last_seen_at=now - timedelta(minutes=5),
            first_seen_run_id=run.id,
        ),
        JobOffer(
            company_source_id=source.id,
            ats_requisition_id="api_closed",
            title="Closed Offer",
            location="Paris, France",
            workplace_type="Hybrid",
            source_url="https://example.com/closed",
            text_sha256="3" * 64,
            first_seen_at=now - timedelta(days=5),
            last_seen_at=now - timedelta(days=4),
            closed_at=now - timedelta(days=4),
            first_seen_run_id=run.id,
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res_all = await client.get("/api/v1/jobs?limit=5")
            res_filtered = await client.get("/api/v1/jobs?location=Paris&workplace_type=Hybrid")
    finally:
        app.dependency_overrides.clear()

    assert res_all.status_code == 200
    data_all = res_all.json()
    assert data_all["total"] == 2
    assert data_all["limit"] == 5
    assert data_all["offset"] == 0
    assert [item["ats_requisition_id"] for item in data_all["items"]] == ["api_1", "api_2"]

    assert res_filtered.status_code == 200
    data_filtered = res_filtered.json()
    assert data_filtered["total"] == 1
    assert data_filtered["items"][0]["ats_requisition_id"] == "api_1"
