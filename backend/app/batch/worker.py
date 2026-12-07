import argparse
import asyncio
import inspect
import json
import time

from sqlalchemy import text

from app.batch.extractor import JobExtractor
from app.batch.oversight import LayeredOversightMonitor
from app.batch.pipeline import persist_job_skills
from app.core.db import AsyncSessionLocal

MAX_ATTEMPTS = 3


async def process_enrichment_queue(
    batch_size: int = 5,
    enable_l2: bool | None = None,
    l2_sample_rate: float | None = None,
    concurrency: int = 2,
    request_delay_sec: float = 0.0,
) -> int:
    """
    Consommateur de fond pour task_queue :
    1. Sélectionne les tâches 'ENRICH_JOB_LLM' en statut PENDING via FOR UPDATE SKIP LOCKED
    2. Exécute l'extraction IA + décomposition économique en tâches (Semaphore 3)
    3. Audite chaque sortie via la surveillance en 2 couches (Layer 1 déterministe + Layer 2 monitor)
    4. Met à jour job_offers (avec rapport d'audit) et peuple job_skills (compétences auditées)
    5. Purge le text_content du payload pour respecter la règle de non-stockage brut
    """
    extractor = JobExtractor()
    monitor = LayeredOversightMonitor(enable_l2=enable_l2, sample_rate=l2_sample_rate)
    semaphore = asyncio.Semaphore(max(1, concurrency))  # Respect scrupuleux du quota API

    async with AsyncSessionLocal() as session:
        # 1. Sélection sécurisée des tâches avec verrouillage sans blocage (SKIP LOCKED)
        task_res = await session.execute(text("""
            SELECT id, payload, attempts
            FROM task_queue
            WHERE task_type = 'ENRICH_JOB_LLM'
              AND (
                  (status = 'PENDING' AND run_at <= CURRENT_TIMESTAMP)
                  OR (status = 'PROCESSING' AND locked_at < CURRENT_TIMESTAMP - INTERVAL '5 minutes')
              )
            ORDER BY id ASC
            LIMIT :limit
            FOR UPDATE SKIP LOCKED;
        """), {"limit": batch_size})

        rows = task_res.fetchall()
        if not rows:
            return 0

        task_ids = [r[0] for r in rows]
        tasks_data = []
        for task_id, raw_payload, attempts in rows:
            payload = json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
            tasks_data.append({
                "task_id": task_id,
                "attempts": attempts,
                **payload,
            })

        # 2. Réservation immédiate en PROCESSING et libération rapide du verrou SQL avant appels HTTP
        await session.execute(text("""
            UPDATE task_queue
            SET status = 'PROCESSING', locked_at = CURRENT_TIMESTAMP
            WHERE id = ANY(:task_ids);
        """), {"task_ids": task_ids})
        await session.commit()

        # 2b. Vérifier quelles offres ont déjà été enrichies pour ne jamais rappeler le LLM inutilement
        job_ids = [item["job_offer_id"] for item in tasks_data]
        done_res = await session.execute(text("""
            SELECT id FROM job_offers
            WHERE id = ANY(CAST(:job_ids AS BIGINT[]))
              AND llm_output_json IS NOT NULL
              AND llm_output_json != 'null'::jsonb;
        """), {"job_ids": job_ids})
        already_done_ids = {r[0] for r in done_res.fetchall()}

        tasks_to_call = []
        for item in tasks_data:
            if item["job_offer_id"] in already_done_ids:
                await session.execute(text("""
                    UPDATE task_queue
                    SET status = 'COMPLETED',
                        locked_at = NULL,
                        error_message = NULL,
                        payload = jsonb_build_object('job_offer_id', CAST(:job_id AS BIGINT))
                    WHERE id = :task_id
                """), {"job_id": item["job_offer_id"], "task_id": item["task_id"]})
                await session.commit()
                print(f"   ⏭️ Offre #{item['job_offer_id']} déjà enrichie : tâche #{item['task_id']} clôturée sans appel IA.")
            else:
                tasks_to_call.append(item)

        if not tasks_to_call:
            return len(tasks_data)

        print(f"\n⚙️ [Worker IA + Oversight] Traitement de {len(tasks_to_call)} tâche(s) en parallèle...")
        t_batch_start = time.perf_counter()

        use_telemetry = hasattr(extractor, "extract_with_telemetry") and inspect.iscoroutinefunction(
            extractor.extract_with_telemetry
        )

        # 3. Fonction asynchrone unitaire (Extraction + Audit 2 couches avant purge du texte brut)
        async def enrich_task(item: dict):
            t_id = item["task_id"]
            j_id = item["job_offer_id"]
            attempts = item["attempts"]
            title = item.get("title", "")
            content = item.get("text_content", "")

            async with semaphore:
                t0 = time.perf_counter()
                print(f"   🤖 [Démarrage IA] Offre #{j_id} : '{title[:40]}...'")
                try:
                    if request_delay_sec > 0:
                        await asyncio.sleep(request_delay_sec)
                    if use_telemetry:
                        raw_res, telemetry = await extractor.extract_with_telemetry(title=title, text_content=content)
                    else:
                        raw_res = await extractor.extract_metadata(title=title, text_content=content)
                        telemetry = None

                    audited_res, oversight_report = await monitor.audit(
                        title=title,
                        raw_text_content=content,
                        extraction=raw_res,
                        primary_telemetry=telemetry,
                    )
                    duration = time.perf_counter() - t0
                    return t_id, j_id, attempts, audited_res, oversight_report, duration, None
                except Exception as e:  # noqa: BLE001
                    duration = time.perf_counter() - t0
                    err_msg = str(e) or type(e).__name__
                    print(f"      ⚠️ Erreur API sur Offre #{j_id} (⏱️ {duration:.2f}s) : {err_msg[:90]}...")
                    return t_id, j_id, attempts, None, None, duration, err_msg

        results = await asyncio.gather(*(enrich_task(item) for item in tasks_to_call))

        # 4. Persistance isolée tâche par tâche (un rollback ne détruit pas les autres succès)
        for task_id, job_id, attempts, ai_res, oversight_report, duration, error_msg in results:
            try:
                if ai_res:
                    t_db = time.perf_counter()
                    stored_payload = ai_res.model_dump(mode="json")
                    if oversight_report is not None:
                        stored_payload["oversight"] = oversight_report.model_dump(mode="json")

                    await session.execute(text("""
                        UPDATE job_offers
                        SET normalized_role = :role,
                            experience_level = :level,
                            contract_type = COALESCE(:contract, contract_type),
                            llm_output_json = CAST(:llm_json AS JSONB)
                        WHERE id = :job_id
                    """), {
                        "role": ai_res.normalized_role,
                        "level": ai_res.experience_level.value,
                        "contract": ai_res.contract_type.value if ai_res.contract_type else None,
                        "llm_json": json.dumps(stored_payload),
                        "job_id": job_id,
                    })

                    await persist_job_skills(session, job_id, ai_res)

                    # Clôture + PURGE de text_content avec CAST explicite pour asyncpg
                    await session.execute(text("""
                        UPDATE task_queue
                        SET status = 'COMPLETED',
                            locked_at = NULL,
                            error_message = NULL,
                            payload = jsonb_build_object('job_offer_id', CAST(:job_id AS BIGINT))
                        WHERE id = :task_id
                    """), {"job_id": job_id, "task_id": task_id})

                    await session.commit()
                    db_duration = time.perf_counter() - t_db
                    verdict = oversight_report.final_verdict.value if oversight_report else "N/A"
                    exp = f"{ai_res.ai_exposure_index:.2f}" if ai_res.ai_exposure_index is not None else "N/A"
                    print(
                        f"      ✅ Offre #{job_id} enrichie en ⏱️ {duration:.2f}s "
                        f"(DB: {db_duration:.3f}s | {len(ai_res.skills)} skills | Exp: {exp} | Audit: {verdict})"
                    )

                else:
                    next_attempts = attempts + 1
                    safe_err = (error_msg or "LLM extraction failed")[:500]

                    if next_attempts < MAX_ATTEMPTS:
                        delay_seconds = 60 * (2 ** attempts)
                        await session.execute(text("""
                            UPDATE task_queue
                            SET status = 'PENDING',
                                attempts = :attempts,
                                locked_at = NULL,
                                run_at = CURRENT_TIMESTAMP + (:delay_sec * INTERVAL '1 second'),
                                error_message = :err
                            WHERE id = :task_id
                        """), {
                            "attempts": next_attempts,
                            "delay_sec": delay_seconds,
                            "err": safe_err,
                            "task_id": task_id,
                        })
                        await session.commit()
                        print(f"      🔁 Tâche #{task_id} replanifiée dans {delay_seconds}s (tentative {next_attempts}/{MAX_ATTEMPTS}).")
                    else:
                        await session.execute(text("""
                            UPDATE task_queue
                            SET status = 'FAILED',
                                attempts = :attempts,
                                locked_at = NULL,
                                error_message = :err,
                                payload = jsonb_build_object('job_offer_id', CAST(:job_id AS BIGINT))
                            WHERE id = :task_id
                        """), {"attempts": next_attempts, "err": safe_err, "job_id": job_id, "task_id": task_id})
                        await session.commit()
                        print(f"      ❌ Tâche #{task_id} marquée FAILED après {MAX_ATTEMPTS} tentatives.")

            except Exception as db_err:  # noqa: BLE001
                await session.rollback()
                print(f"      ❌ Erreur DB sur tâche #{task_id} : {db_err}")

        t_batch_total = time.perf_counter() - t_batch_start
        print(f"⚡ Batch de {len(tasks_to_call)} tâches terminé en ⏱️ {t_batch_total:.2f}s !\n")
        return len(tasks_data)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Worker asynchrone d'enrichissement IA & surveillance en couches.")
    parser.add_argument("--batch-size", type=int, default=5, help="Nombre de tâches traitées par lot.")
    parser.add_argument("--drain", action="store_true", help="Boucle jusqu'à vider la file PENDING.")
    parser.add_argument("--l2-sample-rate", type=float, default=None, help="Taux d'audit Couche 2 (0.0 à 1.0).")
    parser.add_argument("--concurrency", type=int, default=1, help="Appels LLM simultanés max (1 recommandé sur tier gratuit).")
    parser.add_argument("--delay", type=float, default=1.1, help="Pause en secondes entre appels pour respecter le rate limit.")
    args = parser.parse_args()

    print("🚀 Démarrage du Worker IA + Layered Oversight...")
    total = 0
    while True:
        count = await process_enrichment_queue(
            batch_size=args.batch_size,
            l2_sample_rate=args.l2_sample_rate,
            concurrency=args.concurrency,
            request_delay_sec=args.delay,
        )
        total += count
        if not args.drain or count == 0:
            break
    if total == 0:
        print("💤 Aucune tâche d'enrichissement en attente dans 'task_queue'.")
    else:
        print(f"🏁 Total de {total} tâche(s) traitée(s).")


if __name__ == "__main__":
    asyncio.run(main())
