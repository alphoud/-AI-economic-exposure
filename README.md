# Labor Exposure & Layered Oversight Intelligence

> **Production-grade ATS job-market intelligence pipeline combining Task-Level AI Economic Exposure (Anthropic 2026) and Two-Layer Agent Oversight (OpenAI / DeepMind 2026).**

Instead of building a thin LLM wrapper over synthetic data, this project extends an asynchronous **PostgreSQL 16 (3NF, zero-Redis, zero-raw-text)** recruitment ingestion platform with two tightly coupled 2026 AI research paradigms:

1. **Task-Level AI Exposure & Human Bottlenecks (Anthropic 2026)** — Decomposes live ATS job postings into 3–6 atomic tasks, classifies each task as `AUTOMATION`, `AUGMENTATION`, or `HUMAN_BOTTLENECK` (`ACCOUNTABILITY_COMPLIANCE`, `STAKEHOLDER_NEGOTIATION`, `AMBIGUOUS_JUDGMENT`, `PHYSICAL_OR_CLASSIFIED`), and computes aggregate exposure/bottleneck indices **deterministically** from the decomposed tasks rather than trusting a holistic LLM score.
2. **Two-Layer Independent Agent Oversight (OpenAI / DeepMind 2026)** — Audits every primary extraction **in-memory before raw-text purge** through:
   - **Layer 1 (Deterministic Guardrails, ~0 ms, $0)** : lexical skill grounding against the raw posting, contract ↔ seniority consistency (`INTERNSHIP` ⇒ `JUNIOR`), rubric score bounds, decomposition completeness, and anti-verbatim IP leak checks (`>= 12` contiguous words).
   - **Layer 2 (Independent LLM Monitor)** : triggered on 100% of Layer-1 flags plus reproducible calibration sampling; audits subtle hallucinations and score bias using a distinct/stronger model (`mistral-medium-latest` or `gemini-3.5-flash-lite`, with automatic cross-provider monitoring when both keys are configured), bounded tail latency, and mandatory **post-revision Layer-1 re-verification** before committing skills into 3NF tables.

---

## System Architecture

```mermaid
flowchart TD
    ATS["Live Greenhouse ATS Boards<br/>(Cloudflare · Stripe · Airbnb · Anthropic)"] --> Adapt["GreenhouseAdapter<br/>(HTTPX async + normalization)"]
    Adapt --> Reconcile["reconcile_crawl_run()<br/>pg_try_advisory_lock · UNNEST upsert<br/>50% anomaly guard · 3-absence & 72h closure"]
    Reconcile --> PG[("PostgreSQL 16 (3NF)<br/>job_offers · offer_events · task_queue<br/>skills · job_skills · crawl_runs")]
    PG -->|"FOR UPDATE SKIP LOCKED"| Worker["Async Worker<br/>(text_content in-memory only)"]

    Worker --> P1["Primary Extractor<br/>Mistral Small / Gemini 3.1 Flash-Lite<br/>Structured Pydantic v2 + Deterministic Task Aggregation"]
    P1 --> L1["Oversight Layer 1 (Deterministic, 0 ms)<br/>Skill grounding · Seniority rules · Rubric bounds · Anti-verbatim"]
    L1 -->|"100% on flag + calibration sample"| L2["Oversight Layer 2 (Independent Monitor)<br/>Mistral Medium / Gemini 3.5 Flash-Lite<br/>Hallucination & score-bias audit + targeted repair"]
    L1 -->|"Clean & unsampled"| Commit["Persist JSONB + Audit Report<br/>Upsert Audited 3NF Skills<br/>PURGE raw text_content"]
    L2 -->|"Post-revision L1 check"| Commit

    Commit --> PG
    PG --> API["FastAPI v2<br/>/api/v1/jobs · /analytics/exposure<br/>/analytics/oversight · /analytics/offers/{id}"]
    API --> UI["Next.js 16 Dashboard<br/>Exposure vs. Bottleneck Scatter Matrix<br/>Skills Polarity & 2-Layer Audit Trace Inspector"]
```

---

## Empirical Results (Live Greenhouse Corpus)

Evaluated end-to-end on **2,150 live active job offers** crawled from 4 public Greenhouse boards (**Cloudflare**, **Stripe**, **Airbnb**, **Anthropic**), with a multi-company audited sample run through `gemini-3.1-flash-lite` (Primary) + `gemini-3.5-flash-lite` (Layer-2 Monitor). Full multi-provider support for **`mistralai` 3.x** (`mistral-small-latest` / `mistral-medium-latest`) is natively implemented and unit-tested.

### 1. Economic Exposure & Human Bottlenecks (Track #1)

