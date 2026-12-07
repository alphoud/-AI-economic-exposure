from abc import ABC, abstractmethod
from typing import List
from app.schemas.job import StandardJob


class BaseATSAdapter(ABC):
    """
    Classe de base abstraite (contrat d'interface) pour tous les adaptateurs ATS.
    Chaque adaptateur (Greenhouse, Workday, etc.) doit obligatoirement hériter
    de cette classe et implémenter la méthode 'fetch_all_jobs'.
    """

    @abstractmethod
    async def fetch_all_jobs(self, tenant: str, base_url: str) -> List[StandardJob]:
        """
        Récupère l'intégralité des offres d'emploi actives d'un tenant.
        
        Règle d'or : Ne jamais appliquer de filtre artificiel (ex: limit=10)
        afin de ne pas fausser le calcul des offres absentes lors de la réconciliation.
        """
        pass