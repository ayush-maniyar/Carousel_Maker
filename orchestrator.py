import logging
import os
import time
import requests
from typing import List

from crewai import Agent, Task, Crew, Process, LLM
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()
logger = logging.getLogger(__name__)

PRIMARY_MODEL = "openrouter/free"
FALLBACK_MODEL = "prime-intellect/intellect-4:free"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MODEL_MAX_RETRIES = 3
_CONTEXT_WINDOW_CACHE: dict[str, int | None] = {}


class Slide(BaseModel):
    slide_number: int = Field(description="Sequential slide number")
    header: str = Field(description="Impactful section title, completely organic in length")
    bullet_points: List[str] = Field(description="Core insights, facts, or plot points without markdown symbols.")
    icon_type: str = Field(description="Visual theme keyword (e.g., 'history', 'tech', 'story', 'target')")
    layout_style: str = Field(description="Visual layout choice: 'editorial_flow', 'headline_focus', or 'deep_dive'")


class Carousel(BaseModel):
    title: str = Field(description="Viral headline for the carousel")
    slides: List[Slide] = Field(description="Structured carousel slides")


def _get_context_window_size(model_name: str) -> int | None:
    """Read the model's current context limit from OpenRouter instead of guessing."""
    if model_name in _CONTEXT_WINDOW_CACHE:
        return _CONTEXT_WINDOW_CACHE[model_name]

    if model_name == "openrouter/free":
        # The router can select any eligible free model; use a conservative limit.
        return 8192

    try:
        response = requests.get(
            f"{OPENROUTER_BASE_URL}/model/{model_name}",
            timeout=5,
        )
        response.raise_for_status()
        model_data = response.json().get("data", {})
        context_window = model_data.get("context_length")
        if isinstance(context_window, int) and context_window > 0:
            _CONTEXT_WINDOW_CACHE[model_name] = context_window
            logger.info(
                "Loaded context window for %s from OpenRouter metadata: %s tokens",
                model_name,
                context_window,
            )
            return context_window
    except (requests.RequestException, ValueError, TypeError) as error:
        logger.warning(
            "Could not load context metadata for %s from OpenRouter (%s). "
            "CrewAI will use its default context estimate.",
            model_name,
            type(error).__name__,
        )

    _CONTEXT_WINDOW_CACHE[model_name] = None
    return None


def _create_llm(model_name: str) -> LLM:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured.")

    llm_model = model_name if model_name.startswith("openrouter/") else f"openrouter/{model_name}"
    llm_options = {
        "model": llm_model,
        "api_key": api_key,
        "base_url": OPENROUTER_BASE_URL,
    }
    context_window = _get_context_window_size(model_name)
    if context_window is not None:
        llm_options["context_window_size"] = context_window

    return LLM(**llm_options)


