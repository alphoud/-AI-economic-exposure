# Journal des Décisions d'Ingénierie (ADR) & Optimisations

Ce document consigne l'historique réel des problèmes rencontrés, des choix architecturaux (ADR) et des optimisations de performance implémentées au fil des tranches verticales.  
Il sert de **mémoire technique** pour relire le projet et d'**argumentaire structuré pour les entretiens d'ingénierie**.

---

## Vue d'ensemble : Trajectoire d'Optimisation Mesurée

| Étape | Problème constaté | Solution retenue | Impact |
| :--- | :--- | :--- | :--- |
| **Initial (Tranche 2 naive)** | Appels LLM séquentiels bloquants dans le crawler | *Mesuré avec `time.perf_counter()`* : ~45–50s pour 5 offres (~7s/appel IA vs ~15ms PostgreSQL) | Diagnostic factuel : 99 % du temps est de l'attente réseau/GPU LLM |
| **Opti 2 (Parallélisme)** | Boucle séquentielle `for` sur l'API Gemini | `asyncio.gather` + `asyncio.Semaphore(3)` | Temps du lot divisé par ~4 sans saturation de quota |
| **Opti 3 (Découplage)** | Le scraper attendait la fin de l'IA et crashait sur erreur `503` | Pattern Producteur/Consommateur via `task_queue` (`SKIP LOCKED`), purge du texte brut, `try/except` unitaire | Crawl redevenu rapide ; lot IA de 5 tâches exécuté en **5.79s** |
| **Opti 4 (Tokens LLM)** | HTML échappé Greenhouse (`&lt;div&gt;`, `style=...`) envoyé tel quel au LLM | Décodage `html.unescape` + suppression des balises HTML dans `extractor.py` (zéro troncature) | -30 % à -50 % de tokens envoyés, sans casser `text_sha256` ni perdre de mots |
| **Opti 5 (SQL & RAM)** | Syndrome N+1 (`498` upserts + `2*N` requêtes skills) et 3 `dict`/`set` redondants | SQL ensembliste `UNNEST` + un seul `dict` (`job_by_req`) en Python | De ~500+ allers-retours SQL à ~3 requêtes ; 3x moins de hachages SipHash |
| **Opti 6 & API/Index** | Chargement `JSONB` inutile sur `GET /api/v1/jobs`, `ILIKE '%...%'` en $O(N)$, index pollués par l'historique | Projection `load_only`, index partiels B-Tree (`closed_at IS NULL` / `PENDING`/`PROCESSING`), index GIN `pg_trgm` | Zéro désérialisation JSONB sur la liste ; recherches sous-chaînes indexées |

---

## ADR-001 — PostgreSQL 16 Unique (Zéro Redis au démarrage)
- **Contexte :** Besoin d'une base relationnelle ACID, d'un stockage JSON semi-structuré, et d'une file de tâches asynchrone pour découpler le scraping, l'enrichissement LLM et les futures alertes email.
- **Décision :** Utiliser uniquement **PostgreSQL 16** avec la table `task_queue` et le verrouillage non-bloquant `SELECT ... FOR UPDATE SKIP LOCKED`.
- **Justification (Entretien) :** Évite d'ajouter Redis/Celery à l'infrastructure tant que le débit reste de quelques milliers à dizaines de milliers de tâches/jour. Réduit la surface de panne, supprime la désynchronisation entre deux moteurs, et conserve les transactions ACID entre l'état métier (`job_offers`) et la file d'attente (`task_queue`).

---

## ADR-002 — Zéro Texte Brut Propriétaire & Purge Éphémère
- **Contexte :** Les descriptions d'offres appartiennent aux entreprises émettrices. Stocker `description_raw` en base expose à des risques juridiques et alourdit fortement le stockage.
- **Décision :**
  1. Calculer un hash **`text_sha256`** après normalisation des espaces (`StandardJob.compute_sha256`) pour détecter les modifications d'offres sans stocker le texte.
  2. Ne conserver durablement que les métadonnées structurées (`normalized_role`, `experience_level`, `llm_output_json`, `skills`, `source_url`).
  3. Lors du passage au worker découplé (`task_queue`), le texte transite temporairement dans `payload`, puis est **purgé immédiatement** (`payload = jsonb_build_object('job_offer_id', CAST(:job_id AS BIGINT))`) dès la fin du traitement (`COMPLETED` ou `FAILED` définitif après `MAX_ATTEMPTS`).

