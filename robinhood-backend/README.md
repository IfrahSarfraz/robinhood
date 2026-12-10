# Robin Hood API: *Bharosamand madad, ab seedha zarooratmand tak*

Backend for **Robin Hood**, an AI-assisted donation coordination platform for Pakistan, with the assistant persona **Little John**.
FastAPI, Pydantic v2, SQLAlchemy 2 (async), SQLite for dev. Not affiliated with any real organisation.

**Design rule:** Gemini handles voice and image understanding, messy Urdu / Roman Urdu / English input, sourced organisation discovery, short explanations, message drafts, and calculator explanations. Matching, scoring, distance, blood compatibility, zakat/fitrana math, food eligibility, status changes, and timelines remain deterministic code tied to app data and reviewed rules.

## Quick start

```bash
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # then add Gemini and bootstrap admin credentials
uvicorn app.main:app --reload     # http://localhost:8000/docs
pytest                            # 136 tests, fully offline
```

The default setup does not insert demo users or placeholder organisations. Register donor and charity accounts through `/docs`. To approve real charities, set `BOOTSTRAP_ADMIN_EMAIL` and a private `BOOTSTRAP_ADMIN_PASSWORD` (12-72 bytes) in `.env` before the first run; the account is created once if the email is unused. Run `python -m app.seed` only when you explicitly want placeholder demo data. If the local database already contains sample rows from an earlier demo, `python -m app.seed --clear-demo` removes only rows marked `is_demo` and leaves real rows untouched.

The included frontend is served by the same FastAPI process at **http://localhost:8000/**. Sign-in, registration,
donation intake and matching, donor donation history, editable donor profile, personal and community impact, charity requests,
active pickups, and organisation profile use the `/api` endpoints. The screen illustrations and Robin Hood mark are bundled locally.
Authenticated pages require an account; with demo mode enabled, use the seeded demo accounts shown below.

`DEMO_MODE=false` is the `.env.example` default. The app requires a configured live provider instead of silently returning canned AI responses. Set `DEMO_MODE=true` only to seed clearly marked demo accounts and placeholder organisations and to use the offline MockProvider.

### Demo logins (only when seeded)
| Email | Role | Notes |
|---|---|---|
| `donor@demo` | donor | has donations in every status |
| `charity@demo` | charity | verified, owns "Demo Food Bank Islamabad", has an incoming request |
| `charity-pending@demo` | charity | shows the *pending verification* state |
| `admin@demo` | admin | verify/reject charities, config, flood mode |

Demo password: **`RobinHoodDemo#2026`** (override with `DEMO_PASSWORD`). All demo rows carry `is_demo: true`.
`python -m app.seed` deletes and recreates only `is_demo` rows (add `--reset-config` to also restore config defaults).

## Using Gemini (free tier)

1. Get a free key from **Google AI Studio**: https://aistudio.google.com/apikey
2. Put it in `.env`: `GEMINI_API_KEY=...`, `DEMO_MODE=false`, `LLM_PROVIDER=gemini`, and `LLM_REQUIRE_LIVE=true`. The live setting makes provider errors visible instead of substituting fixed templates. Do not run `python -m app.seed` for a real directory; it creates clearly marked placeholder demo organisations.
3. **Choose `LLM_MODEL` yourself.** It is intentionally not hardcoded: open AI Studio, pick a model that lists a free tier,
   and check its limits at https://ai.google.dev/gemini-api/docs/rate-limits . Free-tier availability changes over time. Then set `LLM_MODEL=<that model id>`.
4. Tune `LLM_MAX_CALLS_PER_MINUTE` to stay under the model's requests-per-minute limit (default 12).

The donation form sends voice recordings and uploaded photos to Gemini for transcription and extraction. Voice recording requires microphone permission and a secure browser context (localhost is allowed); recordings are limited to 4 MB and the browser form stops them after 45 seconds. If Gemini is not configured or its request fails, the API returns an error instead of pretending that a canned response came from the model.

When a donation has no eligible verified match, donors can ask Gemini to search the web for organisation leads using Google Search grounding. Each lead must include a URL returned in Gemini's grounding metadata and is labelled unverified. Search leads are not inserted into the organisation directory and cannot receive donations until registered and admin-verified. The selected model must support Google Search grounding; availability and request limits are controlled by Google.

