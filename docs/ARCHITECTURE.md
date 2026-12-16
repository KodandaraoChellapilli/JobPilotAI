# JobPilotAI Architecture

JobPilotAI is a **modular monolith**: one deployable FastAPI service whose internals are cleanly separated into
agents, services, pluggable adapters and a data layer. It keeps the operational cost of a single process while
leaving every seam (job sources, LLM, submission connectors, task execution) ready to be pulled out later.

The design is driven by three rules from the product spec:

1. **The human decides.** Agents *prepare*; only an explicit user action approves or confirms.
2. **Truthful AI.** Models may only rephrase facts from the user's profile, and every output is validated.
3. **Reliable state.** Nothing is "submitted" without proof; long tasks are resumable, cancellable and logged.

---

## 1. System overview

```mermaid
flowchart TB
    subgraph Client["Client"]
        UI["Web UI (web/)<br/>vanilla JS SPA"]
        Future["Browser extension / mobile<br/>(planned)"]
    end

    subgraph API["API layer — FastAPI (jobpilot/api)"]
        Auth["Auth & sessions<br/>PBKDF2 + signed tokens"]
        Routes["REST routes<br/>/api/*"]
        Deps["Request context<br/>DB session · current user · AgentContext"]
    end

    subgraph Agents["Agent layer (jobpilot/agents)"]
        Orch["Orchestrator<br/>resumable workflow runs"]
        Prof["Profile agent<br/>resume → structured profile"]
        Disc["Discovery agent"]
        Ana["Analysis agent<br/>match + explain"]
        Res["Resume agent<br/>truthful tailoring"]
        Cov["Cover-letter &<br/>answers agent"]
        App["Application agent<br/>prepare → approve → submit"]
        Trk["Tracker agent<br/>status · reminders · analytics"]
        Int["Interview agent"]
    end

    subgraph Services["Domain services (jobpilot/services)"]
        Skills["skills · job_analysis"]
        Match["matching · experience"]
        Dedupe["dedupe"]
        Guard["truth_guard"]
        Ledger["ledger<br/>audit · usage · limits · notifications"]
    end

    subgraph Adapters["Pluggable adapters"]
        LLM["LLM providers<br/>heuristic (offline) · Anthropic Claude"]
        Src["Job sources<br/>sample · Remotive · (add more)"]
        Conn["Submission connectors<br/>manual · browser (Playwright)"]
    end

    DB[("Data layer — SQLAlchemy<br/>SQLite → PostgreSQL")]

    UI --> Routes
    Future -.-> Routes
    Routes --> Auth
    Routes --> Deps --> Orch & Prof & Disc & Ana & Res & Cov & App & Trk & Int
    Orch --> Disc & Ana & App
    Disc --> Src
    Disc --> Dedupe
    Disc & Ana --> Skills & Match
    Res & Cov & Int --> LLM
    Res & Cov --> Guard
    App --> Conn
    Agents --> Ledger --> DB
    Agents --> DB
```

### Layers at a glance

| Layer | Location | Responsibility |
| --- | --- | --- |
| Client | `web/` | Responsive single-page UI; talks only to `/api`. All dynamic text is HTML-escaped. |
| API | `jobpilot/api/` | HTTP, validation (Pydantic), authentication, mapping domain errors to status codes. No business logic. |
| Agents | `jobpilot/agents/` | One module per README agent. Each takes an `AgentContext` (db, user, llm, settings, sources). |
| Services | `jobpilot/services/` | Pure, easily-tested domain logic: parsing, scoring, dedupe, truth validation, accounting. |
| Adapters | `jobpilot/llm/`, `jobpilot/sources/`, connectors in `agents/application.py` | Everything that touches the outside world sits behind a small interface. |
| Data | `jobpilot/models.py`, `db.py` | SQLAlchemy 2.0 models; every user-owned row carries `user_id`. |

---

## 2. The agent pipeline

