# AI-Powered Job Application Automation Agent

An approval-first, full-stack job search and application automation system. It discovers relevant opportunities from legitimate public sources, analyzes job fit against your resume, drafts personalized applications, and attaches your PDF resume — **never sending an email without your explicit approval and tamper-proof hash verification**.

## Architecture & Safety Principles

- **Approval-First Gate:** `GMAIL_SEND_ENABLED` defaults to `false`. Applications require explicit approval, computing a SHA-256 hash over `(recipient, subject, body, resume_id)`. Editing any field invalidates the approval hash.
- **No Fake Jobs:** Job discovery never seeds or fabricates listings.
- **Compliant Sources Only:** Uses official job APIs (Adzuna, Jooble, Remotive, Arbeitnow, JSearch) and public ATS boards (Greenhouse, Lever, Ashby) — never scrapes LinkedIn, Naukri, or Indeed.
- **Contact Verification:** Distinguishes `Verified` (official domain + MX check), `Public-unverified`, and `Unknown`. Jobs without verified HR emails enter `Apply via URL`.
- **Anti-Spam Safeguards:** Daily send cap (default `10/day`), randomized send delays, 30-day same-company cooldown, and DB-level unique constraints on `(normalized_company, normalized_job_title)`.
- **Security:** Single-owner `bcrypt` + `httpOnly` JWT cookie auth, Fernet-encrypted OAuth tokens at rest, PDF magic-bytes validation (`%PDF-`, 5 MB limit), and immutable audit logs.

---

## Project Structure

```text
ai-job-agent/
├── backend/
│   ├── alembic/              # SQLAlchemy 2.0 + Alembic migrations
│   ├── app/
│   │   ├── api/              # FastAPI endpoints (health, auth, profile, dashboard)
│   │   ├── ai/               # Pluggable AIProvider interface (Gemini -> Claude/OpenAI)
│   │   ├── database/         # Session management & initial profile seeding
│   │   ├── gmail/            # Phase 2/8 Gmail OAuth & email classification/sending
│   │   ├── jobs/             # Phase 3 public job APIs & ATS connectors
│   │   ├── models/           # SQLAlchemy 2.0 ORM models
│   │   ├── resume/           # Phase 5 PyMuPDF PDF extraction & version manager
│   │   ├── schemas/          # Pydantic v2 schemas
│   │   ├── services/         # Auth, Fernet crypto, approval hashing, audit logging
│   │   ├── utils/            # Logging & helpers
│   │   ├── config.py
│   │   └── main.py
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                 # Vite + React + TypeScript + Tailwind + TanStack Query
├── storage/resumes/          # UUID-named uploaded PDF resumes
├── tests/                    # Pytest test suite
├── .env.example
├── docker-compose.yml
└── README.md
```

---

## Environment Variables (`.env.example`)

Copy `.env.example` to `.env` before running locally or via Docker.

| Variable | Required | Description |
|---|---|---|
| `APP_NAME` | No | Display title for the FastAPI service (`AI Job Application Agent`). |
| `APP_ENV` | No | `development` or `production`. |
| `BACKEND_HOST` | No | Bind host for Uvicorn (`0.0.0.0`). |
| `BACKEND_PORT` | No | Port for backend API (`8000`). |
| `FRONTEND_URL` | No | Frontend origin URL (`http://localhost:5173`). |
| `CORS_ORIGINS` | Yes | Comma-separated allowed CORS origins for cookie auth. |
| `DATABASE_URL` | Yes | SQLite (`sqlite:///./ai_job_agent.db`) for local MVP or PostgreSQL (`postgresql+psycopg://...`) for production. |
| `OWNER_EMAIL` | Yes | Single-owner login email (`ankitraj727706@gmail.com`). |
| `OWNER_PASSWORD_HASH` | Yes | `bcrypt` hash of your dashboard login password. Never store plaintext password. |
| `JWT_SECRET_KEY` | Yes | 64-char random hex secret for signing session JWTs. |
| `JWT_ALGORITHM` | No | JWT signing algorithm (`HS256`). |
| `JWT_EXPIRE_MINUTES` | No | Session lifetime in minutes (`1440` = 24 hours). |
| `COOKIE_SECURE` | No | Set `true` behind HTTPS in production; `false` for `http://localhost`. |
| `TOKEN_ENCRYPTION_KEY` | Yes (Phase 2+) | Fernet key for encrypting stored Gmail OAuth tokens at rest. |
| `GOOGLE_CLIENT_ID` | Phase 2 | OAuth 2.0 Client ID from Google Cloud Console. |
| `GOOGLE_CLIENT_SECRET` | Phase 2 | OAuth 2.0 Client Secret from Google Cloud Console. |
| `GOOGLE_REDIRECT_URI` | Phase 2 | Must match Google Cloud authorized redirect URI (`http://localhost:8000/api/gmail/callback`). |
| `AI_PROVIDER` | Phase 4 | Active AI provider (`gemini` initially). |
| `GEMINI_API_KEY` | Phase 4 | Google Gemini API key (backend only, never exposed to frontend). |
| `GEMINI_MODEL` | Phase 4 | Gemini model ID (`gemini-2.5-flash`). |
| `ADZUNA_APP_ID` | Phase 3 (Opt.) | Adzuna API application ID. |
| `ADZUNA_APP_KEY` | Phase 3 (Opt.) | Adzuna API application key. |
| `JOOBLE_API_KEY` | Phase 3 (Opt.) | Jooble API key. |
| `JSEARCH_RAPIDAPI_KEY` | Phase 3 (Opt.) | JSearch RapidAPI key. |
| `GMAIL_SEND_ENABLED` | Safety | `true` by default after Phase 6–8 approval gates; set `false` to globally lock outgoing sends. |
| `DAILY_SEND_LIMIT` | No | Maximum outgoing applications per day (default `10`). |
| `COMPANY_COOLDOWN_DAYS` | No | Minimum days before re-contacting the same company (default `30`). |
| `MIN_SEND_DELAY_SECONDS` | No | Minimum randomized delay between sends (`45`). |
| `MAX_SEND_DELAY_SECONDS` | No | Maximum randomized delay between sends (`120`). |
| `STORAGE_DIR` | No | Local directory for uploaded PDF resumes (`./storage`). |
| `MAX_RESUME_SIZE_MB` | No | Maximum PDF upload size in MB (`5`). |

