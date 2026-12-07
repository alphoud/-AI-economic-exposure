import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from app.api.v1.endpoints.analytics import (
    get_enriched_offer_detail,
    get_labor_exposure_analytics,
    get_oversight_analytics,
)
from app.core.db import AsyncSessionLocal

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "frontend" / "public" / "data" / "snapshot.json"


async def export_snapshot() -> None:
    """Exporte les agrégats réels (Exposition IA + Oversight) et détails d'offres pour le mode démo statique."""
    async with AsyncSessionLocal() as session:
        exposure = await get_labor_exposure_analytics(company=None, category=None, db=session)
        oversight = await get_oversight_analytics(db=session)

        offer_details = {}
        for offer in exposure.offers:
            detail = await get_enriched_offer_detail(job_id=offer.id, db=session)
            offer_details[str(offer.id)] = detail.model_dump(mode="json")

    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "exposure": exposure.model_dump(mode="json"),
        "oversight": oversight.model_dump(mode="json"),
        "offer_details": offer_details,
    }

    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"📦 Snapshot exporté : {SNAPSHOT_PATH} ({exposure.enriched_offers_count} offres enrichies)")

    print("\n=== RÉSUMÉ EMPIRIQUE (POUR README) ===")
    print(f"- Offres actives crawlées : {exposure.total_active_offers}")
    print(f"- Offres enrichies & auditées : {exposure.enriched_offers_count} ({exposure.total_tasks_analyzed} tâches atomiques)")
    print(f"- Exposition IA moyenne : {exposure.avg_ai_exposure:.3f}")
    print(f"- Ratio tâches goulots humains : {exposure.avg_bottleneck_ratio * 100:.1f}%")
    print(f"- Ratio automatisation / augmentation : {exposure.avg_automation_ratio * 100:.1f}% / {exposure.avg_augmentation_ratio * 100:.1f}%")
    print(f"- Layer-1 Pass Rate : {oversight.layer1_pass_rate * 100:.1f}%")
    print(f"- Layer-2 Trigger Rate : {oversight.layer2_trigger_rate * 100:.1f}%")
    print(f"- Revision Rate : {oversight.revision_rate * 100:.1f}%")
    print(
        f"- Skill Grounding (avant -> après) : "
        f"{oversight.avg_initial_skill_grounding * 100:.1f}% -> {oversight.avg_final_skill_grounding * 100:.1f}% "
        f"({oversight.total_hallucinated_skills_dropped} skills hallucinés purgés)"
    )


if __name__ == "__main__":
    asyncio.run(export_snapshot())
