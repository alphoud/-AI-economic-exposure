# Architecture Définitive du Projet : Job Market Intelligence (Version 3.2)

## 1. Vision & Modèle Économique (B2B2C Écoles & Career Centers)
- **Cible :** Écoles d'ingénieurs, de commerce et Career Centers.
- **Produit :** Licence annuelle pour l'intégration du **Widget autonome (`/widget/[orgSlug]`)** sur leur intranet et accès aux tableaux de bord de compétences réelles.
- **Accès Étudiants :** 100% gratuit avec leur adresse email institutionnelle (`@ecole.fr`). Aucun système de micro-crédits ni de paiement Stripe.
- **Distribution :** 100% Web (Next.js 15 responsive + route iframe `/widget/[orgSlug]` sécurisée par CSP `frame-ancestors` émis par Next.js).

---

## 2. Découpage Modulaire d'Entreprise sous Namespace Racine (`backend/app/`)

Le backend adopte une architecture industrielle stricte sous le namespace racine `app/` pour garantir des imports absolus sans collision :

```text
job_scrapping/
├── backend/
│   ├── pyproject.toml              <-- Fichier officiel de configuration Python (PEP 621)
│   ├── Dockerfile                  <-- Un seul Dockerfile multi-usage (Web ou Worker)
│   ├── alembic/                    <-- Migrations de base de données (Alembic dès le Jour 1)
│   │   ├── env.py
│   │   └── versions/
│   ├── alembic.ini
│   │
│   ├── app/                        <-- LE NAMESPACE RACINE (Résout 100% des imports)
│   │   ├── core/                   <-- CONFIGURATION & DB (Équivalent du "common")
│   │   │   ├── config.py           <-- Paramètres .env (Pydantic Settings)
│   │   │   └── db.py               <-- Session async PostgreSQL (SQLAlchemy 2.0)
│   │   │
│   │   ├── models/                 <-- TABLES SQLALCHEMY PARTAGÉES (3NF stricte)
│   │   │   ├── __init__.py         <-- Découverte automatique des modèles pour Alembic
│   │   │   ├── base.py             <-- Classe DeclarativeBase partagée
│   │   │   ├── organization.py     <-- Écoles & CSP iframe
│   │   │   ├── company.py          <-- Tables companies et company_sources
│   │   │   ├── crawl_run.py        <-- Table crawl_runs (statut ANOMALY inclus)
│   │   │   ├── job_offer.py        <-- Table job_offers (cycle de vie, text_sha256)
│   │   │   ├── skill.py            <-- Compétences ESCO & Aliases
│   │   │   ├── daily_stats.py      <-- Séries temporelles
│   │   │   └── task_queue.py       <-- File de messages asynchrone PostgreSQL (SKIP LOCKED)
│   │   │
│   │   ├── schemas/                <-- SCHÉMAS PYDANTIC PARTAGÉS
│   │   │   ├── job.py              <-- Modèle StandardJob (avec validation et normalisation sha256)
│   │   │   └── widget.py           <-- DTOs exposés au widget
│   │   │
│   │   ├── api/                    <-- LA "WEBAPP" (FastAPI pur, zéro scraping)
│   │   │   ├── main.py             <-- Application FastAPI instanciée & OpenAPI Swagger
│   │   │   ├── deps.py             <-- Injection de dépendance DB (Depends(get_db))
│   │   │   └── v1/
│   │   │       ├── api.py          <-- Routeur central v1
│   │   │       └── endpoints/
│   │   │           ├── jobs.py     <-- GET /api/v1/jobs
│   │   │           └── widget.py   <-- GET /api/v1/widget/summary
│   │   │
│   │   └── batch/                  <-- LE "BATCH" (Ingestion & Background)
│   │       ├── adapters/           <-- BaseATSAdapter, GreenhouseAdapter, etc.
│   │       │   ├── base.py
│   │       │   └── greenhouse.py
│   │       ├── pipeline.py         <-- Réconciliation des 72h, verrou et statut ANOMALY
│   │       ├── extractor.py        <-- (Tranche 2) Extraction LLM Cloud & tokens ESCO
│   │       ├── worker.py           <-- Worker asynchrone découplé (task_queue SKIP LOCKED)
│   │       └── run_crawl.py        <-- Script d'exécution autonome pour le cron
│   │
│   ├── scripts/                    <-- OUTILLAGE & SCRIPTS DE SEED
│   │   └── seed.py                 <-- Insertion de l'entreprise cible initiale (Cloudflare)
│   │
│   └── tests/                      <-- TESTS AUTOMATISÉS PYTEST
│       ├── conftest.py             <-- Fixtures DB isolée (job_market_test + NullPool) & mocks
│       ├── test_adapters.py        <-- Test de l'adaptateur Greenhouse (mocké)
│       ├── test_extractor.py       <-- Test du nettoyage HTML et JobExtractor (mocké)
│       ├── test_pipeline.py        <-- Test de la réconciliation (UNNEST, seuil 50%, 72h, clôture)
│       ├── test_worker.py          <-- Test du worker task_queue (purge, backoff 503)
│       └── test_api.py             <-- Test des endpoints FastAPI (/api/v1/jobs)
│
├── frontend/                       <-- Next.js 15 (Dashboard + Widget)
│   └── src/app/
│       ├── (dashboard)/            <-- Dashboard web étudiant
│       └── widget/
│           └── [orgSlug]/          <-- Route iframe avec CSP géré côté Next.js
│
├── docs/                           <-- Documentation & ADR (engineering_decisions.md)
├── docker-compose.yml              <-- Postgres 16 + Adminer
├── .env                            <-- Variables locales réelles (ignoré par git)
├── .env.example                    <-- Modèle documenté des variables d'environnement
├── .gitignore                      <-- Fichiers ignorés (.venv, __pycache__, node_modules)
└── CLAUDE.md                       <-- Constitution immuable du projet
```

---

## 3. Backlog Priorisé : Durcissement & Production (V3.3+)
1. **Sécurité & Authentification (P1) :** Hachage Argon2id (`pwdlib`), vérification d'email par lien signé unique, rate-limiting sur l'authentification (`slowapi`).
2. **Résilience Ingestion ATS (P1) :** Politique de retry avec backoff exponentiel (`tenacity` sur HTTPX) et circuit breaker en cas de statut 429.
3. **API & Performance (P2) :** Pagination par curseur/keyset sur `GET /api/v1/jobs`.
4. **Ops & Sauvegardes (P2) :** `pg_dump` chiffré quotidien vers stockage objet distant (S3/GCS) avec rétention 30 jours, garbage collector pour `task_queue` (purge après 14 jours), CI/CD GitHub Actions (lint, mypy, pytest).
5. **RGPD & Écoles (P2) :** Procédure d'export de données personnelles et suppression de compte étudiant en 1 clic, DPA standardisé pour les écoles.