---

## ADR-003 — Réconciliation Blindée : Concurrence, Anomalie & Règle des 72h
- **Problème réel :** Un simple `DELETE` + `INSERT` détruit l'historique (`first_seen_at`). De plus, une panne partielle de l'ATS renvoyant 5 offres au lieu de 500 fermerait à tort 495 postes valides.
- **Mécanismes implémentés dans `backend/app/batch/pipeline.py` :**
  1. **Verrou exclusif `pg_try_advisory_lock(source_id)`** (libéré dans `finally` après `rollback()` sur exception) : empêche deux crawls simultanés sur une même source.
  2. **Détection d'anomalie (> 50 % avec plancher absolu à 15 offres)** calculée sur la médiane des 5 derniers runs `SUCCESS` : bloque la clôture si la source tombe en panne (`ANOMALY` / `DEGRADED`) et restaure `HEALTHY` automatiquement au retour à la normale.
  3. **Clôture temporelle stricte :** `consecutive_absent_count >= 3 AND last_seen_at < now - 72h`, avec `closed_at = last_seen_at`. Empêche les fermetures abusives en cas de relances manuelles multiples dans la même journée.

---

## ADR-004 — Discipline `asyncpg` : Mono-statements & `CAST` explicites
- **Incidents rencontrés :**
  1. `asyncpg` utilise le protocole binaire préparé de PostgreSQL : il rejette les chaînes SQL contenant plusieurs statements séparés par `;` dans un seul `execute()`. **Règle :** requêtes strictement mono-statement.
  2. Les fonctions SQL polymorphes (`jsonb_build_object`, `UNNEST`) reçoivent `VARIADIC "any"` ou des tableaux typés : PostgreSQL ne peut pas inférer le type d'un paramètre Python `$1` sans colonne cible directe (`could not determine data type of parameter $1`). **Règle :** toujours entourer les paramètres dynamiques d'un `CAST(:param AS TYPE)` explicite (`BIGINT`, `TEXT`, `JSONB`, `VARCHAR[]`, `DATE[]`).
  3. Avec SQLAlchemy 2.0 `AsyncEngine`, `engine.execute()` n'existe pas : toute exécution passe par `async with engine.begin() as conn:` ou `AsyncSessionLocal`.

---

## ADR-005 — Extraction IA Déterministe (Structured Output Pydantic)
- **Décision :** Utiliser le SDK officiel `google-genai` en mode asynchrone (`client.aio`), `temperature=0.0`, et décodage contraint par schéma JSON (`response_schema=LLMExtractionResult`) avec des Enums internationaux (`INTERNSHIP`, `APPRENTICESHIP`, `FULL_TIME`, `FIXED_TERM`, `FREELANCE`, `OTHER`).
- **Choix du modèle :** Modèles rapides et économiques de gamme Flash / Flash-Lite (ex: `gemini-3.5-flash-lite` / `gemini-4-hydrogen`), après comparaison coût/latence sur une tâche purement extractive.
- **Instructions système en anglais :** Réduit le nombre de tokens d'entrée et augmente le déterminisme du mapping vers les Enums canoniques, tout en conservant le résumé dans la langue d'origine de l'annonce.

---

## ADR-006 — Découplage Producteur/Consommateur, Résilience & Rate-Limiting
- **Problème réel :**
  1. Un appel LLM dure ~6–7s (latence réseau + inférence GPU). En séquentiel dans `run_crawl.py`, 5 offres bloquaient le crawl ~45–50s, et une erreur transitoire Google `503 UNAVAILABLE` faisait planter tout le processus en laissant des tâches bloquées en `PROCESSING`.