The SDK usage (`google-genai`: `genai.Client(api_key=...)`, `client.aio.models.generate_content(..., config=GenerateContentConfig(system_instruction=..., response_mime_type="application/json"))`, `Part.from_bytes` for photos) was checked against the installed SDK (3.x).

**Free-tier controls built in:** one `intake` call per message; one `explain` call for all matches; in-memory TTL cache by function, normalized input, and audio digest; global per-minute call limiter; 429/5xx exponential backoff (max 2 retries); invalid JSON retried once. In live mode, `LLM_REQUIRE_LIVE=true` returns a clear API error instead of substituting canned AI text.
`ai_mode` values: `live`, `cached`, `demo` (offline mock), `fallback` (only when live calls are not required). LLM text is rejected if it contains a number not present in the input or a "certified safe" style claim.
API keys are read only from the environment (`SecretStr`), never logged or returned; `.env` is git-ignored.

The offline MockProvider (`app/llm/fixtures.json`) is only for explicit `DEMO_MODE=true` or `LLM_PROVIDER=mock` runs. In a live configuration, Gemini errors are surfaced to the client.

## Environment variables
`APP_NAME`, `ASSISTANT_NAME`, `TAGLINE_UR/ROMAN/EN` (branding, also served at `GET /api/config/branding`), `DATABASE_URL` (SQLite default; Postgres: `postgresql+asyncpg://...` + `pip install asyncpg`),
`FRONTEND_ORIGINS` (comma separated, default `http://localhost:5173`), `JWT_SECRET` (set one; otherwise an ephemeral secret is generated per process), `JWT_EXPIRE_MINUTES`,
`DEMO_MODE`, `DEMO_ALLOW_LIVE_LLM`, `DEMO_PASSWORD`, `LLM_PROVIDER` (`gemini|mock|openai_compatible`), `GEMINI_API_KEY`, `LLM_MODEL`, `LLM_REQUIRE_LIVE`, `LLM_TIMEOUT_SECONDS`,
`LLM_MAX_CALLS_PER_MINUTE`, `LLM_CACHE_TTL_SECONDS`, `LLM_BASE_URL` / `LLM_API_KEY` (any OpenAI-compatible endpoint: Groq, OpenRouter, Ollama), `RATE_LIMIT_POST` (default `30/minute` per IP).

## Data you MUST review before a real demo
Seeded config values are **placeholders** (flagged `is_placeholder`, responses carry `data.status: "placeholder"` + a warning): nisab gram weights and gold/silver prices, fitrana rate,
Eid dates (`UPDATE FROM OFFICIAL ANNOUNCEMENT`), the blood donation gap (confirm with your partner blood bank), and the food-safety time windows (verify with local food-safety guidance).
Update via `POST /api/admin/config` with a `source_url` (that clears the placeholder flag). Only the **Hanafi** zakat ruleset ships (silver nisab basis, 2.5%); add others only after scholar review.
The ~20 seeded organisations are invented placeholders ("VERIFY against official source before demo"); no phone numbers or donation links are fabricated.

## Privacy rules (enforced in `app/presenters.py`)
Before a charity accepts, it sees only an approximate location (~500 m grid), distance and a masked donor contact. Exact address, exact coordinates and donor phone appear only in `pickup_details` after `accept`
(status `pickup_confirmed`), and the reveal is written to the audit log. Public lists mask contacts. Logs never contain PII or secrets.

## Endpoint -> frontend service map
The included browser UI calls the backend endpoints directly through `app/frontend/static/js/app.js`; this map also documents the service boundaries for future clients.

