from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.models.company import Company, CompanySource
from app.models.job_offer import JobOffer
from app.models.skill import JobSkill, Skill
from app.schemas.analytics import (
    BottleneckBreakdownStat,
    EnrichedOfferDetailResponse,
    LaborExposureAnalyticsResponse,
    OfferPreviewStat,
    OversightAnalyticsResponse,
    RuleFlagStat,
    SegmentExposureStat,
    SkillExposureStat,
)

router = APIRouter()


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


@router.get(
    "/exposure",
    response_model=LaborExposureAnalyticsResponse,
    summary="Agrégats d'exposition IA et de tâches goulots (Piste #1 - Anthropic)",
)
async def get_labor_exposure_analytics(
    company: str | None = Query(None, description="Filtrer par nom d'entreprise"),
    category: str | None = Query(None, description="Filtrer par famille de métier"),
    db: AsyncSession = Depends(get_db),
) -> LaborExposureAnalyticsResponse:
    filters = [JobOffer.closed_at.is_(None)]
    if company:
        filters.append(Company.name.ilike(f"%{company}%"))
    if category:
        filters.append(JobOffer.job_category.ilike(f"%{category}%"))

    # Total d'offres actives sur le périmètre
    total_active_stmt = (
        select(func.count(JobOffer.id))
        .select_from(JobOffer)
        .join(CompanySource, JobOffer.company_source_id == CompanySource.id)
        .join(Company, CompanySource.company_id == Company.id)
        .where(*filters)
    )
    total_active = (await db.execute(total_active_stmt)).scalar_one()

    # Offres enrichies avec llm_output_json
    enriched_stmt = (
        select(
            JobOffer.id,
            JobOffer.title,
            JobOffer.normalized_role,
            JobOffer.job_category,
            JobOffer.experience_level,
            JobOffer.contract_type,
            JobOffer.location,
            JobOffer.workplace_type,
            JobOffer.source_url,
            JobOffer.published_at,
            JobOffer.llm_output_json,
            Company.name.label("company_name"),
            Company.sector.label("company_sector"),
        )
        .select_from(JobOffer)
        .join(CompanySource, JobOffer.company_source_id == CompanySource.id)
        .join(Company, CompanySource.company_id == Company.id)
        .where(*filters, JobOffer.llm_output_json.is_not(None))
        .order_by(JobOffer.last_seen_at.desc())
    )
    rows = (await db.execute(enriched_stmt)).all()

    enriched_rows = []
    for row in rows:
        payload = row.llm_output_json
        if isinstance(payload, dict) and payload.get("ai_exposure_index") is not None:
            enriched_rows.append(row)

    if not enriched_rows:
        return LaborExposureAnalyticsResponse(
            total_active_offers=total_active,
            enriched_offers_count=0,
            total_tasks_analyzed=0,
            avg_ai_exposure=0.0,
            avg_bottleneck_ratio=0.0,
            avg_automation_ratio=0.0,
            avg_augmentation_ratio=0.0,
        )

    by_company_acc: dict[str, dict] = defaultdict(lambda: {"sector": None, "exp": [], "bot": [], "auto": [], "aug": []})
    by_category_acc: dict[str, dict] = defaultdict(lambda: {"exp": [], "bot": [], "auto": [], "aug": []})
    bottleneck_counter: Counter[str] = Counter()
    total_bottleneck_tasks = 0
    total_tasks = 0

    offer_previews: list[OfferPreviewStat] = []
    exp_map: dict[int, tuple[float, float]] = {}

    for row in enriched_rows:
        payload = row.llm_output_json
        exp = _safe_float(payload.get("ai_exposure_index"))
        bot = _safe_float(payload.get("bottleneck_ratio"))
        auto = _safe_float(payload.get("automation_ratio"))
        aug = _safe_float(payload.get("augmentation_ratio"))
        tasks = payload.get("tasks") or []
        skills = payload.get("skills") or []
        oversight = payload.get("oversight") or {}

        exp_map[row.id] = (exp, bot)
        total_tasks += len(tasks)

        for t in tasks:
            if isinstance(t, dict) and t.get("automation_mode") == "HUMAN_BOTTLENECK":
                cat = t.get("bottleneck_category") or "AMBIGUOUS_JUDGMENT"
                if cat != "NONE":
                    bottleneck_counter[cat] += 1
                    total_bottleneck_tasks += 1

        c_acc = by_company_acc[row.company_name]
        c_acc["sector"] = row.company_sector
        c_acc["exp"].append(exp)
        c_acc["bot"].append(bot)
        c_acc["auto"].append(auto)
        c_acc["aug"].append(aug)

        cat_label = row.job_category or "Uncategorized"
        cat_acc = by_category_acc[cat_label]
        cat_acc["exp"].append(exp)
        cat_acc["bot"].append(bot)
        cat_acc["auto"].append(auto)
        cat_acc["aug"].append(aug)

        offer_previews.append(
            OfferPreviewStat(
                id=row.id,
                title=row.title,
                normalized_role=row.normalized_role,
                company_name=row.company_name,
                sector=row.company_sector,
                job_category=row.job_category,
                experience_level=row.experience_level,
                contract_type=row.contract_type,
                location=row.location,
                workplace_type=row.workplace_type,
                ai_exposure_index=round(exp, 3),
                bottleneck_ratio=round(bot, 3),
                automation_ratio=round(auto, 3),
                augmentation_ratio=round(aug, 3),
                tasks_count=len(tasks),
                skills_count=len(skills),
                oversight_verdict=str(oversight.get("final_verdict", "UNAUDITED")),
                was_revised=bool(oversight.get("was_revised", False)),
                source_url=row.source_url,
                published_at=row.published_at,
            )
        )

    n = len(enriched_rows)
    avg_exp = round(sum(o.ai_exposure_index for o in offer_previews) / n, 3)
    avg_bot = round(sum(o.bottleneck_ratio for o in offer_previews) / n, 3)
    avg_auto = round(sum(o.automation_ratio for o in offer_previews) / n, 3)
    avg_aug = round(sum(o.augmentation_ratio for o in offer_previews) / n, 3)

    by_company = [
        SegmentExposureStat(
            segment=name,
            sector=acc["sector"],
            offers_count=len(acc["exp"]),
            avg_ai_exposure=round(sum(acc["exp"]) / len(acc["exp"]), 3),
            avg_bottleneck_ratio=round(sum(acc["bot"]) / len(acc["bot"]), 3),
            avg_automation_ratio=round(sum(acc["auto"]) / len(acc["auto"]), 3),
            avg_augmentation_ratio=round(sum(acc["aug"]) / len(acc["aug"]), 3),
        )
        for name, acc in sorted(by_company_acc.items(), key=lambda kv: -len(kv[1]["exp"]))
    ]

    by_category = [
        SegmentExposureStat(
            segment=cat,
            offers_count=len(acc["exp"]),
            avg_ai_exposure=round(sum(acc["exp"]) / len(acc["exp"]), 3),
            avg_bottleneck_ratio=round(sum(acc["bot"]) / len(acc["bot"]), 3),
            avg_automation_ratio=round(sum(acc["auto"]) / len(acc["auto"]), 3),
            avg_augmentation_ratio=round(sum(acc["aug"]) / len(acc["aug"]), 3),
        )
        for cat, acc in sorted(
            by_category_acc.items(),
            key=lambda kv: -(sum(kv[1]["exp"]) / len(kv[1]["exp"])),
        )
    ]

    bottleneck_categories = [
        BottleneckBreakdownStat(
            category=cat,
            task_count=cnt,
            share=round(cnt / total_bottleneck_tasks, 3) if total_bottleneck_tasks else 0.0,
        )
        for cat, cnt in bottleneck_counter.most_common()
    ]

    # Corrélation compétences 3NF <-> exposition IA & résistance (goulots)
    skill_stmt = (
        select(Skill.name, JobSkill.job_offer_id)
        .join(JobSkill, Skill.id == JobSkill.skill_id)
        .where(JobSkill.job_offer_id.in_(list(exp_map.keys())))
    )
    skill_rows = (await db.execute(skill_stmt)).all()
    skill_acc: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"exp": [], "bot": []})
    for s_name, j_id in skill_rows:
        if j_id in exp_map:
            e, b = exp_map[j_id]
            skill_acc[s_name]["exp"].append(e)
            skill_acc[s_name]["bot"].append(b)

    min_support = 2 if n >= 6 else 1
    skill_stats = [
        SkillExposureStat(
            skill=s_name,
            offers_count=len(vals["exp"]),
            avg_ai_exposure=round(sum(vals["exp"]) / len(vals["exp"]), 3),
            avg_bottleneck_ratio=round(sum(vals["bot"]) / len(vals["bot"]), 3),
        )
        for s_name, vals in skill_acc.items()
        if len(vals["exp"]) >= min_support
    ]

    most_exposed_skills = sorted(skill_stats, key=lambda s: (-s.avg_ai_exposure, -s.offers_count))[:8]
    most_resilient_skills = sorted(skill_stats, key=lambda s: (s.avg_ai_exposure, -s.avg_bottleneck_ratio, -s.offers_count))[:8]

    return LaborExposureAnalyticsResponse(
        total_active_offers=total_active,
        enriched_offers_count=n,
        total_tasks_analyzed=total_tasks,
        avg_ai_exposure=avg_exp,
        avg_bottleneck_ratio=avg_bot,
        avg_automation_ratio=avg_auto,
        avg_augmentation_ratio=avg_aug,
        by_company=by_company,
        by_category=by_category,
        bottleneck_categories=bottleneck_categories,
        most_exposed_skills=most_exposed_skills,
        most_resilient_skills=most_resilient_skills,
        offers=offer_previews,
    )


