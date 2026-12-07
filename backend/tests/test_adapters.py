import pytest
import httpx
from unittest.mock import patch
from app.batch.adapters.greenhouse import GreenhouseAdapter


@pytest.mark.asyncio
async def test_greenhouse_adapter_parsing(mock_greenhouse_payload):
    """
    Vérifie que l'adaptateur Greenhouse extrait correctement :
    - Le titre et l'ID
    - Le workplace_type (Hybrid/Remote)
    - La localisation physique réelle depuis offices
    - La catégorie métier depuis departments
    - La date de publication
    - Le hash SHA-256 du texte
    """
    adapter = GreenhouseAdapter()

    # On crée une VRAIE réponse httpx en mémoire vive avec notre faux payload JSON
    mock_response = httpx.Response(
        status_code=200,
        json=mock_greenhouse_payload,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/test_company/jobs?content=true")
    )

    # On intercepte uniquement l'appel réseau client.get pour renvoyer notre réponse
    with patch("httpx.AsyncClient.get", return_value=mock_response):
        jobs = await adapter.fetch_all_jobs(tenant="test_company", base_url="https://boards-api.greenhouse.io")

    assert len(jobs) == 2

    # Vérification de la première offre (Hybrid + Paris + Engineering)
    job1 = jobs[0]
    assert job1.requisition_id == "999001"
    assert job1.title == "Backend Python Engineer"
    assert job1.workplace_type == "Hybrid"
    assert job1.location == "Paris, France"
    assert job1.job_category == "Engineering"
    assert str(job1.published_at) == "2026-03-15"
    assert len(job1.text_sha256) == 64  # Empreinte SHA-256 de 64 caractères hexadécimaux

    # Vérification de la seconde offre (Remote sans bureau + Sales)
    job2 = jobs[1]
    assert job2.requisition_id == "999002"
    assert job2.title == "Account Executive"
    assert job2.workplace_type == "Remote"
    assert job2.location is None
    assert job2.job_category == "Sales"


@pytest.mark.asyncio
async def test_greenhouse_adapter_edge_cases():
    """
    Vérifie les cas limites :
    - 'On-site' reconnu dans workplace_type
    - Localisation physique directe quand offices est vide sans mot-clé workplace
    - Date invalide ignorée proprement (published_at = None)
    """
    payload = {
        "jobs": [
            {
                "id": 888001,
                "title": "  Site Reliability Engineer  ",
                "location": {"name": "New York, NY"},
                "offices": [],
                "departments": [],
                "first_published": "not-a-date",
                "absolute_url": "https://boards.greenhouse.io/test/jobs/888001",
                "content": "<p>Kubernetes   and   Go</p>",
            },
            {
                "id": 888002,
                "title": "Security Analyst",
                "location": {"name": "On-site"},
                "offices": [{"name": "Lyon"}, {"name": ""}, {"name": "Paris"}],
                "departments": [{"name": "Security"}],
                "first_published": None,
                "absolute_url": "https://boards.greenhouse.io/test/jobs/888002",
                "content": "SOC & SIEM",
            },
        ]
    }
    adapter = GreenhouseAdapter()
    mock_response = httpx.Response(
        status_code=200,
        json=payload,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/test_company/jobs?content=true"),
    )

    with patch("httpx.AsyncClient.get", return_value=mock_response):
        jobs = await adapter.fetch_all_jobs(tenant="test_company", base_url="https://boards-api.greenhouse.io")

    assert len(jobs) == 2
    assert jobs[0].title == "Site Reliability Engineer"
    assert jobs[0].workplace_type is None
    assert jobs[0].location == "New York, NY"
    assert jobs[0].job_category is None
    assert jobs[0].published_at is None
    assert len(jobs[0].text_sha256) == 64

    assert jobs[1].workplace_type == "On-site"
    assert jobs[1].location == "Lyon, Paris"
    assert jobs[1].job_category == "Security"