- **Décision (`backend/app/batch/pipeline.py` + `backend/app/batch/worker.py`) :**
  1. `pipeline.py` se contente d'enregistrer les besoins dans `task_queue` (avec garde-fou `WHERE NOT EXISTS` anti-doublon et plafond dev de 5 tâches/run).
  2. `worker.py` dépile par lots via `FOR UPDATE SKIP LOCKED`, récupère les verrous orphelins (`PROCESSING` > 5 min), vérifie que `llm_output_json IS NULL` avant d'appeler l'API, et lance jusqu'à 3 requêtes concurrentes (`asyncio.Semaphore(3)` + `asyncio.gather`).
  3. **Isolation transactionnelle :** chaque tâche est committée/rollbackée individuellement pour qu'une erreur SQL n'annule pas les succès voisins.
  4. **Backoff exponentiel :** sur erreur transitoire (`503`, `429`), replanification à `CURRENT_TIMESTAMP + 60s * 2^attempts` jusqu'à `MAX_ATTEMPTS = 3`.

---

## ADR-007 — Nettoyage HTML Sans Troncature (`extractor.py`)
- **Arbitrage clé :** Nous avons **volontairement refusé la troncature fixe à 3 000 caractères**, car la position des compétences varie selon le template ATS de chaque entreprise (certaines placent la présentation générale au début, les prérequis techniques à la fin).
- **Solution :** `_clean_job_html()` dans `backend/app/batch/extractor.py` décode les entités HTML (`html.unescape`) et supprime uniquement les balises de mise en page (`<div class=...>`, `<span style=...>`) tout en ignorant les signes `<` mathématiques (`r"</?[a-zA-Z!][^>]*>"`).
- **Conséquence critique :** Ce nettoyage est fait **dans `extractor.py` et jamais avant `StandardJob.compute_sha256`**, afin de ne pas modifier brutalement le `text_sha256` de toutes les offres déjà en base.

---

