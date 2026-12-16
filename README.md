# ✈ JobPilotAI — AI Job Application Agent

**An AI-powered job search and application platform that helps people find jobs, analyze opportunities, tailor resumes, prepare applications, track progress, and prepare for interviews.**

Built by **Vinny**.

---

## 1. Project Overview

JobPilotAI is designed to automate the repetitive parts of finding and applying for jobs.

Instead of manually searching job boards, reviewing hundreds of job descriptions, rewriting resumes, and tracking applications in spreadsheets, users can use an AI agent to help manage the entire job search process.

The long-term goal is to build an intelligent job-search assistant that can work in the background, recommend relevant opportunities, prepare application materials, and submit applications when authorized by the user.

The platform should be useful for software engineers, data engineers, AI engineers, business analysts, recent graduates, and other job seekers.

### Main goals

- Find relevant jobs automatically.
- Analyze job descriptions and requirements.
- Calculate how well a candidate matches each position.
- Customize resumes for individual jobs.
- Generate personalized cover letters.
- Help complete application forms.
- Ask for approval before submitting applications when required.
- Track every application and its status.
- Prepare candidates for interviews.
- Reduce repetitive work through AI agents.
- Build a sustainable subscription-based business.

**Important:** This README describes the intended product. Features should be marked as implemented only after they have been tested in the actual application.


## At a glance

| | |
| --- | --- |
| **Stack** | Python 3.11+ · FastAPI · SQLAlchemy 2 (SQLite → PostgreSQL) · vanilla-JS web UI · optional Claude (Anthropic) |
| **Runs offline** | Yes. With no API key a deterministic provider and bundled sample jobs run the whole workflow. |
| **Core promise** | Agents *prepare*, you *approve*. Nothing is submitted without your approval, and nothing is recorded as submitted without proof. |

```mermaid
flowchart LR
    UI["Web UI"] --> API["FastAPI<br/>auth · REST"]
    API --> ORCH["Orchestrator<br/>(resumable runs)"]
    ORCH --> D["Discovery"] --> A["Analysis<br/>& match"] --> R["Resume +<br/>cover letter"] --> AP["Application<br/>agent"]
    D --- SRC[("Job sources<br/>pluggable")]
    R --- LLM[("LLM<br/>pluggable")]
    R --- TG{{"Truth guard"}}
    AP ==> HUMAN{{"👤 You approve"}} ==> CONN[("Submit connector<br/>pluggable")]
    CONN --> TRK["Tracker &<br/>analytics"]
    ORCH & D & A & R & AP & TRK --- DB[("Database<br/>+ audit log")]
```

Full diagrams (layers, sequence, application state machine, data model, extension points):
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

The original product specification this implementation follows is kept in
**[docs/PRODUCT_SPEC.md](docs/PRODUCT_SPEC.md)**.

## Why JobPilotAI is different

The job-search tool market splits into a few camps. Each solves one slice and creates its own problem. (This is a
general-knowledge comparison by category, not a feature audit of any named product — check current offerings
before relying on it.)

| Typical approach | The problem users hit | What JobPilotAI does instead |
| --- | --- | --- |
| **Mass auto-apply bots** (spray hundreds of applications) | Spam, mismatched roles, invented answers, accounts flagged by employers | Quality over volume: ranked matches, **you approve every application**, nothing recorded as submitted without proof, duplicates blocked |
| **Resume keyword optimisers** | Encourage stuffing in skills you don't have | **Truth guard + Proof Map**: only facts from your profile; missing keywords are *reported, never added* |
| **Job trackers / boards** | Passive spreadsheets; no help deciding where to aim | **Skill what-if simulator** tells you which skill would lift your scores most across *your* real job list |
| **Generic interview-prep chatbots** | Canned questions, no grading, can coach you to bluff | **Mock-interview grader** scores your actual answers (STAR, metrics, ownership) and warns when you claim skills you don't have |
| **Everything lives in someone's cloud** | Lock-in, opaque AI | Runs locally/offline, bring-your-own model (Claude or none), pluggable sources, **full audit log** |

### Signature features

* **Proof Map** — for every skill a job asks for: ✅ *proven* by a specific experience bullet, ⚠️ *listed only*
  (be ready to back it up) or ❌ *missing — don't claim it*.
* **Job Trust Score** — transparent signals for scam/ghost postings (pay-to-work fees, Telegram/WhatsApp contact,
  "no experience, $900/day", hidden employer, stale listing…). Signals you can verify, not accusations.
* **Skill what-if simulator** — "Learn Kubernetes → +12.7 average score across 2 of your jobs", with an honest
  learn-it-first plan. The agent never adds a skill you haven't earned.