| Endpoint | Role | Frontend service |
|---|---|---|
| `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` | public / any | `authService.register / login / me` |
| `POST /api/intake` | donor | `donationService.intake` |
| `POST /api/donations`, `GET /api/donations`, `GET /api/donations/{id}`, `POST /api/donations/{id}/cancel` | donor | `donationService.create / list / get / cancel` |
| `GET /api/donations/{id}/matches` | donor | `matchingService.getMatches` |
| `POST /api/donations/{id}/select` | donor | `matchingService.selectOrganisation` |
| `GET /api/donor/stats` | donor | `donationService.stats` |
| `GET /api/charity/overview`, `/requests`, `/pickups`, `/history` | charity | `charityService.overview / requests / pickups / history` |
| `POST /api/charity/requests/{match_id}/accept` / `decline` / `collected` | charity | `charityService.accept / decline / markCollected` |
| `GET/PUT /api/charity/profile` | charity | `charityService.getProfile / updateProfile` |
| `GET /api/notifications`, `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all` | any | `notificationService.list / markRead / markAllRead` |
| `POST /api/blood/requests`, `GET /api/blood/requests/{id}`, `POST /api/blood/requests/{id}/alert` | any | `bloodService.request / get / alertDonors` |
| `POST /api/blood/donors`, `GET /api/blood/alerts`, `POST /api/blood/alerts/{id}/respond` | any | `bloodService.registerDonor / myAlerts / respond` |
| `POST /api/zakat/calculate`, `POST /api/fitrana/calculate`, `GET /api/sadqa/suggestions` | public | `zakatService.*` |
| `GET /api/organisations`, `GET /api/impact`, `GET /api/config/branding`, `GET /api/categories` | public | `publicService.*` |
| `GET /api/admin/charities`, `POST /api/admin/charities/{id}/verify\|reject`, `GET/POST /api/admin/config`, `POST /api/admin/flood-mode` | admin | `adminService.*` |
| `POST /api/assistant/explain-match`, `POST /api/assistant/draft-messages` | donor/admin | `matchingService.explainMatch / draftMessages` |
| `GET /api/health` | public | n/a |

`POST /api/donations/{donation_id}/organisation-leads` uses Gemini Search grounding for city-specific organisation leads when there are no eligible verified matches. Results include grounding source URLs and remain unverified; the matching engine only uses registered, admin-verified organisations.

Errors always look like `{"error": "...", "message": "...", "field": "..."?}`.

## curl examples
```bash
B=http://localhost:8000
TOKEN=$(curl -s $B/api/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"donor@demo","password":"RobinHoodDemo#2026"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
AUTH="Authorization: Bearer $TOKEN"

# 1) understand a messy message
curl -s $B/api/intake -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"text":"mere paas 6 sardi ke kapray hain, acchi condition","lat":33.7077,"lng":73.0498}'

# 2) create the donation from the reviewed extraction, 3) see matches, 4) pick one
curl -s $B/api/donations -H "$AUTH" -H 'Content-Type: application/json' -d '{"category":"clothes","item_description":"6 winter jackets","quantity":6,"unit":"pieces","details":{"clothes_condition":"good","season":"winter"},"pickup_address":"House 1, F-8","lat":33.7077,"lng":73.0498,"language":"roman_ur"}'
curl -s $B/api/donations/ID/matches -H "$AUTH"
curl -s -X POST $B/api/donations/ID/select -H "$AUTH" -H 'Content-Type: application/json' -d '{"org_id":2}'

# public calculators
curl -s $B/api/zakat/calculate -H 'Content-Type: application/json' -d '{"cash_pkr":500000,"gold_grams":20,"liabilities_pkr":30000,"language":"en"}'
curl -s $B/api/fitrana/calculate -H 'Content-Type: application/json' -d '{"household_size":5,"language":"ur"}'
```

## Layout
`app/llm/` provider abstraction, Gemini/mock/OpenAI-compatible providers, cache, limiter, grounding guards, rule-based fallbacks · `app/services/` matching, food_safety, blood, zakat, flow (state machine), config_store ·
`app/routers/` HTTP layer · `app/presenters.py` privacy-safe response builders · `app/seed/` demo data · `app/frontend/` served HTML screens and API client · `tests/` pytest + httpx.

## Assumptions to confirm (see end of delivery notes)
Capacity is counted in donation `quantity` units. Organisations need `lat/lng` to be matchable (registration accepts them; admin/charity can add later via profile).
Calculators and sadqa suggestions are public (no login). Blood endpoints require login (any role).
