import argparse
import asyncio
import time
from datetime import UTC, datetime

from sqlalchemy import select

from app.batch.adapters.greenhouse import GreenhouseAdapter
from app.batch.pipeline import reconcile_crawl_run
from app.core.config import settings
from app.core.db import AsyncSessionLocal
from app.models.company import CompanySource
from app.models.crawl_run import CrawlRun


async def run_crawl_for_tenant(tenant: str = "cloudflare", max_enqueue: int | None = None) -> None:
    """
    Orchestrateur d'ingestion pour une entreprise donnée :
    1. Récupère la configuration en BDD
    2. Enregistre le run d'audit en RUNNING
    3. Exécute l'aspiration via l'adaptateur ATS
    4. Déclenche la réconciliation en cas de succès
    """
    enqueue_limit = settings.MAX_ENQUEUE_PER_RUN if max_enqueue is None else max_enqueue
    now = datetime.now(UTC)
    print(f"\n🚀 Démarrage du crawl d'ingestion pour le tenant : '{tenant}' (max_enqueue={enqueue_limit})...")

    async with AsyncSessionLocal() as session:
        stmt = select(CompanySource).where(
            CompanySource.tenant_identifier == tenant,
            CompanySource.ats_type == "GREENHOUSE",
            CompanySource.is_active.is_(True),
        )
        result = await session.execute(stmt)
        source = result.scalar_one_or_none()

        if not source:
            print(f"❌ Aucune source active trouvée en base pour le tenant '{tenant}'.")
            print("💡 Astuce : Exécute 'python -m scripts.seed' au préalable.")
            return

        crawl_run = CrawlRun(
            company_source_id=source.id,
            status="RUNNING",
            started_at=now,
        )
        session.add(crawl_run)
        await session.commit()
        await session.refresh(crawl_run)
        print(f"📋 Journal d'audit créé (CrawlRun ID: {crawl_run.id})")

        adapter = GreenhouseAdapter()
        t_total_start = time.perf_counter()
        try:
            t0 = time.perf_counter()
            jobs = await adapter.fetch_all_jobs(source.tenant_identifier, source.api_base_url)
            t_fetch = time.perf_counter() - t0
            print(f"📥 {len(jobs)} offres récupérées depuis l'API Greenhouse en ⏱️ {t_fetch:.2f}s.")

            crawl_run.status = "SUCCESS"
            crawl_run.offers_found_count = len(jobs)
            crawl_run.finished_at = datetime.now(UTC)
            await session.commit()

            print("⚙️ Réconciliation des offres en cours...")
            t1 = time.perf_counter()
            await reconcile_crawl_run(session, crawl_run.id, source.id, jobs, max_enqueue=enqueue_limit)
            t_reconcile = time.perf_counter() - t1
            print(f"✨ Crawl et réconciliation terminés en ⏱️ {t_reconcile:.2f}s.")

            t_total = time.perf_counter() - t_total_start
            print(f"🏁 Durée totale du cycle ({tenant}) : ⏱️ {t_total:.2f}s.")

        except Exception as e:  # noqa: BLE001
            print(f"❌ Échec critique lors du crawl ({tenant}) : {e}")
            crawl_run.status = "FAILED"
            crawl_run.error_message = str(e)
            crawl_run.finished_at = datetime.now(UTC)
            await session.commit()


async def run_crawl_all(max_enqueue: int | None = None) -> None:
    """Lance le crawl séquentiellement sur toutes les sources Greenhouse actives."""
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            select(CompanySource.tenant_identifier)
            .where(CompanySource.ats_type == "GREENHOUSE", CompanySource.is_active.is_(True))
            .order_by(CompanySource.id.asc())
        )
        tenants = [row[0] for row in res.fetchall()]

    if not tenants:
        print("❌ Aucune source Greenhouse active. Exécute 'python -m scripts.seed'.")
        return

    for tenant in tenants:
        await run_crawl_for_tenant(tenant=tenant, max_enqueue=max_enqueue)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingestion ATS Greenhouse et réconciliation PostgreSQL.")
    parser.add_argument("--tenant", default="all", help="Identifiant tenant (ex: cloudflare) ou 'all'.")
    parser.add_argument("--max-enqueue", type=int, default=None, help="Nombre max de tâches LLM enfilées par tenant.")
    args = parser.parse_args()

    if args.tenant == "all":
        asyncio.run(run_crawl_all(max_enqueue=args.max_enqueue))
    else:
        asyncio.run(run_crawl_for_tenant(tenant=args.tenant, max_enqueue=args.max_enqueue))