The orchestrator runs four resumable steps. It **always stops at "awaiting approval"** — it has no code path
that submits an application.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant API as API
    participant O as Orchestrator
    participant D as Discovery
    participant A as Analysis
    participant P as Application agent
    participant R as Resume + Cover letter
    participant L as LLM + truth guard
    participant DB as Database

    U->>API: POST /workflows {query, min_score}
    API->>DB: create WorkflowRun (queued)
    API-->>U: 202 Accepted
    API->>O: background task
    O->>D: step 1 discover
    D->>D: search sources → analyse text → fingerprint
    D->>DB: store new jobs (duplicates merged)
    O->>A: step 2 analyze
    A->>DB: match score + explanation per job
    O->>O: step 3 shortlist (score ≥ min_score, top N)
    O->>P: step 4 prepare
    P->>R: tailor resume, draft letter & answers
    R->>L: generate prose from profile facts only
    L-->>R: text (rejected → deterministic fallback)
    P->>DB: Application(status = awaiting_approval | needs_info)
    O->>DB: run completed + notification
    U->>API: review → approve → submit/confirm
```

Each step is persisted (`WorkflowRun.steps` + `state`) before the next begins, so a crash or `failed` run can be
**resumed** (`POST /workflows/{id}/resume` skips completed steps) and a user can **cancel** between any two
items (`cancel_requested` is checked at step and per-job boundaries).

---

## 3. Application state machine (the trust boundary)

```mermaid
stateDiagram-v2
    [*] --> needs_info: prepared, sensitive answers missing
    [*] --> awaiting_approval: prepared, nothing missing
    needs_info --> awaiting_approval: user supplies answers
    awaiting_approval --> approved: USER approves
    approved --> awaiting_approval: any edit
    approved --> submitted: connector returns a confirmation reference
    approved --> needs_verification: clicked/sent but no proof
    approved --> needs_manual: CAPTCHA / consent / missing answers / sign-in wall
    needs_verification --> submitted: Verify finds the site's confirmation
    approved --> failed: error (retryable)
    failed --> approved: retry
    failed --> submitted
    needs_verification --> submitted: USER confirms (+ reference)
    needs_manual --> submitted: USER confirms
    submitted --> interview
    interview --> offer
    submitted --> rejected
    interview --> rejected
    submitted --> withdrawn
    needs_info --> cancelled
    awaiting_approval --> cancelled
    approved --> cancelled
    cancelled --> awaiting_approval: re-prepare
```

Guarantees enforced in code (`agents/application.py`) and covered by tests:

* `submit` is rejected unless status is `approved`; editing anything resets to `awaiting_approval`.
* `submitted` is written **only** when a connector returns `confirmed=True` *and* a reference, or when the user
  confirms. A bare "click succeeded" becomes `needs_verification`.
* `UNIQUE(user_id, job_id)` plus fingerprint de-duplication of jobs makes duplicate applications impossible.
* Legally sensitive answers (work authorization, sponsorship, salary, availability) are **never generated** —
  they come from the profile or are requested from the user (`needs_info`).
* Connectors signal CAPTCHA/login with `ManualInterruption`; the agent stops and hands over. There is no bypass.

---

## 4. Truthful-AI design

```mermaid
flowchart LR
    P["User profile<br/>(source of truth)"] --> F["Facts JSON<br/>(only profile + job data)"]
    F --> M["LLM provider"]
    M --> T["Generated text"]
    T --> G{"truth_guard<br/>skills ⊆ profile?<br/>years ≤ real years?"}
    G -- pass --> OUT["Used (flagged 'AI draft' for review)"]
    G -- fail --> FB["Deterministic fallback<br/>+ audit entry"]
    P --> S["Resume tailoring =<br/>select + reorder existing facts"]
    S --> C{"check_resume_facts<br/>every employer, title, date,<br/>skill, bullet exists in profile"}
    C -- fail --> ERR["Refuse to save"]
    C -- pass --> RV["ResumeVersion (unapproved)"]
