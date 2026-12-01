# Technical Architecture

## Stack

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2 async, asyncmy, MySQL 8, FSRS (`py-fsrs`), jieba, Alembic, httpx, structlog, pydantic-settings.
- **Frontend**: React 19, Vite, TypeScript, Tailwind CSS v4, TanStack Query, react-router, hanzi-writer.
- **Deployment**: one Docker image with supervisord running uvicorn + nginx; external MySQL; external LiteLLM proxy for AI.

## Hexagonal layering

The backend follows a layered hexagonal architecture. Dependencies point inward and are enforced by import-linter in CI.

```mermaid
flowchart TB
    subgraph Edge["Edge (adapters)"]
        HTTP["httpapi: FastAPI controllers + Pydantic DTOs"]
        PERS["persistence: SQLAlchemy repositories"]
        GW["gateway: httpx outbound sources (CEDICT, HSK words + characters, Hanzi Writer, HanziHero login, LiteLLM)"]
        SRS["srs: FSRS adapter"]
        SEG["segmentation: jieba adapter"]
    end
    subgraph Core["Core (usecase)"]
        DICT["dictionary slice"]
        STUDY["study / SRS slice"]
        STROKES["strokes slice"]
        READING["reading slice"]
        VOCAB["vocabulary / proficiency"]
        HIST["study item history"]
        INSIGHTS["insights / leeches"]
        HH["hanzihero connection"]
    end
    APP["application: composition root"]
    APP --> HTTP
    HTTP --> Core
    GW --> Core
    PERS --> Core
    SRS --> Core
    SEG --> Core
```

Rules that keep the architecture honest:

- `usecase/` contains frozen dataclasses, `typing.Protocol` ports (`I*`), and services. It must never import `fastapi`, `sqlalchemy`, `httpx`, `pydantic`, `uvicorn`, `fsrs`, or `jieba`.
- Pydantic DTOs live only in `httpapi/schema.py`; `application/settings.py` uses `pydantic-settings` for configuration.
- The composition root (`application/container.py`) knows every concrete class and wires the object graph; tests build their own containers with fakes.
- Adapters explicitly inherit their port interfaces so the IDE and mypy can jump between contract and implementation.

## Component inventory

| Slice | Domain | Ports | Adapters |
| --- | --- | --- | --- |
| Dictionary | CC-CEDICT entries, vocabulary level, handwriting level, character writing levels | `IDictionaryRepository`, `ICedictSource`, `IOfficialHskSource`, `IHskDatasetSource`, `IHskCharacterSource` | SQLAlchemy repo, MDBG/CC-CEDICT fetcher, official HSK 3.0 word-list fetcher, community POS fetcher, official HSK 3.0 handwriting list fetcher |
| Study | study items, batch import, review loop | `IStudyItemRepository` | SQLAlchemy repo + history repo |
| SRS | FSRS card model and rating | `ISrsEngine` | `DayBoundaryEngine` + `FsrsEngine` |
| Strokes | per-character stroke order | `IStrokeRepository`, `IHanziStrokeSource` | SQLAlchemy cache, Hanzi Writer source |
| Reading | generation, working sets, topics, word usage | `IReadingTextGateway`, `ISegmenter`, `IReadingHistoryRepository`, `IReadingTopicRepository`, `IReadingWordUsageRepository` | LiteLLM gateway, jieba segmenter, SQLAlchemy repos |
| HanziHero | account connection status; the stored session cookie | `IHanziHeroConnectionRepository`, `IHanziHeroLoginGateway` | SQLAlchemy single-row repo, Phoenix login-handshake gateway |
| Insights | leech policy, Extra Study buckets | `IInsightRepository` (read-only), `IStudyItemRepository` | SQLAlchemy repo; derived on read, not persisted |
| Vocabulary | grammatical overview and proficiency | `IStudyItemRepository`, `IDictionaryRepository` | derived on read, not persisted |
| Health | liveness/readiness | `IHealthChecker` | MySQL check, self-HTTP check |

## Startup and background work

```mermaid
sequenceDiagram
    participant U as uvicorn
    participant C as Container
    participant HTTP as httpx
    U->>C: build_app()
    C->>C: Build engine, repositories, services
    C->>C: Register controllers
    par Startup tasks
        C->>C: Autoload CC-CEDICT if empty
        C->>C: Enrich official level + community POS + handwriting if not done
        C->>C: Warm up jieba
    end
```

