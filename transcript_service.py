import hashlib
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from database import get_connection

import requests

logger = logging.getLogger(__name__)


SUPADATA_BASE_URL = "https://api.supadata.ai/v1"
CONSENT_TTL_SECONDS = 600
GENERATION_LOCK_SECONDS = 600
WAIT_FOR_CACHE_SECONDS = 150


class TranscriptUnavailable(Exception):
    """Raised when native captions do not exist and AI consent is required."""


class ConsentError(Exception):
    """Raised when the one-time AI transcription consent token is invalid."""


class CacheUnavailable(Exception):
    """Raised when the transcript cache cannot be checked reliably."""


def _supadata_headers() -> dict[str, str]:
    api_key = os.getenv("SUPADATA_API_KEY")
    if not api_key:
        raise RuntimeError("SUPADATA_API_KEY is not configured on the backend.")
    return {"x-api-key": api_key, "Accept": "application/json"}


def _cache_configured() -> bool:
    return bool(os.getenv("DATABASE_URL"))


def _cache_get(
    video_id: str, preferred_language: str | None = None
) -> dict[str, Any] | None:
    if not _cache_configured():
        return None

    query = """
        SELECT video_id, language, transcript_text, source
        FROM transcripts
        WHERE video_id = %s
    """
    params: tuple = (video_id,)

    if preferred_language:
        query += " AND language = %s"
        params = (video_id, preferred_language)

    query += " ORDER BY created_at ASC LIMIT 1"

    try:
        with get_connection() as conn:
            return conn.execute(query, params).fetchone()
    except Exception as exc:
        logger.exception(
            "Transcript cache lookup failed for video ID %s", video_id
        )
        raise CacheUnavailable(
            "The transcript cache is temporarily unavailable. Please retry shortly."
        ) from exc


def get_cached_transcript(
    video_id: str, preferred_language: str | None = None
) -> dict[str, Any] | None:
    # Prefer the requested language, but fall back to any cached language.
    return _cache_get(video_id, preferred_language) or (
        _cache_get(video_id) if preferred_language else None
    )


def cache_transcript(
    video_id: str,
    language: str,
    transcript_text: str,
    source: str,
    *,
    required: bool = False,
) -> bool:
    """Upsert a transcript and confirm persistence, retrying safely if needed."""

    if not _cache_configured():
        if required:
            raise RuntimeError(
                "Neon is not configured; refusing to lose an AI-generated transcript."
            )
        return False

    language = language or "und"
    last_error: Exception | None = None

    for attempt in range(3):
        try:
            with get_connection() as conn:
                row = conn.execute(
                    """
                    INSERT INTO transcripts (
                        video_id, language, transcript_text, source
                    )
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (video_id, language)
                    DO UPDATE SET
                        transcript_text = EXCLUDED.transcript_text,
                        source = EXCLUDED.source
                    RETURNING video_id, language, transcript_text, source
                    """,
                    (video_id, language, transcript_text, source),
                ).fetchone()

            if row and row["transcript_text"] == transcript_text:
                return True

            last_error = RuntimeError(
                "Neon did not confirm the saved transcript."
            )

        except Exception as exc:
            last_error = exc
            logger.warning(
                "Transcript cache write attempt %s failed for video ID %s",
                attempt + 1,
                video_id,
                exc_info=True,
            )

        # The write may have succeeded even if its response was lost.
        # Read it back before attempting another write.
        try:
            saved = _cache_get(video_id, language)
            if saved and saved.get("transcript_text") == transcript_text:
                return True
        except Exception as exc:
            last_error = exc
            logger.warning(
                "Transcript cache verification attempt %s failed for video ID %s",
                attempt + 1,
                video_id,
                exc_info=True,
            )

        if attempt < 2:
            time.sleep(attempt + 1)

    logger.error(
        "Transcript cache persistence could not be confirmed for video ID %s",
        video_id,
    )

    if required:
        raise RuntimeError(
            "AI transcription completed, but its transcript could not be confirmed in Neon. "
            "The result was not marked successful. Please retry after the database issue is resolved."
        ) from last_error

    return False