@router.get(
    "/oversight",
    response_model=OversightAnalyticsResponse,
    summary="Métriques de surveillance d'agents en 2 couches (Piste #4 - OpenAI/DeepMind)",
)
async def get_oversight_analytics(db: AsyncSession = Depends(get_db)) -> OversightAnalyticsResponse:
    stmt = select(JobOffer.llm_output_json).where(
        JobOffer.closed_at.is_(None),
        JobOffer.llm_output_json.is_not(None),
    )
    rows = (await db.execute(stmt)).scalars().all()

    reports = [
        r["oversight"]
        for r in rows
        if isinstance(r, dict) and isinstance(r.get("oversight"), dict)
    ]

    if not reports:
        return OversightAnalyticsResponse(
            total_audited=0,
            verdict_counts={"PASS": 0, "REVISED": 0, "FLAGGED": 0, "REJECTED": 0},
            layer1_pass_rate=0.0,
            layer2_trigger_rate=0.0,
            revision_rate=0.0,
            avg_initial_skill_grounding=0.0,
            avg_final_skill_grounding=0.0,
            total_hallucinated_skills_dropped=0,
            avg_abs_exposure_delta=0.0,
        )

    total = len(reports)
    verdict_counts = Counter({"PASS": 0, "REVISED": 0, "FLAGGED": 0, "REJECTED": 0})
    flag_counter: Counter[str] = Counter()
    bias_counter: Counter[str] = Counter()

    l1_passed = 0
    l2_triggered = 0
    revised = 0
    dropped_total = 0
    init_groundings: list[float] = []
    final_groundings: list[float] = []
    abs_deltas: list[float] = []
    primary_latencies: list[float] = []
    l2_latencies: list[float] = []

    for rep in reports:
        v = str(rep.get("final_verdict", "PASS"))
        verdict_counts[v] += 1

        if rep.get("was_revised"):
            revised += 1
        dropped_total += int(rep.get("skills_dropped_count") or 0)
        abs_deltas.append(abs(_safe_float(rep.get("exposure_delta"))))

        l1_init = rep.get("layer1_initial") or {}
        if l1_init.get("passed"):
            l1_passed += 1
        g_init = _safe_float(l1_init.get("grounded_skill_ratio"), 1.0)
        init_groundings.append(g_init)

        l1_post = rep.get("layer1_post_revision")
        if isinstance(l1_post, dict):
            final_groundings.append(_safe_float(l1_post.get("grounded_skill_ratio"), g_init))
        else:
            final_groundings.append(g_init)

        for fl in l1_init.get("flags") or []:
            if isinstance(fl, dict) and fl.get("rule"):
                flag_counter[str(fl["rule"])] += 1

        p_tel = rep.get("primary_telemetry")
        if isinstance(p_tel, dict) and p_tel.get("latency_ms") is not None:
            primary_latencies.append(_safe_float(p_tel["latency_ms"]))

        l2 = rep.get("layer2") or {}
        if l2.get("triggered"):
            l2_triggered += 1
            if l2.get("latency_ms") is not None:
                l2_latencies.append(_safe_float(l2["latency_ms"]))
            bias = l2.get("score_bias_assessment")
            if bias:
                bias_counter[str(bias)] += 1

    return OversightAnalyticsResponse(
        total_audited=total,
        verdict_counts=dict(verdict_counts),
        layer1_pass_rate=round(l1_passed / total, 3),
        layer2_trigger_rate=round(l2_triggered / total, 3),
        revision_rate=round(revised / total, 3),
        avg_initial_skill_grounding=round(sum(init_groundings) / total, 3),
        avg_final_skill_grounding=round(sum(final_groundings) / total, 3),
        total_hallucinated_skills_dropped=dropped_total,
        avg_abs_exposure_delta=round(sum(abs_deltas) / total, 3),
        avg_primary_latency_ms=round(sum(primary_latencies) / len(primary_latencies), 1) if primary_latencies else None,
        avg_layer2_latency_ms=round(sum(l2_latencies) / len(l2_latencies), 1) if l2_latencies else None,
        top_flags=[RuleFlagStat(rule=r, count=c) for r, c in flag_counter.most_common()],
        score_bias_counts=dict(bias_counter),
    )


