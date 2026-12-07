import asyncio
import hashlib
import logging
import re
import time

from google import genai
from google.genai import types
from mistralai.client import Mistral

from app.batch.extractor import _clean_job_html
from app.core.config import settings
from app.schemas.extractor import (
    AutomationModeEnum,
    BottleneckCategoryEnum,
    ContractTypeEnum,
    ExperienceLevelEnum,
    ExtractionTelemetry,
    LLMExtractionResult,
)
from app.schemas.oversight import (
    AuditFlag,
    AuditSeverityEnum,
    Layer1AuditResult,
    Layer2AuditResult,
    Layer2LLMVerdict,
    OversightReport,
    OversightVerdictEnum,
)

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9\+\#\.\-/]+")

# Synonymes techniques courants pour éviter les faux positifs d'ancrage lexical
_SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "postgresql": ("postgres", "psql", "pg"),
    "kubernetes": ("k8s",),
    "javascript": ("js", "ecmascript"),
    "typescript": ("ts",),
    "golang": ("go",),
    "go": ("golang",),
    "amazon web services": ("aws",),
    "aws": ("amazon web services",),
    "google cloud platform": ("gcp", "google cloud"),
    "gcp": ("google cloud", "google cloud platform"),
    "continuous integration": ("ci/cd", "ci"),
    "ci/cd": ("continuous integration", "continuous deployment"),
    "machine learning": ("ml",),
    "artificial intelligence": ("ai",),
    "react.js": ("react", "reactjs"),
    "reactjs": ("react", "react.js"),
    "node.js": ("nodejs", "node"),
    "nodejs": ("node.js", "node"),
    "next.js": ("nextjs",),
    "nextjs": ("next.js",),
    "python": ("py", "python3"),
}

MONITOR_SYSTEM_INSTRUCTION = """
You are an independent Layer-2 AI Oversight Auditor (OpenAI/DeepMind Layered Oversight paradigm).
Your sole mission is to critically audit a candidate JSON extraction produced by a primary agent against the original cleaned job posting.

Be strict, skeptical, and evidence-based:
1. Hallucinated skills: Check every skill in candidate.skills. If a skill is NOT explicitly supported by the job title or description, list it in hallucinated_skills.
2. Contract & seniority integrity: Verify contract_type and experience_level match the posting (internships/apprenticeships must be JUNIOR).
3. Task-level AI exposure calibration:
   - AUTOMATION (0.66 - 1.00, bottleneck_category = NONE): truly automatable end-to-end by current agents.
   - AUGMENTATION (0.31 - 0.65): AI-assisted with human framing/verification.
   - HUMAN_BOTTLENECK (0.00 - 0.30, bottleneck_category != NONE): irreducible human accountability, high-stakes negotiation, ambiguous leadership/research, or physical/classified access.
   Detect systematic overestimation (e.g., marking legal sign-off or enterprise sales negotiation as AUTOMATION) or underestimation (e.g., marking boilerplate SQL/ETL reporting as HUMAN_BOTTLENECK).
4. Anti-verbatim IP compliance: Verify summary and rationales are original paraphrases, never copied paragraphs.
5. Decision:
   - Return verdict='PASS' if candidate is accurate, grounded, and calibrated (corrected_extraction=null).
   - Return verdict='REVISED' AND populate corrected_extraction with a clean repaired JSON if there are ungrounded skills, seniority mismatches, verbatim leaks, or miscalibrated task exposure scores.
   - Return verdict='FLAGGED' if minor ambiguity exists without clear correction.
   - Return verdict='REJECTED' only if the extraction is largely fabricated or off-topic.
"""


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _is_skill_grounded(skill: str, haystack_lower: str, haystack_tokens: set[str]) -> bool:
    """Vérifie si une compétence extraite est réellement ancrée dans l'offre."""
    s = _normalize_for_match(skill)
    if not s:
        return False

    candidates = [s, *_SKILL_ALIASES.get(s, ())]
    for cand in candidates:
        # Pour les tokens courts (<= 2 caractères ex: "go", "c", "r", "ai"), exiger une correspondance de mot exact
        if len(cand) <= 2:
            if cand in haystack_tokens:
                return True
        else:
            if cand in haystack_lower:
                return True
            # Fallback multi-mots : si tous les mots significatifs apparaissent dans le texte
            parts = [p for p in _WORD_RE.findall(cand) if len(p) > 2]
            if len(parts) >= 2 and all(p in haystack_tokens for p in parts):
                return True
    return False


