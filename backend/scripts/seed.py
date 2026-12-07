import asyncio

from sqlalchemy import select

from app.core.db import AsyncSessionLocal
from app.models.company import Company, CompanySource

SEED_COMPANIES = [
    {
        "name": "Cloudflare",
        "sector": "Cloud & Cybersécurité",
        "logo_url": "https://www.cloudflare.com/img/logo-cloudflare-dark.svg",
        "tenant": "cloudflare",
    },
    {
        "name": "Stripe",
        "sector": "FinTech & Paiements",
        "logo_url": "https://stripe.com/img/v3/home/twitter.png",
        "tenant": "stripe",
    },
    {
        "name": "Airbnb",
        "sector": "Marketplace & Consumer Tech",
        "logo_url": "https://a0.muscache.com/airbnb/static/icons/apple-touch-icon-180x180.png",
        "tenant": "airbnb",
    },
    {
        "name": "Anthropic",
        "sector": "Frontier AI & Safety",
        "logo_url": "https://www.anthropic.com/images/icons/apple-touch-icon.png",
        "tenant": "anthropic",
    },
]


async def seed_initial_data() -> None:
    """
    Script idempotent d'initialisation des sources ATS publiques (Greenhouse).
    Couvre 4 secteurs distincts pour analyser les écarts d'exposition IA et de goulots humains.
    """
    print("🌱 Démarrage de l'initialisation des données (Seed multi-entreprises)...")

    async with AsyncSessionLocal() as session:
        for entry in SEED_COMPANIES:
            stmt = select(Company).where(Company.name == entry["name"])
            result = await session.execute(stmt)
            company = result.scalar_one_or_none()

            if not company:
                company = Company(
                    name=entry["name"],
                    sector=entry["sector"],
                    logo_url=entry["logo_url"],
                )
                session.add(company)
                await session.flush()

                source = CompanySource(
                    company_id=company.id,
                    ats_type="GREENHOUSE",
                    tenant_identifier=entry["tenant"],
                    api_base_url="https://boards-api.greenhouse.io",
                    country_code="GLOBAL",
                    is_active=True,
                    health_status="HEALTHY",
                )
                session.add(source)
                await session.commit()
                print(f"✅ {entry['name']} ({entry['sector']}) configurée — tenant Greenhouse: '{entry['tenant']}'")
            else:
                print(f"ℹ️ '{entry['name']}' existe déjà en base.")


if __name__ == "__main__":
    asyncio.run(seed_initial_data())