* **Mock-interview coach** — type an answer to any generated question and get a score, STAR coverage, and fixes.
* **Follow-up / thank-you / recruiter-note drafts** — grounded in your profile, same truth check, never auto-sent.
* **Saved searches (+ optional scheduler)** — surface only *new* matches and notify you.
* **Breadth of roles** — 130+ recognised skills across engineering, AI/ML, security, product/design, marketing,
  finance/ops and healthcare, with sample listings in each.
* **Safety** — sign-in brute-force throttling, per-account isolation, one-click data deletion, light/dark UI.

### Quick start

```bash
git clone https://github.com/KodandaraoChellapilli/JobPilotAI
cd JobPilotAI
python -m venv .venv
# Windows PowerShell:  .\.venv\Scripts\Activate.ps1      macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn jobpilot.main:app --reload
```

Open <http://127.0.0.1:8000>, create an account, paste your resume on the **Profile** tab, review the parsed
draft, save, then search jobs or run the pipeline from the **Dashboard**. Interactive API docs: `/docs`.

---

## Career platform features

| Area | What you get |
|---|---|
| Discovery | Remotive, Arbeitnow, Greenhouse, Lever and Adzuna sources; filters for work mode, pay, skill, age and score; explained recommendations |
| Resume Studio | Tailored or base versions, fact-checked editor, 3 templates, ATS score and keyword analysis, comparison, PDF/DOCX/HTML/TXT export, PDF/DOCX import |
| LinkedIn | Profile review, headline and About drafts, and LinkedIn text to draft profile (paste only; nothing is scraped) |
| Interviews | Technical, behavioural and job-specific mock sessions, graded answers, history and analytics, STAR help, live Interview Buddy hints (dictation where the browser supports it), scheduling, 48-hour reminders, `.ics` download |
| Career agent | Background run that scans, ranks, optionally prepares and drafts follow-ups; next-best actions; skills roadmap; salary and company insights |
| Plans | Free, Starter, Professional and Premium with server-enforced limits, Stripe Checkout, billing portal and invoices |

The agent never submits an application or sends a message on its own. Salary and company figures come only from
postings you have collected, and the sample size is always shown. Interview Buddy is rule-based coaching on the
text you type or dictate; it does not join or listen to live calls.

### Integrations that need credentials

| Integration | Settings | Without them |
|---|---|---|
| Stripe payments | `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_STARTER/PROFESSIONAL/PREMIUM`, `PUBLIC_URL` | Everyone stays on Free; upgrade buttons are disabled |
| Claude (AI writing) | `ANTHROPIC_API_KEY` | Built-in deterministic writer |
| Adzuna jobs | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Source reports that it is not configured |
| Greenhouse / Lever boards | `GREENHOUSE_BOARDS`, `LEVER_COMPANIES` (no key) | Source reports that no boards are set |

**Stripe setup:** create three recurring Prices, copy their ids into the variables above, and add a webhook
endpoint `POST {PUBLIC_URL}/api/billing/webhook` for `checkout.session.completed`,
`customer.subscription.created/updated/deleted`, `invoice.paid` and `invoice.payment_failed`.
Card details are handled by Stripe and never reach this application.

## 2. How the AI Agent Works

The platform should work like a personal job-search assistant.

### Complete workflow

1. **Create a profile:** The user adds their resume, experience, education, skills, preferred locations, salary expectations, and target roles.
2. **Understand the candidate:** AI extracts skills, work experience, education, achievements, and career preferences.
3. **Search for jobs:** The system discovers suitable openings from supported job sources.
4. **Remove duplicates:** The system identifies repeated job listings so users do not waste time reviewing the same position.
5. **Analyze each job:** AI reviews required skills, responsibilities, qualifications, location, salary information, and experience requirements.
6. **Calculate a match score:** The system compares the job requirements with the user's actual background.
7. **Rank opportunities:** The most relevant jobs appear first.
8. **Tailor the resume:** AI highlights relevant, truthful experience and skills for the specific role.
9. **Generate a cover letter:** AI creates a letter based on the candidate and the employer's requirements.
10. **Prepare application answers:** The system drafts responses to common application questions using verified profile information.
11. **Fill application forms:** Where technically supported and permitted, the agent fills in the appropriate fields.
12. **Request approval:** The user reviews application details and approves submission when required.
13. **Submit the application:** The system submits only when authorized and supported by the job site's rules and available integration.
14. **Verify the result:** The platform records success only when it receives reliable confirmation.
15. **Track progress:** The application appears in the user's dashboard.
16. **Prepare for interviews:** AI generates likely questions, technical exercises, and behavioral interview practice.
17. **Improve recommendations:** The system uses user feedback and application outcomes to improve future job recommendations.

The user should always be able to pause the agent, review its work, edit information, and control what it does.

---

## 3. Complete Planned Feature List

### A. AI Candidate Profile