Dictionary population is fire-and-forget: the API serves immediately and search results appear once the background pass finishes. Both autoload passes are idempotent: CC-CEDICT fills only an empty table (`count() == 0`), applying the set-level import policy (drop an alias row only when its simplified form has a real entry, drop byte-identical duplicates, keep variant-only characters and genuine homographs) before it inserts. Enrichment is versioned — it records the version it ran in `dictionary_enrichment_state` and skips while that matches the code's, re-running in place (preserving row ids and study history) when the version advances; on each run it first applies the same import policy to clean alias and duplicate rows (never a row a study item references), then stamps the official HSK 3.0 vocabulary level from `ivankra/hsk30`, the POS tags from the community dataset and the official per-level totals so proficiency divides by them, fills the character-level `character_writing_level` store from the official HSK 3.0 handwriting list, and derives each word's `handwriting_level` as the max writing level among its characters that have one. A word outside the official list is cleared to no level; a word whose characters have no writing level keeps a null handwriting level.

## Key request flows

### Add a study item

```mermaid
sequenceDiagram
    participant C as Controller
    participant S as StudyService
    participant D as DictionaryRepository
    participant R as StudyItemRepository
    participant H as HistoryRepository
    participant K as StrokeService
    C->>S: add_item(entry_id)
    S->>D: get(entry_id)
    D-->>S: entry or None
    alt entry missing
        S-->>C: 404 ResourceNotFound
    else already queued
        S-->>C: 409 Conflict
    else valid
        S->>R: create(entry, new_card(now), now)
        R->>H: record(item, now)
        R-->>S: item
        S-->>C: 201 StudyItemResponse
        S-->>K: warm(character) fire-and-forget
    end
```

### Grade a review

```mermaid
sequenceDiagram
    participant C as Controller
    participant S as StudyService
    participant R as StudyItemRepository
    participant E as FSRS + DayBoundary
    participant H as HistoryRepository
    C->>S: review_item(item_id, rating)
    S->>R: get(item_id)
    alt not found
        S-->>C: 404
    else not due yet
        S-->>C: 409 conflict (no mutation)
    else due
        S->>E: review(card, rating, now)
        E-->>S: next card + review log
        S->>R: update_card(item_id, next_card, now)
        R->>H: record(updated, now)
        S->>R: add_review_log(item_id, log)
        S-->>C: 201 ReviewResponse
    end
```

## Deployment topology

```mermaid
flowchart LR
    User[Browser] --> Nginx[Nginx :WEB_PORT]
    Nginx --> SPA[Static SPA /var/www/shougong]
    Nginx -->|/api proxy| Uvicorn[Uvicorn :API_PORT]
    Uvicorn --> MySQL[External MySQL 8]
    Uvicorn --> LiteLLM[Self-hosted LiteLLM proxy]
    Uvicorn --> CEDICT[CC-CEDICT / MDBG]
    Uvicorn --> HSK[Official HSK 3.0 word list + community POS dataset]
    Uvicorn --> HSKCHARS[HSK 3.0 handwriting character list]
    Uvicorn --> HZW[Hanzi Writer source]
```

- One image (`Dockerfile`) builds the SPA, resolves backend deps, then ships both processes under supervisord.
- `deploy/entrypoint.sh` renders the nginx config from a template, applies Alembic migrations, then starts supervisord. A failed migration aborts boot.
- The API is exposed directly on `API_PORT` (8080) and through nginx on `WEB_PORT` (8081) at `/api`. Both are container-internal and fixed; the local compose publishes them on shougong's host block (`api` 8130, `web` 8131, `mysql` 8132 — see [README.md](../README.md#quickstart)), beside the acceptance runbook's dev-only HanziHero stub on 8134.
- CI (`backend` + `frontend` jobs) validates every push and PR. `.github/workflows/docker-publish.yml` builds the image with `push: false` on pull requests and publishes `luiznaac/shougong` only on a `v*` release tag (semver, major.minor and short SHA, `latest` only on a release) cut through the family's `create-release` skill, which ships its own `release.sh`, with the curated history on the [Releases page](https://github.com/luiznaac/shougong/releases) — a merge to `master` never publishes.

## Configuration

