# Roadmap Définitive V3.2 : Plateforme d'Intelligence Marché de l'Emploi & Alternative Data

Ce document définit la feuille de route stratégique, technique et opérationnelle consolidée du projet.

---

## 1. Modèle Économique & Cible Utilisateur

### A. Le Modèle B2B2C Écoles & Career Centers (Priorité Absolue)
- **Le Client Payant :** Les écoles d'ingénieurs et de commerce (Career Centers / Relations Entreprises).
- **Le Produit Vendu :** Une licence annuelle pour l'intégration du **Widget autonome (`/widget/[orgSlug]`)** sur leur intranet étudiant et l'accès à un tableau de bord analytique des compétences réelles demandées sur le marché.
- **Accès Étudiant :** 100 % gratuit pour les étudiants inscrits avec leur adresse email d'école (`@ecole.fr`).
- **Suppression des micro-crédits :** Les systèmes de crédits à l'acte et de paiement Stripe pour les étudiants sont supprimés du MVP afin de simplifier radicalement l'architecture et d'aligner le produit sur son vrai modèle de financement.

### B. Distribution 100 % Web & Iframe Découplée
- Interface responsive **Next.js 15 (App Router)** + route d'intégration compacte `/widget/[orgSlug]`.
- En-tête HTTP `Content-Security-Policy: frame-ancestors` géré dynamiquement par Next.js (autorisant uniquement les intranets de l'école cliente).
- Widget public ou signé par jeton d'organisation, totalement indépendant des cookies tiers.
- Installation mobile directe via le navigateur sous forme de **Progressive Web App (PWA)**, sans passer par les app stores.

---

## 2. Principes Fondamentaux de Données & Ingestion

1. **La Constitution du Patrimoine de Données au Plus Tôt :**
   - L'historique d'embauche par entreprise n'existant pas dans l'Open Data public, la collecte quotidienne commence immédiatement dès la validation de la Tranche 1.
   - **Infrastructure 24/7 :** Dès la fin de la Tranche 1 validée en local, le pipeline d'ingestion est déployé sur un mini VPS (Hetzner, ~4 €/mois) avec un cron quotidien et des sauvegardes `pg_dump` externes. Ton PC portable personnel n'a pas besoin de rester allumé.
2. **Priorité aux ATS des Entreprises Cibles Réelles :**
   - Un recensement des 30 entreprises les plus ciblées par les étudiants (Banques, ESN, Conseil, Big Tech) détermine l'ordre d'implémentation (ex: Greenhouse pour les scale-ups tech, Workday pour les grands groupes).
3. **Respect de la Propriété Intellectuelle (Zéro texte brut) :**
   - Interdiction formelle de stocker `description_raw`.
   - On ne stocke que les données dérivées (compétences ESCO, rôle normalisé, localisation, contrat), le JSON structuré du LLM, et le hash SHA-256 du texte brut après normalisation HTML pour détecter les modifications d'offres sans violer les droits d'auteur.
4. **Audit des Crawls, Concurrence & Clôture Sécurisée :**
   - Verrou exclusif `pg_try_advisory_lock` pour éviter les exécutions concurrentes.
   - Table d'audit `crawl_runs` avec statuts `RUNNING`, `SUCCESS`, `FAILED`, `ANOMALY`.
   - Clôture d'une offre uniquement après **3 absences consécutives ET plus de 72h réelles** (`last_seen_at < now() - INTERVAL '72 hours'`), en datant la clôture à `last_seen_at`.
   - Journalisation de tous les événements dans `offer_events` (`APPEARED`, `CHANGED`, `CLOSED`, `REOPENED`).
   - Le premier crawl (`is_baseline = TRUE`) ne déclenche **aucune alerte email**.
5. **Architecture Modulaire sous Namespace Racine (`backend/app/`) & Alembic :**
   - Séparation stricte sous `backend/app/` : `app/api` (Webapp FastAPI pure), `app/batch` (crawlers, réconciliation & pipeline d'ingestion), `app/core` (config .env & DB async), `app/models` et `app/schemas`.
   - Migrations officielles **Alembic dès le Jour 1** et tests automatisés `backend/tests/` (pytest).
6. **Environnement Hôte & Docker :**
   - Développement sous **WSL2 (Ubuntu 24.04 LTS)** avec stockage dans `/home/<user>/...` pour la vitesse ext4 et le support CUDA RTX 4060.
   - Conteneur Python basé sur **`python:3.11-slim`** (glibc) pour une installation instantanée des dépendances C.
7. **Stratégie d'Intelligence Artificielle & Séries Temporelles :**
   - **Phase 1 (Immédiate) :** Démarrer l'ingestion au plus tôt pour nourrir PostgreSQL en continu.
   - **Phase 2 (M+3 à M+6) :** L'entraînement des modèles de prédiction de séries temporelles (**Amazon Chronos**, **Meta Prophet**) sur `daily_stats` est activé une fois qu'un historique suffisant et statistiquement représentatif est constitué (évitant le bruit sur de courtes durées).
   - Extraction des compétences via LLM Cloud (Gemini Flash-Lite / Pydantic) et embeddings **ESCO** / **JobBERT**.

---

## 3. Phasage Opérationnel Révisé (6 Semaines de Développement)

```
S1 : Tranche 1 - Socle PostgreSQL 16 + Alembic + Pipeline de Réconciliation + Adaptateur Greenhouse
S2 : Tranche 2 - Normalisation ESCO + Extraction LLM Cloud + Déploiement Cron VPS 24/7 (Collecte continue)
S3 : Tranche 3 - Couche Macro (API France Travail) & Table daily_stats (Fenêtre J-3)
S4 : Tranche 4 - Authentification Étudiante (@ecole.fr), Watchlists & RGPD
S5 : Tranche 5 - Le Widget Embarquable (/widget/[orgSlug] avec CSP Next.js) & Worker d'Alertes Email
S6 : Tranche 6 - Déploiement Frontend & Pilote Écoles auprès du Career Center
```

---

## 4. Backlog Priorisé : Durcissement & Production (V3.3+)
1. **Sécurité & Authentification (P1) :** Hachage Argon2id (`pwdlib`), vérification d'email par lien signé unique, rate-limiting sur l'authentification (`slowapi`).
2. **Résilience Ingestion ATS (P1) :** Politique de retry avec backoff exponentiel (`tenacity` sur HTTPX) et circuit breaker en cas de statut 429.
3. **API & Performance (P2) :** Pagination par curseur/keyset sur `GET /api/v1/jobs`.
4. **Ops & Sauvegardes (P2) :** `pg_dump` chiffré quotidien vers stockage objet distant (S3/GCS) avec rétention 30 jours, garbage collector pour `task_queue` (purge après 14 jours), CI/CD GitHub Actions (lint, mypy, pytest).
5. **RGPD & Écoles (P2) :** Procédure d'export de données personnelles et suppression de compte étudiant en 1 clic, DPA standardisé pour les écoles.