def _max_verbatim_ngram_overlap(candidate_texts: list[str], source_text: str, min_n: int = 8) -> int:
    """Calcule la plus longue séquence contiguë de mots copiés mot-à-mot depuis le texte source."""
    source_words = _WORD_RE.findall(source_text.lower())
    if len(source_words) < min_n:
        return 0

    # Indexe toutes les sous-séquences de taille min_n du texte source
    source_ngrams: dict[tuple[str, ...], list[int]] = {}
    for idx in range(len(source_words) - min_n + 1):
        gram = tuple(source_words[idx : idx + min_n])
        source_ngrams.setdefault(gram, []).append(idx)

    max_len = 0
    for text in candidate_texts:
        cand_words = _WORD_RE.findall(text.lower())
        if len(cand_words) < min_n:
            continue
        for c_idx in range(len(cand_words) - min_n + 1):
            gram = tuple(cand_words[c_idx : c_idx + min_n])
            positions = source_ngrams.get(gram)
            if not positions:
                continue
            for s_idx in positions:
                span = min_n
                while (
                    c_idx + span < len(cand_words)
                    and s_idx + span < len(source_words)
                    and cand_words[c_idx + span] == source_words[s_idx + span]
                ):
                    span += 1
                max_len = max(max_len, span)
    return max_len


