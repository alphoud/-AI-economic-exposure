import asyncio
import html
import logging
import re
import time

from google import genai
from google.genai import types
from mistralai.client import Mistral

from app.core.config import settings
from app.schemas.extractor import ExtractionTelemetry, LLMExtractionResult

logger = logging.getLogger(__name__)

# Instructions système calibrées (Anthropic Economic Index / task-bottleneck decomposition)
SYSTEM_INSTRUCTION = """
You are an expert labor market economist and structured recruitment extraction engine.
Analyze the raw job posting and produce a strict JSON object adhering to the schema.

Extraction Rules:
1. normalized_role: Clean canonical job title without marketing buzzwords, seniority prefixes, or locations (e.g., 'Backend Software Engineer', 'Enterprise Account Executive', 'Security Compliance Counsel').
2. contract_type: Map French 'Stage' to 'INTERNSHIP', 'Alternance'/'Apprentissage' to 'APPRENTICESHIP', 'CDI' to 'FULL_TIME', 'CDD' to 'FIXED_TERM'.
3. experience_level: Required seniority. Internships and apprenticeships MUST be 'JUNIOR'.
4. skills: Extract ONLY explicit technical tools, languages, frameworks, certifications, or concrete methods actually mentioned in the job title or description. NEVER infer unmentioned skills.
5. summary: 1-2 neutral sentences summarizing the mission in the original language. NEVER copy sentences verbatim from the posting.
6. tasks: Decompose the job into 3 to 6 distinct atomic responsibilities explicitly grounded in the posting.
   For each task, classify it using this strict economic exposure rubric:
   - AUTOMATION (exposure_score 0.66 - 1.00, bottleneck_category = NONE):
     Task largely executable end-to-end by current LLMs/coding/workflow agents with minimal human intervention (e.g., boilerplate code, routine reporting, data cleaning, standard SQL/ticket triage, drafting standard docs).
   - AUGMENTATION (exposure_score 0.31 - 0.65):
     Task significantly accelerated by AI copilots, yet requires human framing, review, or domain judgment (e.g., complex distributed system design, threat modeling, code review, experimental design).
   - HUMAN_BOTTLENECK (exposure_score 0.00 - 0.30, bottleneck_category != NONE):
     Task blocked from full automation by irreducible human bottlenecks:
     * ACCOUNTABILITY_COMPLIANCE: legal/regulatory sign-off, fiduciary or security liability.
     * STAKEHOLDER_NEGOTIATION: enterprise deal negotiation, C-suite persuasion, people management, hiring decisions.
     * AMBIGUOUS_JUDGMENT: frontier research direction, crisis/incident command, cross-org political trade-offs.
     * PHYSICAL_OR_CLASSIFIED: physical hardware/datacenter work, on-site lab, air-gapped or regulated physical access.
   - evidence_keywords: 2-4 short keywords (1-3 words each) from the posting anchoring the task. Never copy full clauses.
"""


def _clean_job_html(raw_text: str) -> str:
    """
    Décode les entités HTML et retire les balises de mise en page sans tronquer le texte.
    Préserve la structure par sauts de ligne et ignore les '<' non-HTML (ex: '< 3 ans').
    """
    unescaped = html.unescape(raw_text)
    with_breaks = re.sub(
        r"</?(?:p|div|li|br|h[1-6]|tr)[^>]*>",
        "\n",
        unescaped,
        flags=re.IGNORECASE,
    )
    no_tags = re.sub(r"</?[a-zA-Z!][^>]*>", " ", with_breaks)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in no_tags.splitlines()]
    return "\n".join(line for line in lines if line)


class JobExtractor:
    """
    Extracteur d'entités & d'exposition économique multi-provider (Mistral AI / Google Gemini)
    avec Structured Outputs Pydantic v2 et télémétrie latence/tokens.
    """

    def __init__(self, provider: str | None = None, model: str | None = None):
        self.provider = provider or settings.resolve_provider()

        self.mistral_client: Mistral | None = None
        self.gemini_client: genai.Client | None = None

        if self.provider == "mistral":
            if not settings.MISTRAL_API_KEY:
                raise ValueError("MISTRAL_API_KEY n'est pas configurée dans le fichier .env.")
            self.mistral_client = Mistral(api_key=settings.MISTRAL_API_KEY.get_secret_value())
            self.model = model or settings.MISTRAL_PRIMARY_MODEL
        elif self.provider == "gemini":
            if not settings.GEMINI_API_KEY:
                raise ValueError("GEMINI_API_KEY n'est pas configurée dans le fichier .env.")
            self.gemini_client = genai.Client(api_key=settings.GEMINI_API_KEY.get_secret_value())
            self.model = model or settings.GEMINI_MODEL
        else:
            raise ValueError(f"Provider LLM non supporté: {self.provider}")

    async def extract_with_telemetry(
        self, title: str, text_content: str
    ) -> tuple[LLMExtractionResult, ExtractionTelemetry]:
        """Exécute l'extraction structurée et retourne (résultat, télémétrie)."""
        cleaned_text = _clean_job_html(text_content)[:12000]
        prompt = f"Job Title: {title}\n\nJob Description:\n{cleaned_text}"
        t0 = time.perf_counter()

        try:
            if self.provider == "mistral":
                assert self.mistral_client is not None
                mistral_response = await asyncio.wait_for(
                    self.mistral_client.chat.parse_async(
                        model=self.model,
                        messages=[
                            {"role": "system", "content": SYSTEM_INSTRUCTION},
                            {"role": "user", "content": prompt},
                        ],
                        response_format=LLMExtractionResult,
                        temperature=0.0,
                    ),
                    timeout=30.0,
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                choices = mistral_response.choices or []
                message = choices[0].message if choices else None
                parsed = message.parsed if message is not None else None
                if parsed is None:
                    raw_content = message.content if message is not None else ""
                    parsed = LLMExtractionResult.model_validate_json(str(raw_content))
                usage = getattr(mistral_response, "usage", None)
                telemetry = ExtractionTelemetry(
                    provider="mistral",
                    model=self.model,
                    latency_ms=latency_ms,
                    prompt_tokens=getattr(usage, "prompt_tokens", None),
                    completion_tokens=getattr(usage, "completion_tokens", None),
                )
                return parsed, telemetry

            # Provider Google Gemini
            assert self.gemini_client is not None
            config = types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=LLMExtractionResult,
            )
            gemini_response = await asyncio.wait_for(
                self.gemini_client.aio.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=config,
                ),
                timeout=30.0,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            parsed = LLMExtractionResult.model_validate_json(gemini_response.text or "")
            usage_meta = getattr(gemini_response, "usage_metadata", None)
            telemetry = ExtractionTelemetry(
                provider="gemini",
                model=self.model,
                latency_ms=latency_ms,
                prompt_tokens=getattr(usage_meta, "prompt_token_count", None),
                completion_tokens=getattr(usage_meta, "candidates_token_count", None),
            )
            return parsed, telemetry

        except Exception as e:
            logger.error(f"Erreur lors de l'extraction LLM ({self.provider}/{self.model}) pour '{title}': {e}")
            raise

    async def extract_metadata(self, title: str, text_content: str) -> LLMExtractionResult:
        """Interface rétrocompatible retournant directement LLMExtractionResult."""
        result, _ = await self.extract_with_telemetry(title=title, text_content=text_content)
        return result
