# Multi-Source Land-Data Harmonization Agent

**LandSync** is a geospatial data platform for ingesting, harmonizing, validating, and reviewing land-record datasets from multiple source formats. It combines deterministic data transformations, spatial validation, retrieval-assisted rule references, and auditable agent workflows.

> **Dataset notice:** Included sample records are synthetic and fictional. They are not government land records.

## Live Deployment (Render Free Tier)

- **Web Dashboard (Frontend):** [https://landsync-dashboard.onrender.com](https://landsync-dashboard.onrender.com)
- **Backend API & Swagger Docs:** [https://multi-source-land-data-harmonization.onrender.com/docs](https://multi-source-land-data-harmonization.onrender.com/docs)
- **Readiness Health Check:** [https://multi-source-land-data-harmonization.onrender.com/health/ready](https://multi-source-land-data-harmonization.onrender.com/health/ready)

*(Note: Free-tier backend instances spin down after 15 minutes of inactivity; the first request after idle takes ~30–50 seconds to wake up.)*

## Problem and objective

Land datasets often arrive in different file formats, with inconsistent column names, area units, coordinate reference systems, and record identifiers. Comparing them directly can lead to duplicate records, mismatched parcels, and difficult-to-trace corrections.

This project provides a repeatable workflow to preserve source data, standardize records, identify quality issues, and make the results reviewable.

## Key capabilities

- **Multi-format ingestion:** CSV, Excel, JSON, GeoJSON, and zipped Shapefile uploads.
- **Source lineage:** Original uploads, hashes, metadata, and raw-row lineage are retained.
- **Deterministic harmonization:** Alias-based field mapping, area normalization to acres, and CRS conversion to EPSG:4326.
- **Quality assurance:** Canonical-schema checks, domain rules, geometry validation, and polygon-overlap checks.
- **Conflict review:** Duplicate and conflict candidates with row-level transformation provenance.
- **Agent orchestration:** LangGraph workflow with checkpoints, retry handling, and auditable execution status.
- **Knowledge retrieval:** Workspace-scoped rule-document indexing with embeddings and pgvector retrieval.
- **Geospatial interface:** React Leaflet map with parcel selection and status/search filters.
- **Reporting and audit:** Job-level JSON, CSV, and PDF reports with provenance, validation findings, and audit events.
- **Workspace isolation:** Authenticated workspaces and protected API routes.

## Architecture

```mermaid
flowchart TD
    A[CSV / Excel / JSON / GeoJSON / Shapefile] --> B[Authenticated ingestion API]
    B --> C[Immutable source files + row lineage]
    C --> D[Deterministic harmonization]
    D --> E[LangGraph workflow]
    E --> F[Schema and land-rule QA]
    E --> G[PostGIS geometry checks]
    H[Rule documents] --> I[Embeddings + pgvector]
    I --> E
    F --> J[PostgreSQL / PostGIS]
    G --> J
    J --> K[React dashboard + Leaflet map]
    J --> L[Reports, audit events, provenance]
```

## LandSync Reconciliation & Decision-Support Features

1. **Synthetic Land Dataset Generator** (`/generator`): Generates fictional datasets for Revenue, Survey, Planning, and Legacy departments in CSV, Excel, JSON, GeoJSON, and zipped Shapefile formats with configurable error rates (duplicate IDs, missing fields, area unit mismatches, inconsistent columns, invalid bow-tie geometries, CRS mismatches, area inconsistencies, conflicting land-use, and overlapping polygons).
2. **India-Wide Land Area Unit Standardization Engine** (`/api/v1/units/*`): Supports Acre, Hectare, Sq Meter, Sq Yard, Sq Feet, Sq Kilometer, Bigha, Biswa, Katha, Kanal, Marla, Guntha, Cent, Decimal/Dismil, and Ground via configurable jurisdiction precedence (`district` → `state` → `national`). Bigha/Biswa/Katha never use a universal factor and are flagged `NEEDS_REVIEW` when jurisdiction is missing or unverified.
3. **Deterministic Multi-Signal Matching Engine**: Computes weighted confidence scores from normalized parcel IDs, source-reference mapping, RapidFuzz owner-name similarity (`owner_similarity_is_not_ownership_proof: true`), village/tehsil/district matching, area similarity, Shapely geometric IoU, and WGS84 geodesic centroid distance (`backend/app/services/matching.py`).
4. **Advanced Reconciliation Dashboard** (`/reconciliation`): Side-by-side comparison of raw vs. normalized records, original vs. converted area, field-level conflict reasons, unmatched records, human `approved` / `rejected` / `correction_requested` review workflow, and full provenance inspection.
5. **Interactive GIS Map (Begusarai, Bihar Default)** (`/map`): React Leaflet + PostGIS visualization centered on **Begusarai, Bihar, India** (`25.4182°N, 86.1272°E`, zoom `12`) with Begusarai City / District / Demo Area navigation presets, Geographic Reference / Synthetic Parcel / Combined display modes, source-department layers (`Revenue`, `Survey`, `Planning`, `Legacy`, `Other`) with opacity controls, PostGIS overlap intersection highlights (`/api/v1/map/overlaps`), Parcel Intelligence 360 sidebar, and audited conflict investigation (`Accept`, `Reject`, `Send for Review`).
   - *Begusarai Demo Configuration:* Synthetic parcels generated via `/generator` default to Begusarai (`25.4182°N, 86.1272°E`, `state_code=BR`, `district_code=Begusarai`, `EPSG:32645` UTM Zone 45N for CRS mismatch simulation) and are permanently labeled `SYNTHETIC DEMO PARCELS — NOT OFFICIAL GOVERNMENT LAND RECORDS`.
6. **AI-Assisted Conflict Resolution & RAG Citations**: Extends the LangGraph workflow (`conflict_resolution` node) to retrieve jurisdiction-aware rules via pgvector with section citations and stale/superseded warnings. Never declares legal ownership; human approval is always required.
7. **Before/After Data Quality Scoring** (`/quality`): Transparent, formula-documented metrics for schema completeness, attribute consistency, duplicate-free rate, geometry validity, area consistency, and CRS validity, plus failure distribution analytics.
8. **Reports & What-If Simulator** (`/reports`, `/simulator`): Downloadable PDF, CSV, and multi-sheet Excel (`.xlsx`) reports, plus an interactive threshold simulator comparing Baseline vs. Simulated match/conflict/quality outcomes.

### Dataset Limitations & Governance
- All generated and sample datasets are **100% fictional synthetic records** created for testing and demonstration. They do not represent official government or legal land records.
- No external government APIs or protected portals are accessed or scraped.
- AI conflict explanations are strictly advisory and grounded in computed signals and workspace-indexed rules; human review and approval are required for all reconciliation decisions.

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React, dashboard UI, React Leaflet |
| API | Python, FastAPI |
| Agent workflow | LangGraph |
| Retrieval | Gemini embeddings, LangChain integration, pgvector |
| Data platform | PostgreSQL 17, PostGIS 3.7, SQLAlchemy, Alembic |
| Validation | Pandera, deterministic domain rules, spatial validation |
| Background jobs | Celery, Redis |
| Authentication | JWT, Argon2 |
| Deployment | Docker Compose, Nginx |
| Optional observability | OpenTelemetry, Langfuse |

## Project documentation

- [Architecture and initial design](docs/architecture.md)
- [Architecture, data model, and API reference](docs/architecture-and-data-model.md)
- [Demo walkthrough, interview Q&A, and resume summary](docs/demo-and-interview-guide.md)
- [Render deployment guide and cost estimate](docs/deployment-render.md)

## Run locally

**Prerequisites:** Docker Desktop with Compose support, Git, and a supported Windows/WSL2, macOS, or Linux environment. For the documented local Python setup, use the Python version pinned/tested by the repository's current requirements.

1. Clone the repository:

   ```bash
   git clone https://github.com/SonuKumar-suman09/Multi-Source-Land-Data-Harmonization-Agent.git
   cd Multi-Source-Land-Data-Harmonization-Agent
   ```

2. Create your local environment file:

   ```bash
   cp .env.example .env
   ```

   Set a unique `JWT_SECRET_KEY` (at least 32 characters) and replace sample credentials for any shared environment. Never commit `.env`.

3. Start the application:

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Wait for the database, Redis, API, and frontend health checks to pass and for the migration service to complete. The documented local defaults are:

   - Dashboard: [http://localhost:8080](http://localhost:8080)
   - API documentation: [http://localhost:8001/docs](http://localhost:8001/docs)

## API Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health/live` | Process liveness check |
| `GET` | `/health/ready` | PostgreSQL and Redis readiness check |
| `POST` | `/api/v1/auth/register` | Create an analyst account and personal workspace |
| `POST` | `/api/v1/auth/login` | Verify credentials and issue a bearer token |
| `GET` | `/api/v1/auth/me` | Read the signed-in user's profile |
| `PATCH` | `/api/v1/auth/me` | Save the signed-in user's display name |
| `GET` | `/api/v1/dashboard/summary` | Read workspace-scoped persisted record and job metrics |
| `GET` | `/api/v1/map/parcels` | Retrieve valid workspace parcel geometries as filtered GeoJSON |
| `GET` | `/api/v1/map/overlaps` | Retrieve PostGIS polygon overlap intersection geometries as GeoJSON |
| `GET` | `/api/v1/reports/jobs/{job_id}` | Read report metrics, source provenance, findings, agent runs, and audit events |
| `GET` | `/api/v1/reports/jobs/{job_id}/csv` | Download harmonized records with original row data and transformation lineage |
| `GET` | `/api/v1/reports/jobs/{job_id}/excel` | Download multi-sheet Excel reconciliation, quality, and findings workbook |
| `GET` | `/api/v1/reports/jobs/{job_id}/pdf` | Download a processing summary with quality and audit details |
| `POST` | `/api/v1/generator/preview` | Preview a configurable synthetic multi-department land dataset |
| `POST` | `/api/v1/generator/download` | Download synthetic dataset in CSV, Excel, JSON, GeoJSON, or zipped Shapefile |
| `POST` | `/api/v1/generator/ingest` | Generate and ingest synthetic multi-department datasets into the workspace |
| `GET` | `/api/v1/reconciliation/jobs/{job_id}` | List match candidates, conflicts, field diffs, and unmatched records |
| `POST` | `/api/v1/reconciliation/candidates/{candidate_id}/decision` | Approve, reject, or request correction on a candidate |
| `POST` | `/api/v1/reconciliation/candidates/{candidate_id}/explain` | Generate evidence-backed, rule-cited conflict explanation |
| `GET` | `/api/v1/reconciliation/records/{record_id}/provenance` | Inspect full file hash, raw row, transformation history, and decisions |
| `GET` | `/api/v1/quality/jobs/{job_id}/metrics` | Read 6-dimension before/after harmonization quality metrics and analytics |
| `POST` | `/api/v1/simulator/run` | Run what-if matching threshold simulations without mutating stored data |
| `GET` | `/api/v1/units/rules` | List configurable India-wide land-area unit conversion rules |
| `POST` | `/api/v1/units/convert` | Convert land area to Acre using jurisdiction-aware precedence rules |
| `POST` | `/api/v1/units/rules` | Add a new verified state/district land-area conversion rule |
| `POST` | `/api/v1/ingestion/uploads` | Ingest one or more files for a named source |
| `GET` | `/api/v1/ingestion/jobs/{job_id}` | Read the stored ingestion summary |
| `POST` | `/api/v1/harmonization/jobs/{job_id}/run` | Harmonize an ingested job and record findings and lineage |
| `POST` | `/api/v1/quality/jobs/{job_id}/run` | Run canonical-field, land-rule, and PostGIS quality checks |
| `POST` | `/api/v1/workflows/jobs/{job_id}/run` | Run the checkpointed ingestion → harmonization → QA → conflict workflow |
| `POST` | `/api/v1/workflows/jobs/{job_id}/enqueue` | Queue the checkpointed workflow for a Celery worker (202 response) |
| `GET` | `/api/v1/workflows/jobs/{job_id}` | Read workflow stage and persisted state summary |
| `POST` | `/api/v1/knowledge/documents` | Index a workspace-scoped Markdown, TXT, or JSON rules document |
| `GET` | `/api/v1/knowledge/documents` | List indexed documents in the signed-in workspace |
| `POST` | `/api/v1/knowledge/search` | Retrieve relevant rule chunks using pgvector similarity |

For a manual backend setup, fixture generation, database verification, and troubleshooting, follow [the architecture and demo guides](docs/architecture-and-data-model.md).

## Screenshots and demo

No screenshot assets are currently committed in the repository, so this README does not embed placeholder images. The [demo walkthrough](docs/demo-and-interview-guide.md) documents the expected flow. Add genuine screenshots or a short recording after capturing the running application.

## Data and security notes

- Sample parcel and land records are synthetic.
- Gemini mapping suggestions are optional and require explicit consent; the application documentation states that only column headers are sent for those suggestions.
- Keep API keys, JWT secrets, database passwords, and uploaded user data out of Git.
- Treat automated matches and QA findings as review assistance; a human should verify important land-record decisions.

## Author

**Sonu Kumar Suman** · [GitHub](https://github.com/SonuKumar-suman09) · [Portfolio](https://sonu123.vercel.app/)