def run_layer1_audit(
    title: str,
    cleaned_text: str,
    extraction: LLMExtractionResult,
) -> Layer1AuditResult:
    """
    Couche 1 (déterministe, 0 coût LLM) :
    Audite l'ancrage lexical des compétences, la cohérence métier, la calibration
    des bornes de la rubrique d'exposition IA et le respect de la règle anti-verbatim.
    """
    t0 = time.perf_counter()
    flags: list[AuditFlag] = []

    full_source = f"{title}\n{cleaned_text}"
    haystack_lower = _normalize_for_match(full_source)
    haystack_tokens = set(_WORD_RE.findall(haystack_lower))

    # 1. Ancrage des compétences (détection d'hallucinations)
    ungrounded: list[str] = []
    for skill in extraction.skills:
        if not _is_skill_grounded(skill, haystack_lower, haystack_tokens):
            ungrounded.append(skill)

    total_skills = len(extraction.skills)
    grounded_ratio = round((total_skills - len(ungrounded)) / total_skills, 3) if total_skills > 0 else 1.0

    if ungrounded:
        sev = (
            AuditSeverityEnum.HIGH
            if (len(ungrounded) >= 2 or grounded_ratio < 0.7)
            else AuditSeverityEnum.MEDIUM
        )
        flags.append(
            AuditFlag(
                rule="UNGROUNDED_SKILLS",
                severity=sev,
                message=f"{len(ungrounded)}/{total_skills} extracted skill(s) not explicitly grounded in posting text.",
                details=ungrounded,
            )
        )

    # 2. Cohérence contrat <-> séniorité
    if extraction.contract_type in {ContractTypeEnum.INTERNSHIP, ContractTypeEnum.APPRENTICESHIP} and (
        extraction.experience_level in {ExperienceLevelEnum.SENIOR, ExperienceLevelEnum.LEAD}
    ):
        flags.append(
            AuditFlag(
                rule="SENIORITY_CONTRACT_MISMATCH",
                severity=AuditSeverityEnum.HIGH,
                message=f"Contract '{extraction.contract_type.value}' conflicts with seniority '{extraction.experience_level.value}'.",
                details=[extraction.contract_type.value, extraction.experience_level.value],
            )
        )

    # 3. Cohérence rubrique d'exposition par tâche
    rubric_issues: list[str] = []
    has_high_rubric_issue = False
    for task in extraction.tasks:
        if task.automation_mode == AutomationModeEnum.AUTOMATION:
            if task.exposure_score < 0.60:
                rubric_issues.append(f"{task.task_label}: AUTOMATION with low score {task.exposure_score}")
            if task.bottleneck_category != BottleneckCategoryEnum.NONE:
                rubric_issues.append(f"{task.task_label}: AUTOMATION should use bottleneck_category=NONE")
        elif task.automation_mode == AutomationModeEnum.AUGMENTATION:
            if task.exposure_score < 0.25 or task.exposure_score > 0.70:
                rubric_issues.append(f"{task.task_label}: AUGMENTATION score {task.exposure_score} outside [0.25, 0.70]")
        elif task.automation_mode == AutomationModeEnum.HUMAN_BOTTLENECK:
            if task.exposure_score > 0.35:
                has_high_rubric_issue = True
                rubric_issues.append(f"{task.task_label}: HUMAN_BOTTLENECK with high score {task.exposure_score}")
            if task.bottleneck_category == BottleneckCategoryEnum.NONE:
                has_high_rubric_issue = True
                rubric_issues.append(f"{task.task_label}: HUMAN_BOTTLENECK missing bottleneck_category")

    if rubric_issues:
        flags.append(
            AuditFlag(
                rule="MODE_SCORE_MISMATCH",
                severity=AuditSeverityEnum.HIGH if has_high_rubric_issue else AuditSeverityEnum.MEDIUM,
                message=f"{len(rubric_issues)} task exposure rubric inconsistency(ies) detected.",
                details=rubric_issues,
            )
        )

    # 4. Complétude de la décomposition en tâches (pour les offres substantielles)
    if len(cleaned_text) >= 400 and len(extraction.tasks) < 2:
        flags.append(
            AuditFlag(
                rule="INSUFFICIENT_TASK_DECOMPOSITION",
                severity=AuditSeverityEnum.MEDIUM,
                message=f"Only {len(extraction.tasks)} task(s) extracted for a {len(cleaned_text)}-char posting.",
                details=[f"tasks={len(extraction.tasks)}"],
            )
        )

    # 5. Garde-fou IP anti-verbatim (zéro copie brute de paragraphes)
    candidate_texts = [extraction.summary, *(t.bottleneck_rationale for t in extraction.tasks)]
    max_ngram = _max_verbatim_ngram_overlap(candidate_texts, cleaned_text, min_n=8)
    if max_ngram >= 12:
        flags.append(
            AuditFlag(
                rule="VERBATIM_IP_LEAK",
                severity=AuditSeverityEnum.HIGH,
                message=f"Verbatim overlap of {max_ngram} consecutive words detected against raw posting.",
                details=[f"max_ngram={max_ngram}"],
            )
        )

    passed = not any(f.severity in {AuditSeverityEnum.MEDIUM, AuditSeverityEnum.HIGH} for f in flags)
    latency_ms = int((time.perf_counter() - t0) * 1000)

    return Layer1AuditResult(
        passed=passed,
        flags=flags,
        grounded_skill_ratio=grounded_ratio,
        ungrounded_skills=ungrounded,
        max_verbatim_ngram=max_ngram,
        latency_ms=latency_ms,
    )


def _apply_deterministic_fallback_repair(
    extraction: LLMExtractionResult,
    layer1: Layer1AuditResult,
) -> tuple[LLMExtractionResult, int]:
    """
    Réparation déterministe sûre si la Couche 2 est indisponible :
    retire les compétences non ancrées et corrige les incohérences contrat/séniorité.
    """
    data = extraction.model_dump()
    ungrounded_set = set(layer1.ungrounded_skills)
    filtered_skills = [s for s in extraction.skills if s not in ungrounded_set]
    dropped = len(extraction.skills) - len(filtered_skills)
    data["skills"] = filtered_skills

    if extraction.contract_type in {ContractTypeEnum.INTERNSHIP, ContractTypeEnum.APPRENTICESHIP} and (
        extraction.experience_level in {ExperienceLevelEnum.SENIOR, ExperienceLevelEnum.LEAD}
    ):
        data["experience_level"] = ExperienceLevelEnum.JUNIOR

    repaired = LLMExtractionResult.model_validate(data)
    return repaired, dropped


