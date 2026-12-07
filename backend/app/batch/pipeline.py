from datetime import datetime, timezone, timedelta
from typing import List
import statistics
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.job import StandardJob
from app.schemas.extractor import LLMExtractionResult


async def persist_job_skills(
    session: AsyncSession, 
    job_offer_id: int, 
    extraction: LLMExtractionResult
) -> None:
    """
    Enregistre les compétences extraites par l'IA en 3NF stricte en 2 requêtes SQL
    ensemblistes (UNNEST) quel que soit le nombre de compétences :
    1. Insère ou met à jour les compétences uniques dans 'skills'.
    2. Lie l'offre aux compétences dans 'job_skills'.
    """
    unique_skills = list(dict.fromkeys(
        s.strip()[:150] for s in extraction.skills if s.strip()
    ))
    if not unique_skills:
        return

    # 1. Insertion idempotente en masse dans 'skills'
    skills_res = await session.execute(text("""
        INSERT INTO skills (name, category)
        SELECT skill_name, 'TECHNICAL'
        FROM UNNEST(CAST(:skill_names AS VARCHAR[])) AS skill_name
        ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
        RETURNING id;
    """), {"skill_names": unique_skills})
    skill_ids = [r[0] for r in skills_res.fetchall()]

    # 2. Liaison en masse dans 'job_skills'
    if skill_ids:
        await session.execute(text("""
            INSERT INTO job_skills (job_offer_id, skill_id)
            SELECT CAST(:job_id AS BIGINT), skill_id
            FROM UNNEST(CAST(:skill_ids AS INTEGER[])) AS skill_id
            ON CONFLICT (job_offer_id, skill_id) DO NOTHING;
        """), {"job_id": job_offer_id, "skill_ids": skill_ids})


