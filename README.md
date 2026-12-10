# Clip2Carousel

Turn video transcripts into polished, AI-generated social media carousels.

Clip2Carousel takes transcript text, analyzes its key ideas, plans a slide-by-slide narrative, and generates branded carousel visuals.

## Project structure

- `api.py` — FastAPI endpoint for carousel generation
- `orchestrator.py` — AI-powered carousel content planning
- `renderer.py` — Slide rendering
- `pipeline/` — Transcript analysis, slide planning, and image generation
- `frontend/` — Next.js web interface
- `tests/` — Project tests

## Tech stack

- Python, FastAPI, Pydantic
- Next.js, React, TypeScript
- CrewAI and model APIs for content generation
- Image-generation pipeline for slide visuals

## Getting started

### Backend

1. Create and activate a Python virtual environment.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Configure the environment variables required by the integrations you use. Keep API keys in a local `.env` file; never commit secrets.
4. Start the API:

   ```bash
   uvicorn api:app --reload
   ```

### Frontend

1. Change into the frontend directory:

   ```bash
   cd frontend
   ```

2. Install dependencies and start the development server:

   ```bash
   npm install
   npm run dev
   ```

Check the frontend package scripts and backend configuration for any additional setup required by your environment.

## Security

Do not commit `.env` files, API keys, credentials, or generated private data. Use environment variables and the provided ignore rules.

## License

No license has been specified for this repository yet. Add a license before granting reuse rights.



## Transcript provider setup (Supadata + Neon PostgreSQL cache)

The backend uses Supadata for transcript retrieval and Neon PostgreSQL for persistent transcript caching, one-time AI consent tokens, and generation coordination.

Configure these backend environment variables:

- `SUPADATA_API_KEY` — required for Supadata transcript retrieval.
- `DATABASE_URL` — Neon PostgreSQL connection string. Use the pooled connection string for the deployed backend.

Keep all credentials secret and backend-only. Never expose them in frontend environment variables or commit them to Git.

Create a Neon PostgreSQL database and run the SQL schema in `supabase/transcripts.sql` using the Neon SQL Editor. This creates the transcript cache, one-time consent-token store, and per-video generation lease table.

AI transcription is deliberately unavailable unless persistent consent protection and generation coordination can be stored in the database.