1. Resume upload and parsing.
2. AI-generated candidate profile.
3. Skills and technology extraction.
4. Education and certification tracking.
5. Work experience management.
6. Project and achievement management.
7. Target job titles and industries.
8. Preferred locations and remote-work preferences.
9. Salary expectations.
10. Work authorization information supplied by the user.
11. Career goals and employment preferences.
12. Editable profile information.
13. Multiple resume versions.
14. Reusable answers to common application questions.

### B. AI Job Discovery

15. Search jobs from supported sources.
16. Search by job title.
17. Search by skills and technologies.
18. Search by company.
19. Search by location.
20. Remote, hybrid, and onsite filters.
21. Salary filters when salary data is available.
22. Experience-level filters.
23. Employment-type filters.
24. Date-posted filters.
25. Company-specific job searches.
26. Job bookmarking.
27. Scheduled job searches.
28. New-job notifications.
29. Job listing deduplication.
30. Expired and unavailable listing detection where possible.
31. Search history.
32. Saved search configurations.

Job discovery must respect the access rules, rate limits, and terms of each source. The platform should prefer official APIs, authorized integrations, and permitted job feeds.

### C. AI Job Analysis and Matching

33. Job description analysis.
34. Required-skill extraction.
35. Preferred-skill extraction.
36. Experience requirement analysis.
37. Education and certification requirement analysis.
38. Responsibility analysis.
39. Location and work arrangement comparison.
40. Salary comparison when reliable information exists.
41. Candidate-to-job match score.
42. Missing-skill identification.
43. Strength and weakness analysis.
44. Qualification gap report.
45. Explanation of why a job is a good match.
46. Identification of possible disqualifying requirements.
47. Job priority ranking.
48. Personalized job recommendations.
49. Adjustable matching criteria.
50. Match-score history.

Match scores should be explainable estimates, not guarantees of being hired or passing an employer's ATS.

### D. AI Resume Builder

51. Resume creation from profile information.
52. Resume editing.
53. Job-specific resume tailoring.
54. Professional summary generation.
55. Relevant skills selection.
56. Experience bullet improvement.
57. Achievement-focused writing suggestions.
58. Keyword alignment with job descriptions.
59. ATS-friendly formatting checks.
60. Missing-keyword reports.
61. Grammar and spelling checks.
62. Duplicate or repetitive content detection.
63. Resume comparison between versions.
64. Resume version history.
65. Export to supported document formats.
66. Resume preview.
67. User approval before saving or using a tailored resume.

AI must not invent degrees, employers, job titles, certifications, skills, dates, or achievements.

### E. AI Cover Letters and Application Answers

68. Personalized cover letter generation.
69. Company-specific cover letters.
70. Role-specific cover letters.
71. Short application message generation.
72. Common application question answers.
73. Behavioral question response drafts.
74. Work experience summaries.
75. Project description generation.
76. Salary expectation response suggestions.
77. Availability response suggestions.
78. Answer reuse from the candidate's approved profile.
79. Answer editing and approval.
80. Detection of questions requiring additional user information.

The agent must ask the user when it does not have enough information to answer accurately. It must not guess answers to sensitive or legally important questions.

### F. AI Application Agent

81. Application workflow orchestration.
82. Application readiness checks.
83. Form-field identification.
84. Autofill for supported application forms.
85. Resume attachment where supported.
86. Cover letter attachment where supported.
87. Reusable application data.
88. Missing-field detection.
89. Application preview before submission.
90. User approval controls.
91. Application submission for supported and permitted workflows.
92. Submission confirmation tracking.
93. Failure detection.
94. Retry handling for safe, recoverable failures.
95. Duplicate-application prevention.
96. CAPTCHA or authentication interruption handling.
97. Manual completion instructions when automation cannot continue.
98. Application activity history.
99. Pause, resume, and stop controls.
100.  Per-site automation settings.

The platform must not bypass CAPTCHA, authentication protections, access restrictions, or website rules. When a site requires manual interaction, the agent should stop and guide the user.

### G. Application Tracking Dashboard

101. Dashboard overview.
102. Saved jobs list.
103. Jobs ready to apply for.
104. Applications in progress.
105. Submitted applications.
106. Interview-stage tracking.
107. Rejected application tracking.
108. Offer-stage tracking.
109. Withdrawn application tracking.
110. Application dates.
111. Company and job details.
112. Resume and cover letter used for each application.
113. Notes and reminders.
114. Follow-up date management.
115. Search and filter applications.
116. Export application records.
117. Application status timeline.
118. Manual status updates.
119. Duplicate submission warnings.
120. Application statistics.

### H. Analytics and Career Insights

121. Total jobs discovered.
122. Total jobs reviewed.
123. Total applications prepared.
124. Total applications submitted.
125. Interview conversion rate.
126. Response rate.
127. Application activity over time.
128. Match-score distribution.
129. Job source performance.
130. Resume-version performance.
131. Most requested skills.
132. Missing-skill recommendations.
133. Job-search activity summaries.
134. Time saved estimates.
135. Personalized career recommendations.

