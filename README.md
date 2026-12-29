<div align="center">

<img src="frontend/public/logo.png" alt="Clip2Carousel logo" width="180" />

# Clip2Carousel

**Turn YouTube videos into polished, AI-generated social media carousels.**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Open%20Clip2Carousel-06b6d4?style=for-the-badge)](https://clip2carousel.vercel.app)
[![Frontend](https://img.shields.io/badge/Frontend-Next.js-black?style=flat-square&logo=next.js)](https://nextjs.org/)
[![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com/)

[Live application](https://clip2carousel.vercel.app) · [Architecture](docs/architecture.md) · [Setup guide](#getting-started)

</div>

Clip2Carousel accepts a YouTube video URL, retrieves its transcript, uses AI agents to identify the most useful ideas and arrange them into a slide narrative, then renders the slides as downloadable images.

> **Demo note:** The hosted backend may take a short time to wake after inactivity. The frontend checks the backend health endpoint before starting a generation request.

## What it does

1. Accepts a YouTube video URL and optional content direction.
2. Retrieves available captions through Supadata.
3. If native captions are unavailable, asks the user for explicit consent before requesting AI transcription.
4. Caches transcripts in PostgreSQL to avoid unnecessary repeat requests.
5. Uses CrewAI agents and an OpenRouter model to analyse the transcript and write structured carousel slides.
6. Renders the resulting slides as PNG images and returns them to the frontend.

## Live demo

**[Open Clip2Carousel](https://clip2carousel.vercel.app)**

The public frontend is hosted on Vercel and the API is hosted separately. Availability depends on the configured third-party services and their quotas.

## Architecture

The diagram below shows the main request path and the supporting services. See [the architecture document](docs/architecture.md) for component responsibilities and endpoint details.

```mermaid
flowchart TD
    U[User / Browser] --> FE[Next.js frontend]
    FE -->|GET /health| API[FastAPI backend]
    FE -->|POST /transcript| TS[Transcript service]
    TS <--> DB[(Neon PostgreSQL)]
    TS -->|Native captions| SD[Supadata]
    TS -->|Consent-gated AI transcript| SD
    FE -->|POST /generate-carousel| API
    API --> ORCH[CrewAI orchestrator]
    ORCH --> LLM[OpenRouter model API]
    ORCH -->|Structured slide content| API
    API --> R[ Pillow slide renderer ]
    R --> OUT[PNG files: output_slides]
    FE -->|Fetch slide images| API
    API --> OUT
```

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript |
| API | Python 3.11, FastAPI, Uvicorn |
| AI orchestration | CrewAI, Pydantic, OpenRouter |
| Transcript provider | Supadata |
| Transcript persistence | Neon PostgreSQL, Psycopg |
| Slide rendering | Pillow |
| Hosting | Vercel (frontend), Render (backend) |

## Repository structure

```text
.
├── api.py                     # FastAPI routes and request models
├── orchestrator.py            # CrewAI agents and structured carousel generation
├── transcript_service.py      # Supadata retrieval, consent, cache and generation locks
├── database.py                # PostgreSQL connection helper
├── renderer.py                # PNG slide rendering
├── requirements.txt           # Full pinned Python environment snapshot
├── requirements-deploy.txt    # Lean backend runtime dependencies
├── .env.example               # Backend environment variable template
├── frontend/
│   ├── app/                   # Next.js application
│   ├── public/                # Static frontend assets
│   └── .env.local.example     # Frontend environment template
├── pipeline/                  # Supporting content and image-generation pipeline
├── supabase/
│   └── transcripts.sql        # PostgreSQL schema for transcript-related tables
├── tests/                     # Unit tests and manual diagnostic scripts
└── docs/
    └── architecture.md        # Detailed architecture and request flow
```

## Getting started

### Prerequisites

- Python **3.11**
- Node.js **20.9 or later** and npm
- A PostgreSQL database (the hosted project uses Neon)
- API credentials for Supadata and OpenRouter
- Git

### 1. Clone the repository

```bash
git clone https://github.com/ayush-maniyar/Carousel_Maker.git
cd Carousel_Maker
```

### 2. Configure the backend

Create and activate a virtual environment.

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

Install the backend runtime dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements-deploy.txt
```

The deployment requirements file is the lean runtime install. `requirements.txt` is a larger, pinned environment snapshot and may install additional machine-learning packages that are not required to run the hosted API.

Copy the backend environment template:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
cp .env.example .env
```

Fill in the backend values in `.env`:

| Variable | Required | Purpose |
|---|---:|---|
| `SUPADATA_API_KEY` | Yes | Authenticates transcript requests to Supadata. |
| `DATABASE_URL` | Yes for transcript flow | PostgreSQL connection string used for transcript cache, consent tokens and generation locks. |
| `OPENROUTER_API_KEY` | Yes for carousel generation | Authenticates AI model requests. |
| `FRONTEND_URL` | Recommended | Allowed frontend origin for CORS; local default is `http://localhost:3000`. |

Never put backend credentials in a `NEXT_PUBLIC_*` variable or commit a populated `.env` file.

### 3. Create the PostgreSQL tables

Create a PostgreSQL database, then execute the SQL in [`supabase/transcripts.sql`](supabase/transcripts.sql) using your database provider's SQL editor.

The schema creates:

- `transcripts` — cached transcript text by video and language.
- `transcript_consents` — hashed, expiring, one-time AI transcription consent tokens.
- `transcript_generation_locks` — database-backed coordination for concurrent transcript generation.

The backend uses the PostgreSQL connection string in `DATABASE_URL`. The schema file is plain PostgreSQL SQL and can be run against Neon.

### 4. Start the backend

From the repository root, with the virtual environment activated:

```bash
uvicorn api:app --reload --host 127.0.0.1 --port 8000
```

Check that the API is running:

- Health check: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
- Interactive API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

The health endpoint should return JSON with `"status": "ok"`.

### 5. Configure and start the frontend

Open a second terminal:

```bash
cd frontend
```

Install the exact dependencies from the lockfile:

```bash
npm ci
```

Copy the frontend environment template.

**Windows PowerShell**

```powershell
Copy-Item .env.local.example .env.local
```

**macOS / Linux**

```bash
cp .env.local.example .env.local
```

The local frontend configuration should point to the backend:

```dotenv
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

Start the development server:

```bash
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

### 6. Generate a carousel

1. Paste a supported YouTube video URL.
2. Optionally provide content direction for the intended audience or tone.
3. Choose the slide count, colour scheme and visual vibe.
4. Start generation.
5. If native captions are unavailable, review the AI-transcription consent prompt before continuing.
6. When generation completes, view or download the rendered slide images.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Backend readiness check. |
| `POST` | `/transcript` | Retrieves or generates a transcript, subject to consent where required. |
| `POST` | `/generate-carousel` | Generates structured slide content and renders PNG files. |
| `GET` | `/output_slides/{filename}` | Serves a rendered slide image. |

Interactive request schemas are available at `/docs` while the backend is running.

## Testing and validation

The repository contains a mixture of Python `unittest` tests and manual diagnostic scripts. The manual scripts can call external services, require local assets, or depend on hardware and credentials; they should not be treated as a single automated test suite.

Run the focused unit tests from the repository root after installing the backend dependencies:

```bash
python -m unittest discover -s tests -p "test_transcript_service.py" -v
python -m unittest discover -s tests -p "test_renderer.py" -v
```

Other files in `tests/` include manual API, model-provider, image-generation, video-download and local vision diagnostics. Review each script before running it; some require API keys, a running local backend, FFmpeg, downloaded media or a compatible GPU.

**Verification status:** Tests have not been executed as part of this documentation update. No test coverage percentage or passing-test claim is made here. Record the actual command, environment and result when you run them.

## Deployment overview

The deployed application uses separate frontend and backend services:

- Frontend: [Vercel deployment](https://clip2carousel.vercel.app)
- Backend: [Render API](https://carousel-maker-api.onrender.com)
- Backend health: [Render health endpoint](https://carousel-maker-api.onrender.com/health)

For the hosted backend, configure `SUPADATA_API_KEY`, `DATABASE_URL`, `OPENROUTER_API_KEY` and `FRONTEND_URL` as Render environment variables. Configure `NEXT_PUBLIC_API_URL` in the Vercel project to point to the backend API origin. Redeploy the relevant service after changing environment variables.

The Render service may sleep when idle on its current plan. The frontend waits for `/health` before beginning transcript retrieval.

## Security and privacy notes

- Keep API keys and database credentials on the backend only.
- Never commit `.env`, `.env.local`, or populated environment files.
- AI transcription is requested only after the user has been shown a consent prompt when native captions are unavailable.
- Consent tokens are stored as hashes and expire; the database also coordinates concurrent transcript generation.
- Do not expose the database service-role credentials or connection string to the browser.

## License

**This repository is currently unlicensed.** No permission is granted here to copy, modify, distribute or use the project under an open-source license. All rights remain with the applicable copyright holder unless a separate license is added.

A specific license (for example, MIT or Apache-2.0) requires an explicit project-owner decision. No license has been selected or added as part of this documentation update.
