import hashlib
import re
from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

_WHITESPACE_RE = re.compile(r"\s+")

class StandardJob(BaseModel):
    """
    Format pivot universel d'une offre d'emploi.
    Tous les adaptateurs ATS doivent obligatoirement convertir
    leurs données brutes vers ce contrat strict.
    """
    requisition_id: str
    title: str
    source_url: str
    location: str | None = None
    contract_type: str | None = None
    published_at: date | None = None
    
    workplace_type: str | None = None
    job_category: str | None = None
    industry_domain: str | None = None
    
    # Le texte complet de l'offre : conservé en mémoire pour analyse/hash,
    # mais masqué dans les prints console (repr=False) et JAMAIS persisté en base SQL.
    text_content: str = Field(repr=False)
    # L'empreinte numérique SHA-256 (calculée automatiquement)
    text_sha256: str = ""

    @model_validator(mode="after")
    def compute_sha256(self) -> "StandardJob":
        """
        Normalise le texte brut (supprime les espaces et retours à la ligne superflus)
        et génère son empreinte cryptographique SHA-256 unique.
        """
        if not self.text_sha256 and self.text_content:
            normalized_text = _WHITESPACE_RE.sub(" ", self.text_content).strip()
            self.text_sha256 = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
        return self

class JobOfferOut(BaseModel):
    """Fiche de poste standardisée renvoyée par l'API aux étudiants et au widget."""
    id: int
    company_source_id: int
    ats_requisition_id: str
    title: str
    normalized_role: str | None = None
    experience_level: str | None = None
    location: str | None = None
    contract_type: str | None = None
    workplace_type: str | None = None
    job_category: str | None = None
    industry_domain: str | None = None
    source_url: str
    published_at: date | None = None
    first_seen_at: datetime
    last_seen_at: datetime

    # Permet à Pydantic v2 de lire directement les attributs des objets SQLAlchemy (anciennement orm_mode = True)
    model_config = {
        "from_attributes": True
    }


class JobListResponse(BaseModel):
    """Enveloppe paginée pour les listes d'offres."""
    total: int
    limit: int
    offset: int
    items: list[JobOfferOut]