```

* The model is used only for *prose* (summary, letter, drafts, interview questions). Resume **structure** is
  produced by selection and re-ordering, so fabrication is structurally impossible there.
* Skills the job wants but the candidate lacks are reported as **missing keywords** — never inserted.
* Provider failures degrade to the offline provider; the product still works with no API key.

---

## 5. Data model

```mermaid
erDiagram
    USER ||--o| PROFILE : has
    USER ||--o{ JOB : discovers
    USER ||--o{ RESUME_VERSION : owns
    USER ||--o{ APPLICATION : owns
    USER ||--o{ WORKFLOW_RUN : starts
    USER ||--o{ USAGE_RECORD : metered
    USER ||--o{ AUDIT_LOG : audited
    USER ||--o{ NOTIFICATION : receives
    USER ||--o{ SAVED_SEARCH : saves
    USER ||--o{ USER_SETTING : configures
    JOB ||--o{ MATCH : "scored (history)"
    JOB ||--o{ APPLICATION : "at most one per user"
    RESUME_VERSION ||--o{ APPLICATION : attached

    USER {
        int id
        string email
        string plan
    }
    PROFILE {
        json skills
        json experience
        json answers
        int salary_min
    }
    JOB {
        string fingerprint
        string source
        json required_skills
        json preferred_skills
    }
    MATCH {
        float score
        json detail
    }
    RESUME_VERSION {
        json content
        text text
        bool approved
        json report
    }
    APPLICATION {
        string status
        json answers
        json missing_info
        json timeline
        string confirmation_ref
    }
    WORKFLOW_RUN {
        string status
        json steps
        json state
        bool cancel_requested
    }
    SAVED_SEARCH {
        string query
        int last_new
    }
    USER_SETTING {
        string key
        json value
    }
    USAGE_RECORD {
        string agent
        string model
        int tokens_in
        int tokens_out
    }
```

Account isolation: every query filters by `user_id`; foreign IDs return **404** (indistinguishable from
"missing"). `DELETE /api/account` erases all rows for the user.

---

## 6. Differentiator services

These are pure, deterministic functions in `jobpilot/services/` (no LLM calls, fully unit-tested), exposed by the API
and consumed by the UI. Because they are explainable, users can verify them.

| Service | Input → output | Why it matters |
| --- | --- | --- |
| `evidence.py` (Proof Map) | profile + job skills → per-skill status `proven / listed_only / missing` with the supporting bullets | Makes every resume claim auditable; stops bluffing |
| `trust.py` (Job Trust Score) | posting → 0-100 score + verifiable signals | Protects users from scams and ghost listings |
| `impact.py` (what-if) | profile + all saved jobs → skills ranked by simulated score gain | Turns a pile of jobs into a learning plan |
| `answer_feedback.py` | question + answer → score, STAR coverage, fixes, invented-skill warnings | Grades real answers instead of generating canned ones |
| `ratelimit.py` | sliding window per key | Brute-force protection on sign-in/sign-up |

`agents/outreach.py` drafts follow-up / thank-you / recruiter messages through the same `ctx.generate()` →
`truth_guard` path as cover letters (with a deterministic fallback), and refuses to draft a follow-up before the
application is actually submitted. `agents/searches.py` + `scheduler.py` re-run saved searches (on demand or every
`SAVED_SEARCH_INTERVAL_MINUTES`) and notify only about *new* jobs.

---

## 7. Employer-site connectors

```mermaid
flowchart LR
    A["Approved application"] --> P{"_pick_connector<br/>job URL + your per-site mode"}
    P -- "off / unsupported host" --> M["Manual hand-off<br/>(package + instructions)"]
    P -- "assist / auto" --> B["BrowserConnector"]
    B --> W["Worker thread<br/>owns Playwright + browser"]
    W --> F["Fill form<br/>label → approved data (fields.py)"]
    F --> C{"CAPTCHA, consent,<br/>missing required answers?"}
    C -- "yes" --> H["Stop: needs_manual<br/>(tells you exactly what)"]
    C -- "no, assist" --> U["Leave window open<br/>you click Submit → Verify"]
    C -- "no, auto" --> S["Click Submit"]
    U --> V{"Site shows<br/>confirmation?"}
    S --> V
    V -- "yes" --> OK["submitted + reference"]
    V -- "no" --> NV["needs_verification<br/>(never assumed)"]
```

* `connectors/ats.py` — allow-list of hosts (HTTPS only, anchored regexes so `greenhouse.io.evil.com` fails),
  posting-URL → form-URL rules, and the reasons some sites are deliberately unsupported.
* `connectors/fields.py` — pure, unit-tested mapping from a form field's label/name to *approved* data. Anything
  without an approved answer is left empty and reported; legal answers (work authorisation) are only filled when
  they can be read unambiguously.
* `connectors/browser.py` — one dedicated thread owns the browser (Playwright's sync API is thread-bound and an
  `assist` page must outlive the HTTP request). The worker restarts transparently after `shutdown()` or a crash and
  fails queued calls instead of letting them hang. Résumés/cover letters are rendered to real PDFs with headless
  Chromium before upload.
* Per-user preferences live in `user_settings` (`automation` → `{site: off|assist|auto}`); `auto` can only be
  enabled with `acknowledge_terms=true`, and every change is audit-logged.

---

## 8. Extension points

| To add… | Do this |
| --- | --- |
| A job source | Implement `JobSource.search()` in `jobpilot/sources/`, register it in `REGISTRY`, enable via `JOB_SOURCES`. Use official APIs/feeds only. |
| An LLM provider | Implement `generate(task, facts, instructions)` in `jobpilot/llm/`, return it from `build_provider`. |
| An ATS submission integration | Implement `Connector.submit()` returning `SubmissionResult(confirmed, reference)`; raise `ManualInterruption` for CAPTCHA/login; register in `app.state.connectors`. |
| A new agent | Add a module under `agents/` that takes an `AgentContext`; call `ctx.generate()` for metered LLM use and `ctx.audit()` for the log. |
| A plan or limit | Edit `PLANS` in `config.py`; limits are enforced by `ledger.check_limit`. |

---

## 9. Cross-cutting concerns

* **Web hardening** — CSP (`script-src 'self'`, no inline scripts), `X-Frame-Options: DENY`, `nosniff`, `no-store` on
  API responses, HSTS in production, CSV-export formula neutralisation, bounded uploads and input sizes. Behind a
  reverse proxy run uvicorn with `--proxy-headers` so the rate limiter sees real client IPs.
* **Security** — PBKDF2-SHA256 (200k iterations) password hashes, HMAC-signed expiring bearer tokens, constant-time
  comparisons, `SECRET_KEY` required in production, secrets only via environment, upload size/type limits,
  escaped UI output. Use HTTPS (TLS terminated by your proxy) in production.
* **Observability** — `audit_logs` records who (`user` / `agent:<name>` / `system`) did what; `usage_records`
  meters model, tokens and calls per agent; `GET /api/audit`, `GET /api/me`.
* **Cost control** — plan limits on AI calls and prepared applications; jobs are de-duplicated *before* any AI
  step; LLM use is limited to prose generation.
* **Analytics honesty** — `analytics.confirmed` contains measured counts; anything inferred (e.g. time saved)
  lives under `estimates` with its basis stated.

## 10. Scaling path (when needed, not before)

1. SQLite → PostgreSQL (`DATABASE_URL`); add Alembic migrations (tables are created with `create_all` today).
2. Replace FastAPI `BackgroundTasks` with a worker queue (Celery/RQ/Arq). `run_workflow(ctx, run_id)` is already
   idempotent and resumable, so it moves as-is.
3. Replace the in-process saved-search loop with a scheduler that enqueues `WorkflowRun`s.
4. Move rate limiting to Redis or the API gateway (the in-memory limiter is per-process); terminate TLS at the proxy.
5. Split agents into services only if a team or load profile demands it.

## Career platform modules

```mermaid
flowchart LR
    UI[web/app.js + web/pro.js] --> R[api/routes.py]
    UI --> P[api/routes_pro.py]
    P --> CA[agents/career] --> O[agents/orchestrator<br/>background runs]
    CA --> RC[agents/recommend] & IV[agents/interview] & LI[agents/linkedin]
    P --> ATS[services/ats] & DOC[services/docs] & MK[services/market] & DB_[services/dashboard]
    P --> B[services/billing] <-->|REST + signed webhooks| S[(Stripe)]
    O --> SRC[sources/boards<br/>Greenhouse, Lever, Arbeitnow, Adzuna]
```

- **Limits** are checked on the server. Feature usage is counted from audit rows, so the Activity log and the
  usage meters cannot disagree.
- **Billing**: Stripe is the source of truth. Webhooks are verified (HMAC, 5-minute tolerance) and applied once.
- **New tables**: subscriptions, invoices, stripe_events, interview_sessions, interview_events. They are created at
  start-up; no existing table changes shape.