def _issue_consent_token(video_id: str) -> str:
    if not _cache_configured():
        raise RuntimeError(
            "Persistent consent protection is unavailable. "
            "Configure the Neon database before enabling AI transcription."
        )

    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=CONSENT_TTL_SECONDS
    )

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO transcript_consents (
                token_hash, video_id, expires_at
            )
            VALUES (%s, %s, %s)
            """,
            (token_hash, video_id, expires_at),
        )

    return token


def _consume_consent_token(video_id: str, token: str) -> None:
    if not token or not _cache_configured():
        raise ConsentError("Please approve AI transcription again.")

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE transcript_consents
            SET consumed_at = %s
            WHERE token_hash = %s
              AND video_id = %s
              AND consumed_at IS NULL
              AND expires_at > %s
            RETURNING token_hash
            """,
            (
                datetime.now(timezone.utc),
                token_hash,
                video_id,
                datetime.now(timezone.utc),
            ),
        ).fetchone()

    if not row:
        raise ConsentError(
            "Your consent expired or was already used. Please try again."
        )


def _acquire_generation_lock(video_id: str) -> str | None:
    """Acquire a database-backed lease; a unique video_id allows only one owner."""

    if not _cache_configured():
        raise RuntimeError(
            "Neon is required to coordinate transcript generation."
        )

    now = datetime.now(timezone.utc)
    owner = secrets.token_urlsafe(24)
    expires_at = now + timedelta(seconds=GENERATION_LOCK_SECONDS)

    with get_connection() as conn:
        conn.execute(
            """
            DELETE FROM transcript_generation_locks
            WHERE video_id = %s AND expires_at < %s
            """,
            (video_id, now),
        )

        row = conn.execute(
            """
            INSERT INTO transcript_generation_locks (
                video_id, owner_token, expires_at
            )
            VALUES (%s, %s, %s)
            ON CONFLICT (video_id) DO NOTHING
            RETURNING owner_token
            """,
            (video_id, owner, expires_at),
        ).fetchone()

    return row["owner_token"] if row else None


def _release_generation_lock(video_id: str, owner: str) -> None:
    try:
        with get_connection() as conn:
            conn.execute(
                """
                DELETE FROM transcript_generation_locks
                WHERE video_id = %s AND owner_token = %s
                """,
                (video_id, owner),
            )
    except Exception:
        logger.exception(
            "Could not release transcript generation lock for video ID %s",
            video_id,
        )



def _wait_for_cached_transcript(
    video_id: str, preferred_language: str | None
) -> dict[str, Any] | None:
    deadline = time.monotonic() + WAIT_FOR_CACHE_SECONDS
    while time.monotonic() < deadline:
        cached = get_cached_transcript(video_id, preferred_language)
        if cached and cached.get("transcript_text"):
            return cached
        time.sleep(3)
    return None


def _poll_supadata_job(job_id: str) -> dict[str, Any]:
    headers = _supadata_headers()
    deadline = time.monotonic() + 180
    transient_attempt = 0

    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            response = requests.get(
                f"{SUPADATA_BASE_URL}/transcript/{job_id}",
                headers=headers,
                timeout=20,
            )
            if response.status_code == 429 or response.status_code >= 500:
                transient_attempt += 1
                if transient_attempt > 5:
                    response.raise_for_status()
                time.sleep(min(2 ** transient_attempt, 12))
                continue
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise RuntimeError("Supadata returned an invalid job response.")
            transient_attempt = 0
        except (requests.Timeout, requests.ConnectionError):
            transient_attempt += 1
            if transient_attempt > 5:
                raise RuntimeError("Could not check the Supadata job after several retries.")
            time.sleep(min(2 ** transient_attempt, 12))
            continue

        status = result.get("status")
        if status == "completed":
            completed = result.get("result") or result
            if not isinstance(completed, dict):
                raise RuntimeError("Supadata returned an invalid completed transcript.")
            return completed
        if status == "failed":
            error = result.get("error") or {}
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise RuntimeError(str(message or "Transcript generation failed."))
        if status not in {"queued", "processing", "pending", None}:
            raise RuntimeError(f"Supadata returned an unknown job status: {status}")

    raise TimeoutError("Supadata transcript job took too long. Please try again.")