@router.get(
    "/offers/{job_id}",
    response_model=EnrichedOfferDetailResponse,
    summary="Inspecteur d'offre : tâches décomposées, compétences 3NF et trace d'audit 2 couches",
)
async def get_enriched_offer_detail(
    job_id: int,
    db: AsyncSession = Depends(get_db),
) -> EnrichedOfferDetailResponse:
    stmt = (
        select(JobOffer, Company.name.label("company_name"), Company.sector.label("company_sector"))
        .join(CompanySource, JobOffer.company_source_id == CompanySource.id)
        .join(Company, CompanySource.company_id == Company.id)
        .where(JobOffer.id == job_id)
    )
    row = (await db.execute(stmt)).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Job offer #{job_id} not found.")

    offer: JobOffer = row[0]
    company_name: str = row.company_name
    company_sector: str = row.company_sector

    skills_stmt = (
        select(Skill.name)
        .join(JobSkill, Skill.id == JobSkill.skill_id)
        .where(JobSkill.job_offer_id == job_id)
        .order_by(Skill.name.asc())
    )
    skills = list((await db.execute(skills_stmt)).scalars().all())
    payload = offer.llm_output_json if isinstance(offer.llm_output_json, dict) else {}

    return EnrichedOfferDetailResponse(
        id=offer.id,
        title=offer.title,
        company_name=company_name,
        sector=company_sector,
        location=offer.location,
        workplace_type=offer.workplace_type,
        job_category=offer.job_category,
        normalized_role=offer.normalized_role,
        experience_level=offer.experience_level,
        contract_type=offer.contract_type,
        source_url=offer.source_url,
        published_at=offer.published_at,
        last_seen_at=offer.last_seen_at,
        summary=payload.get("summary"),
        skills=skills or list(payload.get("skills") or []),
        ai_exposure_index=payload.get("ai_exposure_index"),
        bottleneck_ratio=payload.get("bottleneck_ratio"),
        automation_ratio=payload.get("automation_ratio"),
        augmentation_ratio=payload.get("augmentation_ratio"),
        tasks=list(payload.get("tasks") or []),
        oversight=payload.get("oversight"),
    )