Analytics should distinguish confirmed results from estimates. For example, estimated time saved should not be presented as measured fact unless it is actually measured.

### I. AI Interview Preparation

136. Job-specific interview preparation.
137. Company research summaries.
138. Technical interview questions.
139. Behavioral interview questions.
140. Mock interviews.
141. Answer feedback.
142. STAR-method practice.
143. Coding question practice.
144. SQL practice questions.
145. Data engineering interview preparation.
146. AI engineering interview preparation.
147. System design interview preparation.
148. Resume-based interview questions.
149. Questions to ask interviewers.
150. Interview study plans.
151. Interview preparation progress tracking.

### J. AI Agent Architecture

152. Dedicated job discovery agent.
153. Job analysis agent.
154. Resume tailoring agent.
155. Cover letter agent.
156. Application preparation agent.
157. Application tracking agent.
158. Interview preparation agent.
159. Shared candidate profile and approved data.
160. Agent-to-agent task coordination.
161. Background task execution.
162. Task queues.
163. Retry and error handling.
164. Execution logs.
165. Token and model usage tracking.
166. Agent performance monitoring.
167. Human approval checkpoints.
168. Configurable agent permissions.
169. Workflow state management.
170. Safe task cancellation.

These agents can initially be implemented as separate services or modules within one application. A complex multi-agent architecture is not required before the core product works.

### K. Notifications and Reminders

171. New-job alerts.
172. High-match job alerts.
173. Application status notifications.
174. Interview reminders.
175. Follow-up reminders.
176. Resume review reminders.
177. Failed automation notifications.
178. Daily or weekly job-search summaries.
179. User-configurable notification preferences.
180. Email notifications.
181. Optional messaging integrations when supported.

### L. Web, Browser, and Mobile Experience

182. Responsive web application.
183. Candidate dashboard.
184. Profile management screens.
185. Job search interface.
186. Job detail and match analysis pages.
187. Resume editor.
188. Application review screen.
189. Application tracker.
190. Settings and permissions.
191. Browser extension as a planned feature.
192. Mobile-friendly interface.
193. Progressive Web App support as a planned option.
194. Windows-compatible browser access.
195. Accessible interface and clear error messages.

A browser extension, native mobile app, and desktop app are separate deliverables. They should not be described as available until implemented and tested.

### M. Security and Privacy

196. Secure authentication.
197. Password protection using established secure methods.
198. User-specific data access.
199. Secure session management.
200. Encryption in transit.
201. Secure handling of uploaded resumes.
202. Protected API credentials.
203. Secrets stored outside source control.
204. User data deletion controls.
205. Account management.
206. Consent and permission settings.
207. Application audit logs.
208. Agent action history.
209. Data retention settings.
210. Rate limiting and abuse prevention.
211. Error logging without unnecessary personal information.
212. Clear privacy policy.
213. Secure payment processing through a trusted provider.

Candidate resumes, contact details, work authorization information, and application answers must be treated as private data.

### N. Revenue and Subscription Management

214. Free plan.
215. Paid subscription plans.
216. Monthly billing.
217. Annual billing as an optional offering.
218. Plan-specific usage limits.
219. AI credit tracking.
220. Usage and cost dashboard.
221. Subscription upgrades and downgrades.
222. Subscription cancellation.
223. Payment failure handling.
224. Billing history.
225. Premium resume tools.
226. Premium job-matching features.
227. Premium interview preparation.
228. Higher application-preparation limits.
229. Optional team or career-coaching plans in the future.

These are planned commercial features. They require a billing integration, pricing decisions, usage controls, and appropriate testing before launch.

---

## 4. Proposed Subscription Plans

The following prices are initial ideas for testing, not finalized prices.

| Plan        | Proposed price | Possible features                                                                |
| ----------- | -------------: | -------------------------------------------------------------------------------- |
| Free        |       $0/month | Limited searches, basic matching, limited AI assistance                          |
| Starter     |      $15/month | More searches, tailored resumes, cover letters, application tracking             |
| Accelerator |      $30/month | Higher AI usage, more job analysis, interview preparation, automation assistance |
| Max         |      $50/month | Higher limits, advanced workflows, additional AI features, detailed analytics    |

Final plan limits should be based on real AI costs, user demand, job-source restrictions, and customer feedback.

Avoid promising unlimited applications or unlimited AI usage until the economics are understood.

---

## 5. How This Product Can Make Money

The goal is to build a useful product that can generate recurring revenue without allowing operating costs to exceed revenue.

### Revenue sources

1. Monthly subscriptions.
2. Annual subscriptions.
3. Premium resume and cover letter features.
4. Premium interview preparation.
5. Higher AI usage allowances.
6. Optional career-coaching services.
7. Future business or university partnerships.