def fetch_supadata_transcript(video_url: str, mode: str) -> dict[str, Any]:
    try:
        response = requests.get(
            f"{SUPADATA_BASE_URL}/transcript",
            params={"url": video_url, "text": "true", "mode": mode},
            headers=_supadata_headers(),
            timeout=45,
        )
    except (requests.Timeout, requests.ConnectionError) as exc:
        # Do not blindly retry the generation request: the provider may have accepted it.
        raise RuntimeError("Could not reach Supadata. Please retry shortly.") from exc

    if response.status_code == 202:
        try:
            job = response.json()
            job_id = job.get("jobId") if isinstance(job, dict) else None
            if not job_id:
                raise RuntimeError("Supadata accepted the request but did not return a job ID.")
        except ValueError as exc:
            raise RuntimeError("Supadata returned an invalid job response.") from exc
        result = _poll_supadata_job(str(job_id))
    else:
        try:
            result = response.json()
        except ValueError:
            result = {}

        if response.status_code >= 400:
            error_code = result.get("error") if isinstance(result, dict) else None
            message = result.get("message") if isinstance(result, dict) else None
            message = message or "Supadata could not retrieve this transcript."
            if mode == "native" and error_code == "transcript-unavailable":
                raise TranscriptUnavailable(message)
            response.raise_for_status()
            raise RuntimeError(f"Supadata request failed ({response.status_code}): {message}")

    if not isinstance(result, dict):
        raise RuntimeError("Supadata returned an invalid transcript response.")

    content = result.get("content", "")
    if isinstance(content, list):
        content = " ".join(
            item.get("text", "") for item in content if isinstance(item, dict)
        )
    transcript_text = str(content).strip()
    if not transcript_text:
        if mode == "native":
            raise TranscriptUnavailable("No native captions are available for this video.")
        raise RuntimeError("Supadata returned an empty transcript.")

    return {
        "text": transcript_text,
        "language": result.get("lang") or "und",
        "available_languages": result.get("availableLangs") or [],
    }


def _cached_response(cached: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": cached["transcript_text"],
        "language": cached.get("language") or "und",
        "source": cached.get("source") or "cache",
        "cached": True,
        "available_languages": [],
    }


def get_video_transcript(
    video_id: str,
    video_url: str,
    consent_token: str | None = None,
    preferred_language: str | None = None,
) -> dict[str, Any]:
    cached = get_cached_transcript(video_id, preferred_language)
    if cached and cached.get("transcript_text"):
        logger.info("transcript_cache_hit video_id=%s source=%s language=%s", video_id, cached.get("source") or "unknown", cached.get("language") or "und")
        return _cached_response(cached)

    logger.info("transcript_cache_miss video_id=%s", video_id)

    if consent_token:
        _consume_consent_token(video_id, consent_token)
        owner = _acquire_generation_lock(video_id)
        if owner is None:
            cached = _wait_for_cached_transcript(video_id, preferred_language)
            if cached:
                return _cached_response(cached)
            return {
                "status": "generation_in_progress",
                "message": "Another request is already generating this transcript. Please retry in a moment.",
            }

        try:
            # Recheck after acquiring the lease in case another request just completed.
            cached = get_cached_transcript(video_id, preferred_language)
            if cached and cached.get("transcript_text"):
                return _cached_response(cached)
            logger.info("supadata_request video_id=%s mode=generate", video_id)
            result = fetch_supadata_transcript(video_url, mode="generate")
            cache_transcript(video_id, result["language"], result["text"], "ai_generated", required=True)
            logger.info("transcript_cache_saved video_id=%s source=ai_generated language=%s", video_id, result["language"])
            return {
                "text": result["text"],
                "language": result["language"],
                "source": "ai_generated",
                "cached": False,
                "available_languages": result["available_languages"],
            }
        finally:
            _release_generation_lock(video_id, owner)

    try:
        logger.info("supadata_request video_id=%s mode=native", video_id)
        result = fetch_supadata_transcript(video_url, mode="native")
        source = "native"
    except TranscriptUnavailable:
        token = _issue_consent_token(video_id)
        return {
            "status": "ai_consent_required",
            "message": "No existing captions were found. AI transcription may use additional Supadata credits. Do you want to continue?",
            "consent_token": token,
        }

    saved = cache_transcript(video_id, result["language"], result["text"], source)
    logger.info("transcript_cache_saved video_id=%s source=%s language=%s confirmed=%s", video_id, source, result["language"], saved)
    return {
        "text": result["text"],
        "language": result["language"],
        "source": source,
        "cached": False,
        "available_languages": result["available_languages"],
    }