async def reconcile_crawl_run(
    session: AsyncSession,
    crawl_run_id: int,
    source_id: int,
    jobs: List[StandardJob],
    max_enqueue: int = 5,
) -> bool:
    """
    Algorithme de réconciliation et de cycle de vie des offres :
    - Verrou exclusif pg_try_advisory_lock
    - Détection d'anomalie de volume (> 50% avec plancher de 15 offres)
    - Upsert avec détection des événements APPEARED, CHANGED, REOPENED
    - Clôture sécurisée après 3 absences consécutives ET 72h réelles
    - Requêtes mono-statement strictes pour compatibilité asyncpg
    """
    now = datetime.now(timezone.utc)

    # 1. Garde-fou Concurrence : Verrou exclusif sur la source
    lock_res = await session.execute(
        text("SELECT pg_try_advisory_lock(:source_id)"),
        {"source_id": source_id}
    )
    if not lock_res.scalar():
        print(f"⚠️ Verrou occupé : Un crawl concurrent est déjà actif sur la source {source_id}.")
        return False

    try:
        # 2. Vérification du statut du crawl run courant
        run_res = await session.execute(
            text("SELECT status FROM crawl_runs WHERE id = :run_id"),
            {"run_id": crawl_run_id}
        )
        run_row = run_res.fetchone()
        if not run_row or run_row[0] != "SUCCESS":
            print(f"⚠️ Réconciliation annulée : Le crawl run {crawl_run_id} n'est pas en statut SUCCESS.")
            return False

        # 3. Détermination automatique de is_baseline
        prior_res = await session.execute(
            text("""
                SELECT COUNT(*) FROM crawl_runs 
                WHERE company_source_id = :source_id AND status = 'SUCCESS' AND id != :run_id
            """),
            {"source_id": source_id, "run_id": crawl_run_id}
        )
        is_baseline = (prior_res.scalar() == 0)
        if is_baseline:
            await session.execute(
                text("UPDATE crawl_runs SET is_baseline = TRUE WHERE id = :run_id"),
                {"run_id": crawl_run_id}
            )

        # Table de hachage unique (déduplique les offres tout en servant de référence O(1))
        job_by_req = {j.requisition_id: j for j in jobs}
        active_ids = list(job_by_req.keys())
        unique_jobs = list(job_by_req.values())

        # 4. Garde-fou d'anomalie : Chute > 50% par rapport à la médiane des runs SUCCESS
        hist_res = await session.execute(text("""
            SELECT offers_found_count FROM crawl_runs 
            WHERE company_source_id = :source_id AND status = 'SUCCESS' AND id != :run_id
            ORDER BY finished_at DESC LIMIT 5
        """), {"source_id": source_id, "run_id": crawl_run_id})
        hist_counts = [r[0] for r in hist_res.fetchall() if r[0] > 0]

        if hist_counts:
            median_count = statistics.median(hist_counts)
            if median_count >= 15 and len(active_ids) < (median_count * 0.5):
                print(f"🚨 ANOMALIE DÉTECTÉE : {len(active_ids)} offres trouvées vs médiane de {median_count}.")
                # Requêtes mono-statement distinctes pour asyncpg
                await session.execute(
                    text("UPDATE crawl_runs SET status = 'ANOMALY', error_message = 'Chute anormale >50%' WHERE id = :run_id"),
                    {"run_id": crawl_run_id}
                )
                await session.execute(
                    text("UPDATE company_sources SET health_status = 'DEGRADED' WHERE id = :source_id"),
                    {"source_id": source_id}
                )
                await session.commit()
                return False

        # Restauration automatique en HEALTHY si la source était DEGRADED
        await session.execute(
            text("UPDATE company_sources SET health_status = 'HEALTHY' WHERE id = :source_id AND health_status = 'DEGRADED'"),
            {"source_id": source_id}
        )

        # 5. Upsert en masse (UNNEST) des offres actives & Journalisation dans offer_events
        enqueued_count = 0

        if unique_jobs:
            # Capture les offres fermées AVANT l'upsert (RETURNING renvoie l'état post-UPDATE où closed_at est déjà NULL)
            pre_closed_res = await session.execute(text("""
                SELECT ats_requisition_id
                FROM job_offers
                WHERE company_source_id = :source_id
                  AND ats_requisition_id = ANY(CAST(:req_ids AS VARCHAR[]))
                  AND closed_at IS NOT NULL;
            """), {"source_id": source_id, "req_ids": active_ids})
            reopened_reqs = {r[0] for r in pre_closed_res.fetchall()}

            upsert_res = await session.execute(text("""
                INSERT INTO job_offers (
                    company_source_id, ats_requisition_id, title,
                    location, workplace_type, job_category, industry_domain,
                    contract_type, published_at, source_url, text_sha256,
                    first_seen_at, last_seen_at, closed_at, first_seen_run_id, consecutive_absent_count
                )
                SELECT
                    :source_id, u.req_id, u.title,
                    u.location, u.workplace_type, u.job_category, u.industry_domain,
                    u.contract, u.published_at, u.url, u.sha,
                    :now, :now, NULL, :run_id, 0
                FROM UNNEST(
                    CAST(:req_ids AS VARCHAR[]),
                    CAST(:titles AS VARCHAR[]),
                    CAST(:locations AS VARCHAR[]),
                    CAST(:workplace_types AS VARCHAR[]),
                    CAST(:job_categories AS VARCHAR[]),
                    CAST(:industry_domains AS VARCHAR[]),
                    CAST(:contracts AS VARCHAR[]),
                    CAST(:published_dates AS DATE[]),
                    CAST(:urls AS TEXT[]),
                    CAST(:shas AS VARCHAR[])
                ) AS u(
                    req_id, title, location, workplace_type, job_category,
                    industry_domain, contract, published_at, url, sha
                )
                ON CONFLICT (company_source_id, ats_requisition_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    location = EXCLUDED.location,
                    workplace_type = EXCLUDED.workplace_type,
                    job_category = EXCLUDED.job_category,
                    industry_domain = EXCLUDED.industry_domain,
                    contract_type = EXCLUDED.contract_type,
                    published_at = COALESCE(EXCLUDED.published_at, job_offers.published_at),
                    source_url = EXCLUDED.source_url,
                    text_sha256 = EXCLUDED.text_sha256,
                    last_seen_at = :now,
                    closed_at = NULL,
                    consecutive_absent_count = 0
                RETURNING
                    id,
                    ats_requisition_id,
                    (first_seen_run_id = :run_id) AS is_new,
                    llm_output_json;
            """), {
                "source_id": source_id,
                "now": now,
                "run_id": crawl_run_id,
                "req_ids": [j.requisition_id for j in unique_jobs],
                "titles": [j.title for j in unique_jobs],
                "locations": [j.location for j in unique_jobs],
                "workplace_types": [j.workplace_type for j in unique_jobs],
                "job_categories": [j.job_category for j in unique_jobs],
                "industry_domains": [j.industry_domain for j in unique_jobs],
                "contracts": [j.contract_type for j in unique_jobs],
                "published_dates": [j.published_at for j in unique_jobs],
                "urls": [j.source_url for j in unique_jobs],
                "shas": [j.text_sha256 for j in unique_jobs],
            })

            upserted_rows = upsert_res.fetchall()

            event_job_ids: list[int] = []
            event_types: list[str] = []

            for job_id, req_id, is_new, existing_llm_json in upserted_rows:
                ev = "APPEARED" if is_new else ("REOPENED" if req_id in reopened_reqs else None)
                if ev:
                    event_job_ids.append(job_id)
                    event_types.append(ev)

                # Enregistrement idempotent dans task_queue (plafond configurable)
                if existing_llm_json is None and enqueued_count < max_enqueue:
                    job_obj = job_by_req.get(req_id)
                    if job_obj and job_obj.text_content:
                        enqueue_res = await session.execute(text("""
                            INSERT INTO task_queue (task_type, payload, status, attempts, run_at)
                            SELECT
                                'ENRICH_JOB_LLM',
                                jsonb_build_object(
                                    'job_offer_id', CAST(:job_id AS BIGINT),
                                    'title', CAST(:title AS TEXT),
                                    'text_content', CAST(:text_content AS TEXT)
                                ),
                                'PENDING',
                                0,
                                CURRENT_TIMESTAMP
                            WHERE NOT EXISTS (
                                SELECT 1
                                FROM task_queue
                                WHERE task_type = 'ENRICH_JOB_LLM'
                                  AND status IN ('PENDING', 'PROCESSING')
                                  AND (payload->>'job_offer_id')::bigint = CAST(:job_id AS BIGINT)
                            )
                            RETURNING id;
                        """), {
                            "job_id": job_id,
                            "title": job_obj.title,
                            "text_content": job_obj.text_content,
                        })
                        if enqueue_res.fetchone():
                            enqueued_count += 1

            # Insertion en masse des événements APPEARED / REOPENED
            if event_job_ids:
                await session.execute(text("""
                    INSERT INTO offer_events (job_offer_id, crawl_run_id, event_type, occurred_at)
                    SELECT e_job_id, :run_id, e_type, :now
                    FROM UNNEST(
                        CAST(:job_ids AS BIGINT[]),
                        CAST(:event_types AS VARCHAR[])
                    ) AS e(e_job_id, e_type);
                """), {
                    "job_ids": event_job_ids,
                    "event_types": event_types,
                    "run_id": crawl_run_id,
                    "now": now,
                })

        if enqueued_count > 0:
            print(f"📥 {enqueued_count} nouvelle(s) tâche(s) d'enrichissement IA planifiée(s) dans 'task_queue'.")
        
        # 6. Incrémentation d'absence pour les offres actives non trouvées
        if active_ids:
            await session.execute(text("""
                UPDATE job_offers 
                SET consecutive_absent_count = consecutive_absent_count + 1
                WHERE company_source_id = :source_id 
                  AND ats_requisition_id != ALL(:active_ids)
                  AND closed_at IS NULL;
            """), {"source_id": source_id, "active_ids": active_ids})

        # 7. Clôture stricte : 3 absences consécutives ET plus de 72h réelles
        threshold_72h = now - timedelta(hours=72)
        close_res = await session.execute(text("""
            UPDATE job_offers 
            SET closed_at = last_seen_at
            WHERE company_source_id = :source_id 
              AND consecutive_absent_count >= 3
              AND last_seen_at < :threshold_72h
              AND closed_at IS NULL
            RETURNING id;
        """), {"source_id": source_id, "threshold_72h": threshold_72h})
        closed_ids = [r[0] for r in close_res.fetchall()]

        if closed_ids:
            await session.execute(text("""
                INSERT INTO offer_events (job_offer_id, crawl_run_id, event_type, occurred_at)
                SELECT c_id, :run_id, 'CLOSED', :now
                FROM UNNEST(CAST(:closed_ids AS BIGINT[])) AS c_id;
            """), {"closed_ids": closed_ids, "run_id": crawl_run_id, "now": now})

         # 8. File de notification : Si ce n'est PAS un baseline run, planifier les alertes
        if not is_baseline:
            await session.execute(text("""
                INSERT INTO task_queue (task_type, payload, status, attempts, run_at)
                SELECT 
                    'MATCH_WATCHLIST_ALERTS', 
                    jsonb_build_object('job_offer_id', id),
                    'PENDING',
                    0,
                    :now
                FROM job_offers
                WHERE company_source_id = :source_id 
                  AND first_seen_run_id = :run_id;
            """), {"source_id": source_id, "run_id": crawl_run_id, "now": now})

        # Mise à jour du timestamp sur la source
        await session.execute(text("""
            UPDATE company_sources 
            SET last_scraped_at = :now, health_status = 'HEALTHY'
            WHERE id = :source_id
        """), {"now": now, "source_id": source_id})

        # Commit final de l'ensemble de la transaction
        await session.commit()
        print(f"🎉 Réconciliation terminée : {len(jobs)} offres traitées avec succès.")
        return True

    except Exception as e:
        # En cas d'erreur, annulation totale pour préserver l'intégrité de la BDD
        await session.rollback()
        print(f"❌ Erreur critique lors de la réconciliation : {e}")
        raise

    finally:
        # Libération systématique du verrou PostgreSQL
        await session.execute(
            text("SELECT pg_advisory_unlock(:source_id)"),
            {"source_id": source_id}
        )
        await session.commit()