---

## Local Setup (Two Commands)

1. **Create `.env` and generate secrets:**
   ```bash
   cp .env.example .env
   python3 -c "import bcrypt; print('OWNER_PASSWORD_HASH=' + bcrypt.hashpw(b'YourStrongPassword', bcrypt.gensalt()).decode())"
   python3 -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_hex(32))"
   python3 -c "from cryptography.fernet import Fernet; print('TOKEN_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
   ```

2. **Run Backend (Terminal 1):**
   ```bash
   cd backend
   ../.venv/bin/alembic upgrade head
   ../.venv/bin/uvicorn app.main:app --reload --port 8000
   ```

3. **Run Frontend (Terminal 2):**
   ```bash
   cd frontend
   npm run dev
   ```

Or with Docker:
```bash
docker compose up --build
```

---

## Google Cloud Gmail OAuth Setup (Phase 2 & Phase 8)

1. Open Google Cloud Console → Create Project → Enable **Gmail API**.
2. Configure **OAuth Consent Screen** (External):
   - Add scopes: `https://www.googleapis.com/auth/gmail.readonly` and `https://www.googleapis.com/auth/gmail.send`.
   - **Important (7-day refresh token expiry):** Apps left in *Testing* mode expire OAuth refresh tokens every 7 days. For personal use, publish the app to **In Production** (you do not need Google verification for your own personal account; you will simply click *Advanced → Go to app* once during consent).
3. Create **OAuth 2.0 Client ID** (Web application) with redirect URI `http://localhost:8000/api/gmail/callback`.
4. Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to `.env`.

---

## Running Tests

```bash
cd ai-job-agent
.venv/bin/pytest -v
```

---

## Phase Checklist

- [x] **Phase 1:** Project initialization, SQLAlchemy 2 + Alembic schema, single-owner JWT cookie auth, Fernet crypto & approval-hash utilities, editable candidate profile (with GitHub, Portfolio, and LinkedIn), React + Tailwind dashboard shell (9 pages), Dockerfiles.
- [x] **Phase 2:** Gmail OAuth 2.0 (`gmail.readonly` + PKCE + Fernet-encrypted tokens), email classification (`recruiter_invite`, `interview_invite`, `job_alert`, `reply`, `rejection`, `other`), message-ID deduplication, and Gmail Inbox UI.
- [x] **Phase 3:** Public job APIs (Remotive, Arbeitnow, Adzuna, Jooble, JSearch) + ATS boards (Greenhouse, Lever, Ashby) + contact & MX verification (`Verified`, `Public-unverified`, `Unknown`).
- [x] **Phase 4:** Gemini AI analysis, match scoring, personalized email writer, and hallucination claim validator.
- [x] **Phase 5:** PDF resume upload (`%PDF-`, 5 MB cap, UUID storage), PyMuPDF text & skill extraction, versioning, and PDF attachment selection.
- [x] **Phase 6:** Tamper-proof approval queue (`Approve & Send`, `Edit Email`, `Reject`, `Save for Later`), SHA-256 approval hash, edit invalidation.
- [x] **Phase 7:** Application tracker, DB unique deduplication, 30-day same-company cooldown, reply/interview status updates, and audit logs.
- [x] **Phase 8:** Gmail `gmail.send` OAuth scope, MIME PDF attachment builder, daily send cap, and idempotency-key protection.