| Metric | Measured Value |
| :--- | :---: |
| Active ATS job offers ingested | **2,150** |
| Audited offers in empirical snapshot | **39** *(181 atomic tasks)* |
| Mean Deterministic AI Exposure Index | **41.7%** (`0.417`) |
| Task Mode Split — `AUTOMATION` / `AUGMENTATION` / `HUMAN_BOTTLENECK` | **17.4%** / **40.7%** / **41.8%** |
| Top Human Bottleneck Constraints | **Stakeholder Negotiation (70.7%)**, Ambiguous Judgment (16.0%), Accountability & Compliance (12.0%) |

#### Cross-Company Comparison

| Company | Sector | Audited Offers | Mean AI Exposure | Automation | Augmentation | Human Bottleneck |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Cloudflare** | Cloud & Cybersecurity | 12 | **45.0%** | 22.9% | 37.1% | 40.0% |
| **Anthropic** | Frontier AI & Safety | 8 | **42.2%** | 17.5% | **45.0%** | 37.5% |
| **Airbnb** | Marketplace & Consumer Tech | 9 | **42.0%** | 18.3% | 39.3% | 42.4% |
| **Stripe** | FinTech & Payments | 10 | **36.9%** | 10.0% | 43.0% | **47.0%** |

- **Highest-exposure roles observed**: *Intern* (`51.0%`), *BDR* (`50.2%`), *Infrastructure Engineering* (`50.0%`) — high share of structured drafting, outreach sequencing, and routine technical/workflow tasks.
- **Lowest-exposure (human-moat) roles observed**: *Account Executive, Beneficial Deployments* (`24.0%`), *Associate Legal Counsel* (`28.0%`), *Public Sector Enterprise Account Executive* (`28.0%`), *Backend Engineer, Core Technology* (`31.0%`) — dominated by fiduciary/legal sign-off, production system ownership, and high-stakes negotiation.
- **3NF Skills polarity**: Workflow/outbound tools (`LinkedIn Sales Navigator` `53.1%`, `Salesloft` `52.5%`, `Google Suite` `51.0%`, `Salesforce` `48.6%`) correlate with high AI exposure, while high-stakes negotiation and systems skills (`Commercial Negotiation` `32.0%`, `Sales Strategy` `32.0%`, `Pricing Negotiation` `32.5%`, `Go` `33.6%`) show the strongest human-bottleneck moat (`45%–60%` bottleneck share).

### 2. Layered Agent Oversight Impact (Track #4)

| Oversight Metric | Measured Value | Engineering Significance |
| :--- | :---: | :--- |
| **Layer-1 Deterministic Pass Rate** | **56.4%** (`22/39`) | **43.6%** of naive first-pass LLM extractions violated lexical grounding rules (`UNGROUNDED_SKILLS`) despite strict Pydantic JSON schema decoding. |
| **Layer-2 Monitor Trigger Rate** | **69.2%** (`27/39`) | Invoked selectively on Layer-1 flags + calibration samples (avoiding 100% double-LLM cost). |
| **Revision Rate (`REVISED`)** | **41.0%** (`16/39`) | Real hallucinations repaired before persisting to PostgreSQL 3NF tables. |
| **Skill Grounding (Before → After)** | **84.7% → 99.1%** (**+14.4 pp**) | **22 hallucinated skills scrubbed** before `job_skills` insertion. |
| **Mean Latency (Primary / Layer-2)** | **6.2s / 3.6s** | Bounded timeouts (`30s` / `15s`) + graceful fallback keep batch throughput predictable even during upstream 503 spikes. |

> **Key takeaway:** Grammar-constrained Structured Outputs (`response_schema` / `chat.parse_async`) guarantee *syntactic validity*, **not semantic fidelity**. Adding a zero-cost deterministic Layer-1 filter paired with an independent Layer-2 monitor lifted grounded skill accuracy from **84.7% to 99.1%** on real production job descriptions.

---

## Core Engineering Highlights

- **Single-Database Architecture (PostgreSQL 16 only)**: no Redis; asynchronous job queue implemented natively via `SELECT ... FOR UPDATE SKIP LOCKED`, partial indexes, and `pg_trgm` GIN indexes (`alembic` migrations from Day 1).
- **Strict IP Compliance (Zero Raw-Text Persistence)**: proprietary job descriptions (`description_raw`) are never stored in `job_offers`. Text transits temporarily through `task_queue.payload` and is cryptographically hashed (`text_sha256`) then **purged immediately** upon enrichment or terminal failure.
- **Battle-Tested Ingestion Pipeline**: PostgreSQL `pg_try_advisory_lock` prevents concurrent crawl collisions; anomaly guard flags `> 50%` volume drops vs. trailing 5-run median (`floor = 15`); offers close only after `3 consecutive absences AND > 72 real hours` (`closed_at = last_seen_at`) with automatic `REOPENED` tracking.
- **Provider-Agnostic LLM Layer (`Mistral AI` + `Google Gemini`)**: native support for `mistralai` 3.x (`mistral-small-latest` / `mistral-medium-latest`) and `google-genai` (`gemini-3.1-flash-lite` / `gemini-3.5-flash-lite`). Automatic cross-provider monitoring when both keys are set in `LLM_PROVIDER=auto`.
- **Dual-Mode Dashboard (Live API + Static Empirical Snapshot)**: the Next.js 16 frontend connects directly to FastAPI when running locally, and automatically falls back to `/data/snapshot.json` (real captured benchmark data) so reviewers can explore the interactive scatter matrix and 2-layer audit traces even without spinning up Docker.

