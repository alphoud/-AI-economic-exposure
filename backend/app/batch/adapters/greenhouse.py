from typing import List
from datetime import datetime
import httpx
from app.batch.adapters.base import BaseATSAdapter
from app.schemas.job import StandardJob

WORKPLACE_KEYWORDS = ("hybrid", "remote", "on-site", "onsite")

class GreenhouseAdapter(BaseATSAdapter):
    """
    Adaptateur pour les portails de recrutement propulsés par Greenhouse.
    Interroge l'endpoint public JSON avec content=true pour récupérer les descriptions.
    """

    async def fetch_all_jobs(self, tenant: str, base_url: str) -> List[StandardJob]:
        url = f"{base_url.rstrip('/')}/v1/boards/{tenant}/jobs?content=true"
        headers = {
            "User-Agent": "JobMarketIntelligence/1.0 (+https://github.com/alphoud/job-scrapping; contact@ecole.fr)"
        }

        # Timeout de 15 secondes pour être résilient aux variations réseau
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status() # Lève une exception si l'API répond 404, 500, etc.
            data = response.json()

        jobs: List[StandardJob] = []
        for item in data.get("jobs", []):
            # 1. Régime de travail (workplace_type) normalisé pour éviter les dépassements VARCHAR(50)
            location_data = item.get("location") or {}
            raw_loc = (location_data.get("name") or "").strip()
            raw_loc_lower = raw_loc.lower()
            workplace_type = None
            if any(k in raw_loc_lower for k in WORKPLACE_KEYWORDS):
                if len(raw_loc) <= 25:
                    workplace_type = raw_loc
                elif "hybrid" in raw_loc_lower:
                    workplace_type = "Hybrid"
                elif "remote" in raw_loc_lower:
                    workplace_type = "Remote"
                else:
                    workplace_type = "On-site"

            # 2. Vrai lieu physique (location) depuis la liste des bureaux (offices)
            offices = item.get("offices", [])
            if offices:
                real_location = ", ".join(
                    name for o in offices if (name := o.get("name"))
                )
            else:
                real_location = raw_loc if (workplace_type is None or len(raw_loc) > 25) else None

            if real_location:
                real_location = real_location[:150]

            # 3. Famille de métier (job_category) depuis departments
            departments = item.get("departments", [])
            job_category = departments[0].get("name") if departments else None
            if job_category:
                job_category = job_category[:100]

            # 4. Date de publication
            first_pub_str = item.get("first_published")
            published_date = None
            if first_pub_str:
                try:
                    published_date = datetime.fromisoformat(first_pub_str.replace("Z", "+00:00")).date()
                except ValueError:
                    published_date = None

            jobs.append(StandardJob(
                requisition_id=str(item["id"])[:150],
                title=item.get("title", "").strip()[:255],
                location=real_location or None,
                workplace_type=workplace_type[:50] if workplace_type else None,
                job_category=job_category,
                published_at=published_date,
                source_url=item.get("absolute_url", ""),
                text_content=item.get("content", ""),
            ))

        return jobs