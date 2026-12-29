# Clip2Carousel architecture

## System context

Clip2Carousel has a browser-based Next.js frontend and a Python FastAPI backend. The frontend coordinates the user flow; the backend owns transcript retrieval, consent enforcement, AI orchestration, rendering and file serving.

```mermaid
flowchart TB
    subgraph Client["Browser / Vercel"]
        User[User]
        UI[Next.js UI]
    end

    subgraph Backend["FastAPI service / Render"]
        Health["GET /health"]
        TranscriptRoute["POST /transcript"]
        GenerateRoute["POST /generate-carousel"]
        TranscriptService[Transcript service]
        Orchestrator[CrewAI orchestrator]
        Renderer[Pillow renderer]
        Static["/output_slides"]
    end

    subgraph Providers["External services"]
        Supadata[Supadata API]
        OpenRouter[OpenRouter model API]
        Postgres[(Neon PostgreSQL)]
    end

    User --> UI
    UI -->|Readiness polling| Health
    UI --> TranscriptRoute
    TranscriptRoute --> TranscriptService
    TranscriptService <-->|Read / write cache, consent and locks| Postgres
    TranscriptService -->|Native transcript or consent-approved AI transcript| Supadata
    UI -->|Transcript text + preferences| GenerateRoute
    GenerateRoute --> Orchestrator
    Orchestrator -->|Agent model requests| OpenRouter
    Orchestrator -->|Structured carousel data| GenerateRoute
    GenerateRoute --> Renderer
    Renderer -->|Write PNG files| Static
    UI -->|Load returned image paths| Static
```

## Main generation flow

1. The browser calls `GET /health` and waits for the API to become ready.
2. The browser submits a YouTube URL to `POST /transcript`.
3. The transcript service checks PostgreSQL for an existing transcript.
4. On a cache miss, it asks Supadata for native captions.
5. If native captions are unavailable, the API returns an AI-transcription consent prompt with a short-lived, one-time token. The browser must submit that token to continue.
6. The backend consumes the consent token, acquires a per-video generation lease, requests AI transcription from Supadata and persists the transcript.
7. The browser submits transcript text and presentation preferences to `POST /generate-carousel`.
8. The CrewAI workflow uses a content strategist agent followed by a carousel copywriting agent. The result is validated against the Pydantic carousel schema.
9. The backend renders each slide to a PNG file and returns the image paths.
10. The browser loads the images from `/output_slides/{filename}`.

## Component responsibilities

| Component | Responsibility |
|---|---|
| `frontend/app/page.tsx` | URL and preference inputs, readiness polling, consent interaction, API calls and result display. |
| `api.py` | FastAPI routes, request validation, CORS, error mapping and static image serving. |
| `transcript_service.py` | Supadata integration, cache access, consent-token lifecycle and generation locking. |
| `database.py` | PostgreSQL connection management through Psycopg. |
| `orchestrator.py` | CrewAI agent definitions, model configuration and structured content generation. |
| `renderer.py` | Converts structured slide data into PNG images using Pillow. |
| `supabase/transcripts.sql` | Defines the PostgreSQL tables used by transcript caching and coordination. |

## Data stores

- `transcripts`: transcript text keyed by video ID and language.
- `transcript_consents`: hashed one-time consent tokens, expiry and consumption timestamps.
- `transcript_generation_locks`: short-lived per-video leases to avoid duplicate concurrent AI transcript generation.

The SQL schema enables row-level security and grants table access to the backend service role. The application connects using `DATABASE_URL`; database credentials must never be sent to the browser.

## External dependencies and operational considerations

- Supadata provides native and consent-gated AI transcript retrieval.
- OpenRouter provides the language model API used by the CrewAI agents.
- Neon PostgreSQL stores transcripts and consent/coordination records.
- Render hosts the API and may spin down an idle service on its current plan. The frontend's health-check loop waits for the backend to wake.
- Vercel hosts the frontend. Its `NEXT_PUBLIC_API_URL` must point to the backend origin, while the backend's `FRONTEND_URL` must allow the deployed frontend origin.

## Important boundaries

- The browser never receives Supadata, OpenRouter or database credentials.
- AI transcription is a separate, explicit-consent path; a cache hit or native-caption retrieval does not require that AI-transcription consent flow.
- The generated PNG files are served by the backend's static `/output_slides` mount. They are not described here as durable object storage.