### Example revenue scenarios

| Paying customers | Average monthly revenue per customer | Monthly revenue |
| ---------------: | -----------------------------------: | --------------: |
|              100 |                                  $15 |          $1,500 |
|              500 |                                  $20 |         $10,000 |
|            1,000 |                                  $25 |         $25,000 |
|            2,000 |                                  $25 |         $50,000 |

These are illustrative gross revenue scenarios, not profit forecasts. Actual results depend on customer acquisition, churn, payment fees, hosting, AI usage, support, and other costs.

### Cost-control strategy

- Use less expensive models for classification and simple extraction.
- Use stronger models only for tasks that benefit from them.
- Cache repeated job analyses when the job description has not changed.
- Deduplicate listings before running expensive AI tasks.
- Limit usage according to each subscription.
- Track cost per user and cost per completed workflow.
- Prevent accidental duplicate submissions.
- Allow users to review expensive operations before execution.
- Monitor failed tasks and unnecessary retries.
- Calculate gross margin before introducing unlimited plans.

The product should measure both customer value and the cost of delivering that value.

---

## 6. Technology Architecture

JobPilotAI is a **modular monolith**: one FastAPI service whose internals are separated into agents, services,
pluggable adapters and a data layer. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for diagrams.

```text
jobpilot/
├── main.py            App factory (settings, LLM, sources, connectors are injectable)
├── config.py          Environment settings + subscription plan limits
├── models.py db.py    SQLAlchemy data layer (every user row carries user_id)
├── api/               HTTP layer: routes, schemas, auth dependencies
├── agents/            profile · discovery · analysis · resume · cover_letter ·
│                      application · tracker · interview · orchestrator
├── services/          skills · job_analysis · matching · experience · dedupe ·
│                      truth_guard · security · ledger (audit, usage, limits)
├── llm/               Provider interface · offline heuristic · Anthropic Claude
└── sources/           Job-source interface · sample (offline) · Remotive API
web/                   Single-page UI        tests/   pytest suite
```

### Application layers

**Frontend** — responsive web UI: dashboard, profile + resume import, job search with match explanations,
tailored-resume preview, application review/approval, tracker, activity log.

**Backend** — authentication, candidate profile, job discovery & normalisation, matching and ranking, resume and
cover-letter generation, application workflow orchestration, tracking, plan limits and usage accounting.

**AI layer** — a provider interface (`generate(task, facts)`): the offline heuristic provider and Anthropic Claude
(`claude-sonnet-5-5` by default). Models only receive profile/job facts, outputs are validated by the **truth
guard**, and every call is metered (agent, model, tokens).

**Data layer** — users, profiles, jobs, match history, resume versions, applications (with timelines), workflow
runs, usage records, audit logs, notifications.

**Background processing** — workflow runs execute as background tasks with persisted step state, so they can be
resumed after failure and cancelled safely. (A dedicated queue is the planned scaling step.)

### Architecture principles

- Keep user data separated by account (foreign IDs return 404).
- Use structured data for critical application fields.
- Store workflow state so interrupted tasks can resume safely.
- Keep credentials and API keys out of source control.
- Log important agent actions.
- Avoid unnecessary infrastructure until the product needs it.
- Make external job sources, LLMs and submission connectors replaceable modules.
- Agents prepare; humans approve. Never record success without confirmation.

---

## 7. Repository Setup and Installation

### Requirements

Python 3.11 or newer. No database server is needed for development (SQLite is used by default).

### Install and run

```bash
git clone https://github.com/KodandaraoChellapilli/JobPilotAI
cd JobPilotAI
python -m venv .venv
```

Activate the environment — Windows PowerShell: `.\.venv\Scripts\Activate.ps1`; macOS/Linux: `source .venv/bin/activate`.

```bash
python -m pip install -r requirements.txt      # add requirements-dev.txt for tests
cp .env.example .env                           # optional: edit settings
python -m uvicorn jobpilot.main:app --reload   # http://127.0.0.1:8000
```

Or with Docker: `docker compose up --build` (set `SECRET_KEY` in `.env` first).

