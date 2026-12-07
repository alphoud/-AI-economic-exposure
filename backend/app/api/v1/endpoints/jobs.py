from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from app.api.deps import get_db
from app.models.job_offer import JobOffer
from app.schemas.job import JobListResponse

router = APIRouter()


@router.get("", response_model=JobListResponse, summary="Lister les offres actives avec filtres")
async def list_jobs(
    location: Optional[str] = Query(None, description="Filtrer par ville ou site physique (ex: Paris, Washington)"),
    workplace_type: Optional[str] = Query(None, description="Filtrer par mode de travail (ex: Hybrid, Remote, On-site)"),
    job_category: Optional[str] = Query(None, description="Filtrer par famille de métier (ex: Engineering, Sales)"),
    industry_domain: Optional[str] = Query(None, description="Filtrer par secteur d'activité (ex: Nucléaire, Tech)"),
    limit: int = Query(50, ge=1, le=100, description="Nombre d'offres par page (max 100)"),
    offset: int = Query(0, ge=0, description="Décalage pour pagination"),
    db: AsyncSession = Depends(get_db)
) -> JobListResponse:
    """
    Retourne la liste paginée des offres d'emploi actives du marché.
    Exclut automatiquement les offres closes (closed_at IS NOT NULL).
    """
    # Requête de base sur les offres actives
    # Liste partagée de filtres (garantit la cohérence stricte entre COUNT et SELECT)
    filters = [JobOffer.closed_at.is_(None)]

    if location:
        filters.append(JobOffer.location.ilike(f"%{location}%"))
    if workplace_type:
        filters.append(JobOffer.workplace_type.ilike(f"%{workplace_type}%"))
    if job_category:
        filters.append(JobOffer.job_category.ilike(f"%{job_category}%"))
    if industry_domain:
        filters.append(JobOffer.industry_domain.ilike(f"%{industry_domain}%"))

    count_query = select(func.count(JobOffer.id)).where(*filters)

    # Projection stricte sur les 13 colonnes de JobOfferOut (évite de charger llm_output_json)
    query = (
        select(JobOffer)
        .options(
            load_only(
                JobOffer.id,
                JobOffer.company_source_id,
                JobOffer.ats_requisition_id,
                JobOffer.title,
                JobOffer.normalized_role,
                JobOffer.experience_level,
                JobOffer.location,
                JobOffer.contract_type,
                JobOffer.workplace_type,
                JobOffer.job_category,
                JobOffer.industry_domain,
                JobOffer.source_url,
                JobOffer.published_at,
                JobOffer.first_seen_at,
                JobOffer.last_seen_at,
            )
        )
        .where(*filters)
        .order_by(JobOffer.last_seen_at.desc())
        .limit(limit)
        .offset(offset)
    )

    # Calcul du nombre total d'offres correspondant aux filtres
    total_res = await db.execute(count_query)
    total = total_res.scalar_one()

    # Récupération des données
    jobs_res = await db.execute(query)
    jobs = jobs_res.scalars().all()

    return JobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=list(jobs)
    )