---

## Quickstart (Reproducible in 3 Steps)

### 1. Start PostgreSQL 16 & Configure Environment
```bash
docker compose up -d
cp .env.example backend/.env
# Add MISTRAL_API_KEY=... and/or GEMINI_API_KEY=... in backend/.env
```

### 2. Run Migrations, Seed 4 ATS Sources, Crawl & Enrich
```bash
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate | Windows: .\.venv\Scripts\activate
pip install -e ".[dev]"

alembic upgrade head
python -m scripts.seed
python -m app.batch.run_crawl --tenant all --max-enqueue 10
python -m app.batch.worker --batch-size 5 --drain --concurrency 1 --delay 1.2
python -m scripts.export_snapshot
```

### 3. Launch API & Interactive Dashboard
```bash
# Terminal 1 — FastAPI (Swagger at http://localhost:8000/docs)
cd backend && uvicorn app.api.main:app --reload

# Terminal 2 — Next.js 16 Dashboard (http://localhost:3000)
cd frontend && npm install && npm run dev
```

### Quality & Automated Verification
```bash
cd backend
ruff check app/core/config.py app/schemas/ app/batch/extractor.py app/batch/oversight.py app/batch/worker.py app/batch/run_crawl.py app/api/v1/endpoints/analytics.py scripts/ tests/test_oversight.py tests/test_analytics.py
pytest -v   # 21 passed (adapters, reconciliation 72h/50%, oversight L1/L2, worker purge/backoff, analytics API)

cd ../frontend
npm run lint && npm run build
```

---

## Repository Layout

```text
projet_mistral/
├── backend/
│   ├── alembic/                      # 11 PostgreSQL 16 migrations (3NF, pg_trgm, partial indexes)
│   ├── app/
│   │   ├── api/v1/endpoints/
│   │   │   ├── jobs.py               # GET /api/v1/jobs (paginated, active offers only)
│   │   │   └── analytics.py          # /analytics/exposure, /analytics/oversight, /analytics/offers/{id}
│   │   ├── batch/
│   │   │   ├── adapters/greenhouse.py# Resilient Greenhouse ATS adapter (VARCHAR-safe normalization)
│   │   │   ├── pipeline.py           # Advisory lock, UNNEST upsert, anomaly guard, 72h closure
│   │   │   ├── extractor.py          # Multi-provider Mistral/Gemini structured task-exposure extractor
│   │   │   ├── oversight.py          # Two-layer oversight (L1 deterministic + L2 independent monitor)
│   │   │   ├── worker.py             # SKIP LOCKED async queue consumer + raw-text purge
│   │   │   └── run_crawl.py          # Multi-tenant CLI crawl orchestrator
│   │   ├── models/                   # SQLAlchemy 2.0 3NF models
│   │   └── schemas/                  # Pydantic v2 schemas (extractor, oversight, analytics, job)
│   ├── scripts/
│   │   ├── seed.py                   # Idempotent seed (Cloudflare, Stripe, Airbnb, Anthropic)
│   │   └── export_snapshot.py        # Exports real PostgreSQL metrics to frontend static snapshot
│   └── tests/                        # 21 integration & unit tests against isolated PostgreSQL test DB
├── frontend/
│   ├── app/                          # Next.js 16 App Router shell
│   ├── components/DashboardClient.tsx# Interactive scatter matrix, skills polarity & audit trace inspector
│   ├── lib/                          # Typed API client with graceful live/snapshot mode
│   └── public/data/snapshot.json     # Real exported empirical benchmark snapshot
└── docker-compose.yml                # PostgreSQL 16 + Adminer
```

---

## Honest Limitations & Next Steps

1. **Corpus selection bias**: Greenhouse public boards skew toward global tech/FinTech companies and alphabetical listing order (`Account Executive`, `BDR`, etc.) unless stratified sampling by department is enforced.
2. **Taxonomy alignment**: Extracted 3NF skills currently normalize exact names (`skills` table); next step is semantic alignment to official **ESCO / O\*NET** task ontologies (`skill_aliases` + `JobBERT` embeddings).
3. **Longitudinal forecasting**: Tracking how AI exposure and bottleneck ratios evolve *over time* per company requires 3–6 months of daily `crawl_runs` + `daily_stats` history before training time-series models (Chronos / Prophet).
4. **Cross-provider blind auditing**: Running Layer-1 + Layer-2 across two distinct model families (e.g., `mistral-small-latest` primary audited by `gemini-3.5-flash-lite`, or vice versa) further mitigates correlated self-preference bias.