All configuration is environment-based (`pydantic-settings`); nested keys use `__`:

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_ENV` | `dev` | Controls JSON logging and dev reload |
| `HTTP_PORT` | `8130` in dev, `8080` otherwise | uvicorn host port |
| `MYSQL__HOST` / `MYSQL__USER` / `MYSQL__PASSWORD` / `MYSQL__DATABASE` | localhost / root / empty / shougong | Database connection |
| `MYSQL__PORT` | `8132` in dev, `3306` otherwise | MySQL port; deploy/test profiles reach their local MySQL on `3306` without extra config |
| `DICTIONARY_AUTOLOAD` | `true` | Fill CEDICT on boot if empty |
| `HSK_ENRICH_AUTOLOAD` | `true` | Stamp the official vocabulary level, community POS and handwriting level on boot if missing |
| `OFFICIAL_HSK_URL` | `ivankra/hsk30` `hsk30.csv` | Official HSK 3.0 word list — the vocabulary-level source |
| `HSK_DATASET_URL` | `complete-hsk-vocabulary` `complete.min.json` | Community HSK dataset — the POS-tag source |
| `HSK_CHARACTER_DATASET_URL` | `ivankra/hsk30` `hsk30-chars.csv` | Official HSK 3.0 handwriting character list — the writing-level source |
| `STUDY_TIMEZONE` | `UTC` | IANA timezone for the SRS day boundary |
| `GATEWAYS__APP__HOST` | unset — derived from `HTTP_PORT` | Self health-check base URL; an explicit host wins |
| `GATEWAYS__AI__BASE_URL` | `http://localhost:4000` | LiteLLM proxy |
| `GATEWAYS__AI__API_KEY` | `""` | LiteLLM auth |
| `GATEWAYS__AI__REASONING_EFFORT` | `low` | Reasoning effort sent to the proxy (reasoning tokens count against the output ceiling) |
| `GATEWAYS__AI__MAX_OUTPUT_TOKENS` | `16000` | Output-token ceiling for a reading generation |
| `GATEWAYS__AI__GENERATION_TIMEOUT_SECONDS` | `300` | Per-attempt read timeout for a non-streaming generation (a slow reasoning model outlasts a normal HTTP timeout) |
| `HANZIHERO__BASE_URL` | `https://hanzihero.com` | HanziHero deployment the account-sync login talks to; set it to a local fake in tests |
| `OTEL_SERVICE_NAME` | `shougong` | Telemetry resource `service.name` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` in dev; **required in prod** | OTLP/HTTP Collector endpoint; a missing value under `APP_ENV=prod` fails boot |
| `SERVICE_VERSION` | the installed package version | Telemetry resource `service.version` |
| `TELEMETRY_CONSOLE` | `false` | Dev-only: swap both exporters for console exporters (fully offline); never a prod switch |
| `OTEL_SEMCONV_STABILITY_OPT_IN` | unset — the deploy sets `http,database` | Selects the current HTTP/DB semantic-convention metric names |

Telemetry is logs + metrics over OTLP/HTTP, with no traces and no `/metrics` endpoint. `TELEMETRY_CONSOLE=true` is the offline dev path; the test profile (`APP_ENV=test`) exports nothing and asserts through in-memory readers. The log chokepoint drops learner-content keys (`query`, `character`, `reading`, `topic`, …) whole-key and case-insensitively before either renderer, additive to secret/body redaction; metric views allowlist each family's attributes, including `db.client.operation.duration`. `db.client.connection.pending_requests` is present but constant 0 — SQLAlchemy's pool exposes no waiter count. The full contract is `environments/python/docs/observability.md`; the deploy that turns it on waits on the host Collector and this service's telemetry env.

## Quality gates

- Ruff lint + format (line length 120).
- mypy `--strict`.
- import-linter for architecture contracts.
- pytest: unit tests (no Docker) + integration tests (Testcontainers MySQL).
- Alembic `compare_metadata` guard in integration tests keeps entities and migrations in sync.
- Frontend `npm run check` (TypeScript, Biome lint/format, Vitest) + Vite production build.

## Cross-cutting contract

`frontend/src/api/types.ts` is a hand-maintained mirror of `backend/src/shougong/httpapi/schema.py`. Every DTO change must update both sides in the same commit; this is the reason both projects live in one monorepo.