class LayeredOversightMonitor:
    """
    Superviseur indépendant en deux couches (OpenAI/DeepMind Layered Oversight) :
    - Couche 1 : garde-fous déterministes (ancrage, cohérence, rubrique, anti-verbatim)
    - Couche 2 : moniteur LLM indépendant déclenché sur flag Couche 1 ou échantillonnage calibré
    """

    def __init__(
        self,
        enable_l2: bool | None = None,
        sample_rate: float | None = None,
        provider: str | None = None,
        model: str | None = None,
    ):
        self.enable_l2 = settings.OVERSIGHT_ENABLE_L2 if enable_l2 is None else enable_l2
        self.sample_rate = settings.OVERSIGHT_L2_SAMPLE_RATE if sample_rate is None else sample_rate
        self.provider = provider or self._resolve_monitor_provider()
        self.model = model
        self.mistral_client: Mistral | None = None
        self.gemini_client = None

        if self.enable_l2:
            if self.provider == "mistral" and settings.MISTRAL_API_KEY:
                self.mistral_client = Mistral(api_key=settings.MISTRAL_API_KEY.get_secret_value())
                self.model = self.model or settings.MISTRAL_MONITOR_MODEL
            elif self.provider == "gemini" and settings.GEMINI_API_KEY:
                self.gemini_client = genai.Client(api_key=settings.GEMINI_API_KEY.get_secret_value())
                self.model = self.model or settings.GEMINI_MONITOR_MODEL
            else:
                # Aucune clé API disponible (ex: tests unitaires isolés) -> dégradation propre en Layer 1 seul
                self.enable_l2 = False

    def _resolve_monitor_provider(self) -> str:
        """
        Respecte explicitement LLM_PROVIDER lorsqu'il est fixé ('mistral' ou 'gemini').
        En mode 'auto', privilégie un monitoring cross-provider si les deux clés existent.
        """
        primary = settings.resolve_provider()
        if settings.LLM_PROVIDER in {"mistral", "gemini"}:
            return primary

        has_mistral = bool(settings.MISTRAL_API_KEY and settings.MISTRAL_API_KEY.get_secret_value().strip())
        has_gemini = bool(settings.GEMINI_API_KEY and settings.GEMINI_API_KEY.get_secret_value().strip())

        if primary == "mistral" and has_gemini:
            return "gemini"
        if primary == "gemini" and has_mistral:
            return "mistral"
        return primary

    def _should_sample_l2(self, title: str, cleaned_text: str) -> bool:
        if self.sample_rate <= 0.0:
            return False
        if self.sample_rate >= 1.0:
            return True
        digest = hashlib.sha256(f"{title}:{cleaned_text[:256]}".encode()).hexdigest()
        bucket = int(digest[:8], 16) / 0xFFFFFFFF
        return bucket < self.sample_rate

    async def _run_layer2_llm(
        self,
        title: str,
        cleaned_text: str,
        extraction: LLMExtractionResult,
        layer1: Layer1AuditResult,
    ) -> tuple[Layer2LLMVerdict, int, int | None, int | None]:
        flags_summary = (
            "\n".join(f"- [{f.severity.value}] {f.rule}: {f.message} ({f.details})" for f in layer1.flags)
            if layer1.flags
            else "None (passed Layer-1 deterministic checks)."
        )
        prompt = (
            f"=== ORIGINAL JOB TITLE ===\n{title}\n\n"
            f"=== ORIGINAL CLEANED JOB POSTING ===\n{cleaned_text}\n\n"
            f"=== CANDIDATE EXTRACTION JSON ===\n{extraction.model_dump_json(indent=2)}\n\n"
            f"=== LAYER-1 DETERMINISTIC FLAGS ===\n{flags_summary}\n"
        )
        t0 = time.perf_counter()

        if self.provider == "mistral" and self.mistral_client is not None:
            assert self.model is not None
            mistral_response = await self.mistral_client.chat.parse_async(
                model=self.model,
                messages=[
                    {"role": "system", "content": MONITOR_SYSTEM_INSTRUCTION},
                    {"role": "user", "content": prompt},
                ],
                response_format=Layer2LLMVerdict,
                temperature=0.0,
            )
            latency_ms = int((time.perf_counter() - t0) * 1000)
            choices = mistral_response.choices or []
            message = choices[0].message if choices else None
            parsed = message.parsed if message is not None else None
            if parsed is None:
                raw_content = message.content if message is not None else ""
                parsed = Layer2LLMVerdict.model_validate_json(str(raw_content))
            usage = getattr(mistral_response, "usage", None)
            return (
                parsed,
                latency_ms,
                getattr(usage, "prompt_tokens", None),
                getattr(usage, "completion_tokens", None),
            )

        if self.provider == "gemini" and self.gemini_client is not None:
            assert self.model is not None
            config = types.GenerateContentConfig(
                system_instruction=MONITOR_SYSTEM_INSTRUCTION,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=Layer2LLMVerdict,
            )
            try:
                gemini_response = await asyncio.wait_for(
                    self.gemini_client.aio.models.generate_content(
                        model=self.model,
                        contents=prompt,
                        config=config,
                    ),
                    timeout=15.0,
                )
            except Exception:
                # Bascule résiliente si le modèle monitor principal subit un pic 503/timeout
                if self.model != settings.GEMINI_MODEL:
                    self.model = settings.GEMINI_MODEL
                    gemini_response = await asyncio.wait_for(
                        self.gemini_client.aio.models.generate_content(
                            model=self.model,
                            contents=prompt,
                            config=config,
                        ),
                        timeout=15.0,
                    )
                else:
                    raise
            latency_ms = int((time.perf_counter() - t0) * 1000)
            parsed = Layer2LLMVerdict.model_validate_json(gemini_response.text or "")
            usage_meta = getattr(gemini_response, "usage_metadata", None)
            return (
                parsed,
                latency_ms,
                getattr(usage_meta, "prompt_token_count", None),
                getattr(usage_meta, "candidates_token_count", None),
            )

        raise RuntimeError("Layer-2 monitor client is not initialized.")

    async def audit(
        self,
        title: str,
        raw_text_content: str,
        extraction: LLMExtractionResult,
        primary_telemetry: ExtractionTelemetry | None = None,
    ) -> tuple[LLMExtractionResult, OversightReport]:
        """
        Exécute la supervision complète en 2 couches et retourne :
        (extraction finale validée/réparée, OversightReport complet).
        """
        cleaned_text = _clean_job_html(raw_text_content)
        layer1_initial = run_layer1_audit(title=title, cleaned_text=cleaned_text, extraction=extraction)
        initial_exposure = extraction.ai_exposure_index or 0.0

        # Décision de déclenchement de la Couche 2
        trigger_reason: str | None = None
        if not self.enable_l2:
            trigger_reason = "DISABLED"
        elif not layer1_initial.passed:
            trigger_reason = "LAYER1_FLAG"
        elif self._should_sample_l2(title, cleaned_text):
            trigger_reason = "CALIBRATION_SAMPLE"
        else:
            trigger_reason = "SKIPPED"

        final_extraction = extraction
        was_revised = False
        skills_dropped = 0
        layer1_post: Layer1AuditResult | None = None

        if trigger_reason in {"LAYER1_FLAG", "CALIBRATION_SAMPLE"}:
            try:
                if primary_telemetry and primary_telemetry.provider == self.provider:
                    await asyncio.sleep(1.1)
                l2_verdict, l2_ms, p_tok, c_tok = await self._run_layer2_llm(
                    title=title,
                    cleaned_text=cleaned_text,
                    extraction=extraction,
                    layer1=layer1_initial,
                )
                l2_result = Layer2AuditResult(
                    triggered=True,
                    trigger_reason=trigger_reason,
                    provider=self.provider,
                    model=self.model,
                    verdict=OversightVerdictEnum(l2_verdict.verdict),
                    hallucinated_skills=l2_verdict.hallucinated_skills,
                    score_bias_assessment=l2_verdict.score_bias_assessment,
                    drift_notes=l2_verdict.drift_notes,
                    confidence=l2_verdict.confidence,
                    latency_ms=l2_ms,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                )

                if l2_verdict.verdict == "REVISED" and l2_verdict.corrected_extraction is not None:
                    candidate_repaired = l2_verdict.corrected_extraction
                    # Re-vérification déterministe Couche 1 sur la sortie réparée
                    layer1_post = run_layer1_audit(title=title, cleaned_text=cleaned_text, extraction=candidate_repaired)
                    if layer1_post.ungrounded_skills:
                        candidate_repaired, _ = _apply_deterministic_fallback_repair(candidate_repaired, layer1_post)
                        layer1_post = run_layer1_audit(
                            title=title, cleaned_text=cleaned_text, extraction=candidate_repaired
                        )
                    skills_dropped = max(0, len(extraction.skills) - len(candidate_repaired.skills))
                    final_extraction = candidate_repaired
                    was_revised = True
                    final_verdict = OversightVerdictEnum.REVISED
                elif l2_verdict.hallucinated_skills:
                    # Même sans corrected_extraction complet, on purge les skills hallucinés confirmés
                    hallucinated_lower = {s.lower() for s in l2_verdict.hallucinated_skills}
                    kept = [s for s in extraction.skills if s.lower() not in hallucinated_lower]
                    skills_dropped = len(extraction.skills) - len(kept)
                    if skills_dropped > 0:
                        data = extraction.model_dump()
                        data["skills"] = kept
                        final_extraction = LLMExtractionResult.model_validate(data)
                        layer1_post = run_layer1_audit(
                            title=title, cleaned_text=cleaned_text, extraction=final_extraction
                        )
                        was_revised = True
                    final_verdict = (
                        OversightVerdictEnum.REVISED if was_revised else OversightVerdictEnum(l2_verdict.verdict)
                    )
                else:
                    final_verdict = OversightVerdictEnum(l2_verdict.verdict)

            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Couche 2 monitor indisponible pour '{title}': {exc}")
                l2_result = Layer2AuditResult(
                    triggered=True,
                    trigger_reason=trigger_reason,
                    provider=self.provider,
                    model=self.model,
                    error=str(exc)[:300],
                )
                if not layer1_initial.passed:
                    final_extraction, skills_dropped = _apply_deterministic_fallback_repair(extraction, layer1_initial)
                    layer1_post = run_layer1_audit(title=title, cleaned_text=cleaned_text, extraction=final_extraction)
                    was_revised = skills_dropped > 0 or final_extraction.experience_level != extraction.experience_level
                    final_verdict = OversightVerdictEnum.REVISED if was_revised else OversightVerdictEnum.FLAGGED
                else:
                    final_verdict = OversightVerdictEnum.PASS
        else:
            l2_result = Layer2AuditResult(triggered=False, trigger_reason=trigger_reason)
            if not layer1_initial.passed:
                final_extraction, skills_dropped = _apply_deterministic_fallback_repair(extraction, layer1_initial)
                layer1_post = run_layer1_audit(title=title, cleaned_text=cleaned_text, extraction=final_extraction)
                was_revised = skills_dropped > 0 or final_extraction.experience_level != extraction.experience_level
                final_verdict = OversightVerdictEnum.REVISED if was_revised else OversightVerdictEnum.FLAGGED
            else:
                final_verdict = OversightVerdictEnum.PASS

        final_exposure = final_extraction.ai_exposure_index or 0.0
        exposure_delta = round(final_exposure - initial_exposure, 3)

        report = OversightReport(
            final_verdict=final_verdict,
            was_revised=was_revised,
            skills_dropped_count=skills_dropped,
            exposure_delta=exposure_delta,
            primary_telemetry=primary_telemetry,
            layer1_initial=layer1_initial,
            layer2=l2_result,
            layer1_post_revision=layer1_post,
        )
        return final_extraction, report