def _run_carousel_crew(
    llm: LLM,
    transcript_text: str,
    persona: str,
    slide_count: int,
    vibe: str,
):
    researcher = Agent(
        role="Content Strategist & Analyst",
        goal=(
            "Analyze the provided transcript, determine the core intent of the video "
            "(e.g., narrative story, technical tutorial, opinion piece), and extract "
            "the most valuable beats accordingly."
        ),
        backstory=(
            "You are a master at understanding context. You know that a story needs "
            "its plot explained chronologically, while a tutorial needs its steps "
            "outlined. You autonomously adapt your extraction strategy to perfectly "
            "match the source material."
        ),
        verbose=True,
        llm=llm,
        max_tokens=4000,
    )

    copywriter = Agent(
        role="Carousel Content Architect",
        goal=(
            f"Convert the researcher's insights into structured, clean slide copy "
            f"for: {persona}. Vibe requested: {vibe}."
        ),
        backstory=(
            "You design professional carousels. "
            "CRITICAL RULES: "
            "1. ABSOLUTELY NO MARKDOWN: Do NOT use symbols like ** or __. "
            "2. DYNAMIC TEXT DENSITY: You must match your text length to the layout_style: "
            "   - 'headline_focus': 1-2 punchy bullets for quick impact. "
            "   - 'editorial_flow': 3 medium bullets telling a connected story. "
            "   - 'deep_dive': 4-5 detailed bullets explaining a complex mechanism. "
            "3. Adapt naturally. Do not leave 'deep_dive' slides empty, but do not clutter "
            "'headline_focus' slides."
        ),
        verbose=True,
        llm=llm,
        max_tokens=4000,
    )

    task1 = Task(
        description=(
            f"Analyze the following video transcript:\n\n{transcript_text}\n\n"
            "Identify if it is a story, tutorial, or essay, and extract the key "
            "chronological points or steps based on that classification."
        ),
        expected_output=(
            "Clear, perfectly adapted breakdown of the video's actual events, "
            "core points, or plot."
        ),
        agent=researcher,
    )

    task2 = Task(
        description=(
            f"Create exactly {slide_count} structured carousel slides. "
            f"The overall aesthetic vibe must be: '{vibe}'. "
            "CRITICAL: Each slide must contain an impactful header, clean bullet "
            "points (NO MARKDOWN), an icon_type keyword, and a layout_style. "
            "Return strictly as the Carousel schema."
        ),
        expected_output=(
            f"A valid Carousel object containing exactly {slide_count} slides "
            "with perfectly clean text."
        ),
        agent=copywriter,
        output_pydantic=Carousel,
    )

    crew = Crew(
        agents=[researcher, copywriter],
        tasks=[task1, task2],
        process=Process.sequential,
        verbose=True,
    )
    return crew.kickoff()


def _is_retryable_provider_error(error: Exception) -> bool:
    """Return True for transient provider errors that may clear after a short wait."""
    message = str(error).lower()
    status_code = getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    if status_code is None and response is not None:
        status_code = getattr(response, "status_code", None)

    return status_code in {429, 500, 502, 503, 504} or any(
        marker in message
        for marker in (
            "rate_limited",
            "rate limit",
            "temporarily unavailable",
            "provider is overloaded",
            "upstream_error",
        )
    )


def _run_with_provider_retries(
    model_name: str,
    transcript_text: str,
    persona: str,
    slide_count: int,
    vibe: str,
):
    """Retry transient provider failures before moving to the next model."""
    llm = _create_llm(model_name)
    for attempt in range(1, MODEL_MAX_RETRIES + 1):
        try:
            return _run_carousel_crew(
                llm, transcript_text, persona, slide_count, vibe
            )
        except Exception as error:
            if not _is_retryable_provider_error(error) or attempt == MODEL_MAX_RETRIES:
                raise

            delay = min(2 ** (attempt - 1), 4)
            logger.warning(
                "Transient provider error from %s (attempt %s/%s): %s. "
                "Retrying in %s seconds.",
                model_name,
                attempt,
                MODEL_MAX_RETRIES,
                type(error).__name__,
                delay,
            )
            time.sleep(delay)


def generate_carousel_content(
    transcript_text: str,
    persona: str,
    slide_count: int = 5,
    vibe: str = "modern",
) -> dict:
    """Generate carousel content with a primary model and a resilient fallback."""
    model_chain = (PRIMARY_MODEL, FALLBACK_MODEL)
    failures = []

    for model_name in model_chain:
        try:
            result = _run_with_provider_retries(
                model_name, transcript_text, persona, slide_count, vibe
            )
            logger.info("Carousel generation completed using model %s", model_name)
            break
        except Exception as error:
            failures.append(f"{model_name}: {type(error).__name__}: {error}")
            logger.exception("Model %s failed; moving to the next configured model.", model_name)
    else:
        raise RuntimeError(
            "Carousel generation failed with all configured models. "
            + " | ".join(failures)
        )

    if hasattr(result, "pydantic") and result.pydantic:
        return result.pydantic.model_dump()
    return result.raw