### Configuration (`.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | In `production`, `SECRET_KEY` is mandatory. |
| `DATABASE_URL` | `sqlite:///./jobpilot.db` | Any SQLAlchemy URL (e.g. PostgreSQL). |
| `SECRET_KEY` | random per start | Signs session tokens. Set a long random value to keep sessions across restarts. |
| `LLM_PROVIDER` | `auto` | `auto` uses Claude when `ANTHROPIC_API_KEY` is set, otherwise the offline provider. |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` | – / `claude-sonnet-5-5` | Enables Claude for summaries, letters, answer drafts and interview questions. |
| `SAVED_SEARCH_INTERVAL_MINUTES` | `0` | Auto-run saved searches every N minutes (0 = off). |
| `BROWSER_HEADLESS` / `BROWSER_CHANNEL` | `false` / – | Run the connector browser without a window / use an installed `chrome` or `msedge`. |
| `CONNECTOR_EXTRA_HOSTS` | – | Dev/test only: hosts treated as local replicas of ATS pages (e.g. `127.0.0.1`). |
| `JOB_SOURCES` | `sample` | Comma list: `sample` (offline demo data), `remotive` (public remote-jobs API). |

Never commit `.env`, API keys, or payment secrets (`.env` is git-ignored).

### Run the tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

### Verify the core workflow

1. Create an account → add a profile (or parse your resume text and review the draft).
2. Search jobs → see ranked results with an explanation, missing skills and red flags.
3. Open a job → tailor a resume (preview, keyword gaps, ATS checks) and approve it.
4. **Prepare application** → review cover letter and answers; supply anything the agent flagged as missing.
5. **Approve** → **Submit** (on a supported employer site the browser connector fills the real form; otherwise the manual hand-off applies — see below) →
   **I submitted it** with the confirmation reference → the tracker records it as *submitted*.

### Employer-site submission (browser connector)

JobPilotAI can fill the real application form on **Greenhouse, Lever, Ashby and Workable** using a browser
(Playwright). There is no public candidate-side API for these systems (their application APIs need the *employer's*
key), and posting straight to their form endpoints would bypass their anti-spam protection — so the connector drives
the same page you would, in a real browser.

```bash
python -m pip install -r requirements-browser.txt
python -m playwright install chromium      # or set BROWSER_CHANNEL=chrome / msedge to use the browser you already have
```

Choose a mode **per site** (Profile → *Employer-site automation*):

| Mode | What happens |
| --- | --- |
| `off` | Never touched; you apply manually (manual hand-off). |
| `assist` *(default)* | Opens the real page, fills it from your approved data, **stops**. You review and click Submit in the visible browser, then press **Verify** — it only counts once the site shows its confirmation. |
| `auto` | After filling, the agent clicks Submit and records *submitted* **only if the site displays a confirmation**; otherwise it stays *needs verification*. Requires an explicit terms acknowledgement. |

Rules the connector never breaks, in any mode: it never ticks consent/privacy boxes, never answers demographic
(EEO) questions (it picks the form's own "decline to self-identify" option), never bypasses a CAPTCHA or sign-in,
never submits with required answers missing (it tells you which), only opens allow-listed hosts over HTTPS, and
only runs on applications you have approved. Workday, iCIMS, Taleo, LinkedIn and Indeed are deliberately **not**
automated (account sign-in required or automation forbidden) and use the manual hand-off.

> **Honesty note.** The connector is tested end to end — real Chromium, real PDF résumé upload, real form
> submission — against local replicas of these layouts (`tests/ats_fixtures.py`). It has **not** been run against live
> employer sites, whose markup changes; field detection is label-based and generic, but expect to tune edge cases.
> You are responsible for complying with each site's terms of use. `assist` needs a visible browser, so on a headless
> server (`BROWSER_HEADLESS=true`) only `auto`/manual are practical.

### Core API

| Area | Endpoints |
| --- | --- |
| Auth | `POST /api/auth/register`, `/login`, `GET /api/me`, `DELETE /api/account` |
| Profile | `GET/PUT /api/profile`, `POST /api/profile/parse-resume`, `/parse-resume-file` |
| Jobs | `POST /api/jobs/search`, `/jobs/import`, `GET /api/jobs`, `/jobs/{id}`, `POST /jobs/{id}/bookmark`, `/interview-prep` |
| Resumes | `POST /api/jobs/{id}/resume`, `/resumes/base`, `GET /resumes`, `/resumes/{id}/export`, `/resumes/{a}/compare/{b}`, `POST /resumes/{id}/approve` |
| Applications | `POST /api/jobs/{id}/prepare`, `PUT /applications/{id}/answers`, `POST …/approve`, `…/submit`, `…/confirm`, `…/cancel`, `PUT …/status`, `PATCH …/notes` |
| Agents | `POST /api/workflows`, `GET /workflows/{id}`, `POST …/cancel`, `…/resume` |
| Insight | `GET /api/analytics`, `/audit`, `/notifications`, `/insights/skill-impact` |
| Differentiators | `GET /api/jobs/{id}/evidence` (Proof Map), `/jobs/{id}/trust`, `POST /jobs/{id}/interview-feedback`, `POST /applications/{id}/draft` |
| Employer sites | `GET /api/connectors`, `PUT /api/settings/automation`, `POST /api/applications/{id}/submit?connector=auto|browser|manual`, `POST …/verify` |
| Saved searches | `POST/GET /api/searches`, `POST /searches/{id}/run`, `/searches/run-all`, `DELETE /searches/{id}` |

---

## 8. Recommended Development Roadmap

### Phase 1: Working foundation

- Inspect and understand the existing repository.
- Fix setup and installation problems.
- Confirm the application starts reliably.
- Verify authentication and data storage.
- Create or improve the candidate profile.
- Add resume upload and parsing.
- Establish automated tests.

**Completion goal:** A user can create a profile and manage resume information.

### Phase 2: Job discovery and matching

- Integrate supported job sources.
- Normalize job records.
- Add search filters.
- Remove duplicate listings.
- Analyze job descriptions.
- Generate explainable match scores.
- Add saved jobs.

**Completion goal:** A user can discover and prioritize relevant jobs.

### Phase 3: Application preparation

- Generate tailored resumes.
- Generate cover letters.
- Prepare application answers.
- Add an answer library.
- Preview application materials.
- Require approval before using generated materials.

**Completion goal:** A user can prepare a job-specific application efficiently.

### Phase 4: AI agent workflows

- Add task orchestration.
- Add background job processing.
- Track workflow state.
- Add retries and error recovery.
- Add action logs.
- Add approval and cancellation controls.
- Add supported application-form automation.

**Completion goal:** The agent can reliably prepare applications and perform permitted tasks with user control.

### Phase 5: Tracking and interview preparation

- Build the application dashboard.
- Add application statuses and reminders.
- Add job-search analytics.
- Add interview questions.
- Add mock interview practice.
- Add personalized study plans.

**Completion goal:** Users can manage their job search from discovery through interview preparation.

### Phase 6: Monetization

- Measure AI and infrastructure costs.
- Define free and paid limits.
- Integrate a payment provider.
- Add subscription management.
- Track usage and subscription status.
- Test cancellation and failed-payment handling.
- Validate that each paid plan can be delivered profitably.

**Completion goal:** Customers can subscribe and use paid features with transparent limits.

### Phase 7: Expansion

- Add a browser extension if justified.
- Improve mobile usability.
- Add more authorized job-source integrations.
- Improve recommendations using user feedback.
- Consider partnerships and additional subscription options.

---

## 9. Testing Requirements

Before releasing a feature, test both normal and failure cases.

### Core tests

- Resume parsing with different document formats.
- Missing or incomplete candidate information.
- Job descriptions with unusual formatting.
- Duplicate job listings.
- Incorrect or missing salary data.
- AI output validation.
- Resume facts checked against source information.
- Failed AI requests.
- Expired sessions.
- Database errors.
- Interrupted background tasks.
- Duplicate-application prevention.
- User approval and cancellation.
- Application submission confirmation.
- Subscription limits.
- Payment failures.
- Account isolation and authorization.
- User data deletion.
- Usage accounting.

### Reliability rule

Do not display an application as submitted merely because the agent clicked a button. Record submission only when a reliable confirmation is available. Otherwise, use a status such as **Needs verification**.

---

## 10. Security, Compliance, and Responsible Automation

The platform must:

- Respect job-board and employer website terms.
- Use authorized access methods.
- Protect candidate data.
- Request permission before consequential actions.
- Avoid fabricating qualifications.
- Avoid guessing sensitive application answers.
- Stop when a website requires unsupported manual interaction.
- Never bypass authentication or CAPTCHA protections.
- Prevent accidental duplicate applications.
- Keep an auditable record of important actions.
- Let users edit and delete their information.
- Explain when AI-generated information needs review.
- Clearly distinguish recommendations from verified facts.

Users should retain control of their identity, personal information, applications, and final decisions.

---

## 11. Success Metrics

Measure whether the product is useful and commercially sustainable.

### Product metrics

- Relevant jobs discovered per user.
- Percentage of duplicate listings removed.
- Time required to prepare an application.
- Percentage of AI-generated documents accepted after review.
- Application workflow completion rate.
- Automation failure rate.
- User satisfaction.
- Interview invitation rate, when users voluntarily report it.

### Business metrics

- Free-to-paid conversion rate.
- Monthly recurring revenue.
- Customer acquisition cost.
- Subscription cancellation rate.
- Average revenue per paying user.
- AI cost per active user.
- Gross margin.
- Support cost per user.
- Retention by subscription plan.

Do not promise that using the product guarantees a job, an interview, or a particular response rate.

---

## 12. Future Improvements

Potential future features include:

- More job-source integrations.
- Additional AI model providers.
- Improved matching personalization.
- Resume performance comparisons.
- Interview scheduling assistance.
- Calendar integration.
- Additional notification channels.
- Browser extension.
- Mobile application.
- Career-coach tools.
- University and workforce-program partnerships.
- Employer-facing features, if validated by customer demand.

These are ideas for future development, not statements that the features are already available.

---

## 13. Product Principles

JobPilotAI should follow these principles:

1. **Useful first:** Solve the actual job-search problem before adding unnecessary complexity.
2. **Truthful AI:** Never invent candidate qualifications or job information.
3. **User control:** Let users review, approve, pause, and cancel important actions.
4. **Reliable automation:** Track workflow state and recover safely from failures.
5. **Privacy first:** Protect resumes, account information, and application records.
6. **Transparent costs:** Set subscription limits based on real operating costs.
7. **Explainable matching:** Show users why a job is recommended.
8. **Measurable progress:** Test features and measure real outcomes.
9. **Incremental development:** Improve the existing repository before rebuilding everything.
10. **Sustainable revenue:** Build a product people value enough to pay for.

---

## 14. About the Creator

**Created by Vinny**

The goal is to build a practical AI-powered job application platform that reduces repetitive work and helps job seekers spend more time preparing for opportunities that fit their skills.

The long-term vision is a personal AI job-search agent that can discover opportunities, analyze requirements, prepare truthful applications, manage application progress, and support interview preparation while keeping the user in control.

---

## 15. Project Status

**Development status:** Working MVP foundation (v0.1.0). The core "find → analyse → tailor → prepare → approve →
track" loop is implemented with a 100+-test automated suite (including real-browser connector tests) and a browser click-through of every screen. Items are marked only as far as they were verified.

- `[x]` Implemented and tested.
- `[ ]` Planned or not yet completed.
- `[~]` Partially implemented or awaiting verification.

**Profile & resume**
- [x] Account registration/login, expiring sessions, per-account data isolation, account + data deletion
- [x] Resume text parsing into an editable draft profile (`.txt`/`.md` upload or pasted text)
- [~] PDF / Word resume parsing (paste the text instead)
- [x] Truthful job-specific resume tailoring, fact check, version history, comparison, approval
- [x] Missing-keyword report, ATS-style checks, duplicate/repeated-word checks
- [~] Resume export (Markdown, text, printable HTML) — PDF/DOCX export not yet built

**Discovery & matching**
- [x] Pluggable job sources, normalisation, cross-source de-duplication, manual job import
- [~] Remotive live source (written against its public API; not exercised against the live service in tests)
- [x] Skill/requirement/salary/work-mode extraction, explainable match score, gaps and disqualifier flags
- [x] Saved searches, on-demand and optional scheduled runs (new-job notifications)
- [x] Job Trust Score (scam/ghost-posting signals)
- [ ] Expired-listing detection against live sources

**Applications & agents**
- [x] Cover letters and answer drafts grounded in profile facts; sensitive answers never guessed
- [x] Approval checkpoint, duplicate prevention, confirmation-based submission status, CAPTCHA/login stop
- [x] Resumable, cancellable multi-step workflow with logs, usage metering and plan limits
- [x] Browser connector for Greenhouse / Lever / Ashby / Workable: form fill, PDF résumé upload, per-site `off|assist|auto`, confirmation-based verification, CAPTCHA/consent/EEO guardrails (`[~]` verified against local replicas, **not** live employer sites)
- [x] Per-site automation settings (with terms acknowledgement for `auto`)
- [ ] Workday / iCIMS / Taleo (need account sign-in) — intentionally manual
- [ ] Live-site validation of each ATS adapter, CAPTCHA-free partner/API integrations

**Tracking, insight, interview**
- [x] Application tracker with timeline, notes, follow-ups, CSV export, analytics (confirmed vs. estimated)
- [x] Interview questions, resume-based questions, STAR template, study plan
- [x] Mock-interview answer grading, Proof Map, skill what-if simulator, follow-up/thank-you/recruiter drafts
- [ ] Voice/video mock interviews, coding/SQL practice

**Platform**
- [x] Claude provider via the Anthropic SDK (`[~]` not exercised live in tests — offline provider is what the tests cover)
- [x] Responsive web UI, Docker support
- [x] Sign-in / sign-up rate limiting (in-memory; use a gateway or Redis for multi-process)
- [ ] Email/messaging notifications (in-app notifications only), password reset
- [ ] Payments, subscription management, billing history (plan *limits* exist; no billing)
- [ ] Browser extension, mobile app, data-retention settings, Alembic migrations

Do not mark planned features as complete until they have been tested.

**Built by Vinny.**

## Deploy to Vercel

1. `npx vercel login`, then `npx vercel link` in this folder.
2. In the Vercel dashboard, open the project, go to **Storage** and add a Postgres database (for example Neon).
   It sets `DATABASE_URL`. Without one the site runs in demo mode and **loses all data** without warning.
3. `npx vercel env add SECRET_KEY production` and paste a long random value.
4. `npx vercel deploy --prod`.

On Vercel, agent runs finish inside the request (60s limit), scheduled saved searches are off, employer-site browser
automation is unavailable (applications use the manual hand-off), and uploads are limited to about 4.5 MB.
