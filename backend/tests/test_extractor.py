from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from pydantic import SecretStr

from app.batch.extractor import JobExtractor, _clean_job_html
from app.core.config import settings
from app.schemas.extractor import ContractTypeEnum, ExperienceLevelEnum, LLMExtractionResult


def test_clean_job_html_unescapes_and_preserves_math():
    """
    Vérifie que le nettoyage HTML :
    - Décode les entités (&lt;, &quot;, &amp;)
    - Supprime les balises de mise en page sans tronquer le texte
    - Préserve les signes '<' mathématiques (ex: '< 3 ans')
    """
    raw = (
        "&lt;div class=&quot;content-intro&quot;&gt;"
        "&lt;h3&gt;Mission&lt;/h3&gt;"
        "&lt;p&gt;Python &amp; PostgreSQL, exp &lt; 3 ans et C++ &lt; 20.&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;&lt;span style=&quot;font-weight:400;&quot;&gt;FastAPI&lt;/span&gt;&lt;/li&gt;&lt;/ul&gt;"
        "&lt;/div&gt;"
    )
    cleaned = _clean_job_html(raw)

    assert "<div" not in cleaned
    assert "<span" not in cleaned
    assert "&lt;" not in cleaned
    assert "&quot;" not in cleaned
    assert "Mission" in cleaned
    assert "Python & PostgreSQL, exp < 3 ans et C++ < 20." in cleaned
    assert "FastAPI" in cleaned


@pytest.mark.asyncio
async def test_job_extractor_structured_output_success(monkeypatch):
    """Vérifie l'appel async Gemini mocké et la validation Pydantic v2."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", SecretStr("fake-api-key"))

    expected_json = LLMExtractionResult(
        normalized_role="Python Developer",
        contract_type=ContractTypeEnum.INTERNSHIP,
        experience_level=ExperienceLevelEnum.JUNIOR,
        skills=["Python", "FastAPI", "PostgreSQL"],
        summary="Develop backend data pipelines.",
    ).model_dump_json()

    mock_generate = AsyncMock(return_value=SimpleNamespace(text=expected_json))
    mock_client = MagicMock()
    mock_client.aio.models.generate_content = mock_generate

    with patch("app.batch.extractor.genai.Client", return_value=mock_client):
        extractor = JobExtractor()
        res = await extractor.extract_metadata(
            title="Stage Dev Python",
            text_content="&lt;p&gt;Stage 6 mois Python &amp; FastAPI&lt;/p&gt;",
        )

    assert isinstance(res, LLMExtractionResult)
    assert res.normalized_role == "Python Developer"
    assert res.contract_type == ContractTypeEnum.INTERNSHIP
    assert res.experience_level == ExperienceLevelEnum.JUNIOR
    assert res.skills == ["Python", "FastAPI", "PostgreSQL"]

    # Vérifie que le HTML a bien été nettoyé avant envoi au LLM
    sent_prompt = mock_generate.call_args.kwargs["contents"]
    assert "<p>" not in sent_prompt
    assert "Stage 6 mois Python & FastAPI" in sent_prompt


@pytest.mark.asyncio
async def test_job_extractor_propagates_api_error(monkeypatch):
    """Vérifie qu'une erreur réseau/API (ex: 503) remonte bien pour gestion par le worker."""
    monkeypatch.setattr(settings, "GEMINI_API_KEY", SecretStr("fake-api-key"))

    mock_client = MagicMock()
    mock_client.aio.models.generate_content = AsyncMock(side_effect=RuntimeError("503 UNAVAILABLE"))

    with patch("app.batch.extractor.genai.Client", return_value=mock_client):
        extractor = JobExtractor()
        with pytest.raises(RuntimeError, match="503 UNAVAILABLE"):
            await extractor.extract_metadata(title="Backend Engineer", text_content="Python")


@pytest.mark.asyncio
async def test_job_extractor_mistral_provider_success(monkeypatch):
    """Vérifie l'appel async Mistral AI (chat.parse_async) et la télémétrie."""
    monkeypatch.setattr(settings, "MISTRAL_API_KEY", SecretStr("fake-mistral-key"))
    monkeypatch.setattr(settings, "LLM_PROVIDER", "mistral")

    expected = LLMExtractionResult(
        normalized_role="ML Infrastructure Engineer",
        contract_type=ContractTypeEnum.FULL_TIME,
        experience_level=ExperienceLevelEnum.SENIOR,
        skills=["Python", "Kubernetes", "CUDA"],
        summary="Scale distributed GPU inference clusters.",
    )
    fake_response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(parsed=expected, content=expected.model_dump_json()))],
        usage=SimpleNamespace(prompt_tokens=410, completion_tokens=155),
    )
    mock_client = MagicMock()
    mock_client.chat.parse_async = AsyncMock(return_value=fake_response)

    with patch("app.batch.extractor.Mistral", return_value=mock_client):
        extractor = JobExtractor()
        res, telemetry = await extractor.extract_with_telemetry(
            title="Senior ML Infra Engineer",
            text_content="<p>Scale Python, Kubernetes and CUDA inference clusters.</p>",
        )

    assert res.normalized_role == "ML Infrastructure Engineer"
    assert telemetry.provider == "mistral"
    assert telemetry.prompt_tokens == 410
    assert telemetry.completion_tokens == 155