## ADR-008 — Complexité Algorithmique, Cache CPU & SQL Ensembliste (`UNNEST`)
- **Côté Base de Données (Élimination du N+1) :**
  - Remplacement de la boucle de 498 `INSERT INTO job_offers` séquentiels et de la boucle `2*N` dans `persist_job_skills` par des requêtes ensemblistes `UNNEST(CAST(:arr AS TYPE[]))` (dédupliquées par `requisition_id` / nom de compétence pour éviter l'erreur PostgreSQL *`ON CONFLICT DO UPDATE command cannot affect row a second time`*).
  - Réduit ~500+ allers-retours TCP à ~3 requêtes SQL par crawl.
- **Côté Python (Complexité Réelle vs Théorique des Tables de Hachage) :**
  - En CPython, un `dict`/`set` a un coût réel souvent sous-estimé à grande échelle : calcul **SipHash-1-3** en $O(L)$ sur chaque `str`, facteur de charge ~2/3 (mémoire vide), et **cache misses CPU** (L1/L2/L3 $\rightarrow$ DRAM) sur les pointeurs dispersés, contrairement aux tableaux contigus (`list`).
  - Dans `pipeline.py`, nous avons remplacé 3 tables de hachage redondantes sur les mêmes clés (`active_ids` set, `unique_jobs` dict, `job_by_req` dict) par **un seul `dict` (`job_by_req`)**, dont on extrait `active_ids = list(job_by_req.keys())` et `unique_jobs = list(job_by_req.values())`.
  - **Complexité spatiale :** Traitement par entreprise dans une portée locale libérée après le `UNNEST`, évitant de cumuler en RAM des dizaines de milliers de `text_content` (~20 Ko/offre).

---

## ADR-009 — Optimisation API (`load_only`) & Indexation Avancée PostgreSQL
- **Projection stricte ORM (`backend/app/api/v1/endpoints/jobs.py`) :**
  - `GET /api/v1/jobs` utilisait `select(JobOffer)`, forçant PostgreSQL et SQLAlchemy à lire et désérialiser la colonne lourde `llm_output_json` (`JSONB`) sur 50 offres par page alors que le schéma de réponse `JobOfferOut` ne l'expose pas.
  - Ajout de `load_only(...)` sur les 13 colonnes exactes de `JobOfferOut` et factorisation des filtres entre `SELECT` et `COUNT`.
- **Indexation sélective (Migration Alembic `f37b1e1d9333`) :**
  - **Index partiels B-Tree :** `idx_job_offers_active_last_seen (last_seen_at DESC WHERE closed_at IS NULL)` et `idx_task_queue_active (task_type, status, run_at WHERE status IN ('PENDING', 'PROCESSING'))` afin de garder les arbres minuscules en RAM malgré la croissance de l'historique archivé.
  - **Index inversés GIN Trigramme (`pg_trgm`) :** `idx_job_offers_location_trgm`, `idx_job_offers_category_trgm`, `idx_job_offers_title_trgm` (actifs uniquement) pour résoudre `ILIKE '%mot%'` sans Sequential Scan $O(N)$.
  - **Choix de sélectivité :** Pas d'index trigramme sur `workplace_type` (trop faible cardinalité : ~3 valeurs distinctes).

---

## ADR-010 — Stratégie de Tests Automatisés Isolés (`job_market_test` + `NullPool`)
- **Problème réel :**
  1. Exécuter des tests d'intégration `pytest` qui insèrent/modifient des lignes sur la base locale `job_market_db` polluerait ou détruirait les données historiques déjà crawlées.
  2. Avec `pytest-asyncio` (mode `function` par défaut) et un pool SQLAlchemy persistant, `asyncpg` lève `RuntimeError: got Future attached to a different loop` entre deux tests successifs.
  3. Sur une base fraîche de test, `Base.metadata.create_all` échoue sur les index `gin_trgm_ops` si `CREATE EXTENSION pg_trgm` n'a pas été exécuté au préalable.
- **Décision (`backend/tests/conftest.py` + `backend/pyproject.toml`) :**
  1. Configurer `asyncio_default_fixture_loop_scope = "function"` dans `pyproject.toml` (supprime le warning de dépréciation).
  2. Créer automatiquement une base dédiée **`job_market_test`** dans le même conteneur PostgreSQL, activer `pg_trgm` avant `create_all`, et nettoyer les tables dynamiquement (`Base.metadata.sorted_tables`) avec `TRUNCATE ... RESTART IDENTITY CASCADE` avant chaque test.
  3. Utiliser **`NullPool`** dans la fixture de test pour garantir que chaque test crée et ferme proprement ses connexions dans son propre `event loop`.
- **Couverture implémentée :**
  - `test_adapters.py` : parsing Greenhouse nominal + cas limites (`On-site`, `offices` vide, date invalide).
  - `test_extractor.py` : nettoyage HTML `_clean_job_html` (`< 3 ans` préservé), Structured Output Pydantic et propagation d'erreur `503` (Gemini mocké).
  - `test_pipeline.py` : déduplication `UNNEST`, plafond d'enfilement + `WHERE NOT EXISTS` anti-doublon, garde-fou `ANOMALY`, cycle 3 absences + 72h + `REOPENED`, et `persist_job_skills` ensembliste.
  - `test_worker.py` : enrichissement + purge stricte de `text_content`, court-circuit si `llm_output_json` déjà présent, backoff exponentiel sur `503` et purge finale à `MAX_ATTEMPTS = 3`.
  - `test_api.py` : pagination, exclusion des offres closes et filtres (`?location=...&workplace_type=...`) sur `job_market_test` via `app.dependency_overrides[get_db]`.

---

## ADR-011 — Deux Bugs Critiques Détectés par la Suite de Tests (J1 de Validation)
Dès sa première exécution, la suite `test_pipeline.py` + `test_worker.py` a révélé **deux bugs silencieux** qui existaient en production :
1. **`REOPENED` jamais journalisé dans `pipeline.py` :** Dans PostgreSQL, `INSERT ... ON CONFLICT DO UPDATE SET closed_at = NULL ... RETURNING (closed_at IS NOT NULL)` évalue `RETURNING` sur la ligne **après** mise à jour (`closed_at` vaut déjà `NULL`, donc `was_closed` était toujours `False`). **Correction :** capturer les `ats_requisition_id` actuellement fermés par un `SELECT` ciblé juste avant l'upsert `UNNEST` (protégé par `pg_try_advisory_lock`).
2. **Piège `JSONB` SQLAlchemy (`'null'::jsonb` vs `SQL NULL`) :** Par défaut dans SQLAlchemy, `JSONB` a `none_as_null=False` : passer `None` en Python via l'ORM insère la valeur JSON `'null'::jsonb` qui satisfait `IS NOT NULL` en SQL ! Résultat : `worker.py` croyait l'offre déjà enrichie et sautait l'appel IA. **Correction :** `JSONB(none_as_null=True)` sur `JobOffer.llm_output_json` + garde-fou défensif `AND llm_output_json != 'null'::jsonb` dans `worker.py`.
