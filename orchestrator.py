import logging
import os
from typing import List

from crewai import Agent, Task, Crew, Process, LLM
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()
logger = logging.getLogger(__name__)

PRIMARY_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"
FALLBACK_MODEL = "prime-intellect/intellect-4:free"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Verified from the OpenRouter model pages. CrewAI uses 85% of this value
# for its internal context-management threshold.
MODEL_CONTEXT_WINDOWS = {
    "nvidia/nemotron-3-ultra-550b-a55b:free": 1_000_000,
    "prime-intellect/intellect-4:free": 1_048_576,
}


class Slide(BaseModel):
    slide_number: int = Field(description="Sequential slide number")
    header: str = Field(description="Impactful section title, completely organic in length")
    bullet_points: List[str] = Field(description="Core insights, facts, or plot points without markdown symbols.")
    icon_type: str = Field(description="Visual theme keyword (e.g., 'history', 'tech', 'story', 'target')")
    layout_style: str = Field(description="Visual layout choice: 'editorial_flow', 'headline_focus', or 'deep_dive'")


class Carousel(BaseModel):
    title: str = Field(description="Viral headline for the carousel")
    slides: List[Slide] = Field(description="Structured carousel slides")


def _create_llm(model_name: str) -> LLM:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured.")

    return LLM(
        model=f"openrouter/{model_name}",
        api_key=api_key,
        base_url=OPENROUTER_BASE_URL,
        context_window_size=MODEL_CONTEXT_WINDOWS[model_name],
    )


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


def generate_carousel_content(
    transcript_text: str,
    persona: str,
    slide_count: int = 5,
    vibe: str = "modern",
) -> dict:
    """Generate carousel content with Nemotron as primary and Intellect-4 as fallback."""
    try:
        primary_llm = _create_llm(PRIMARY_MODEL)
        result = _run_carousel_crew(
            primary_llm, transcript_text, persona, slide_count, vibe
        )
        logger.info("Carousel generation completed using primary model %s", PRIMARY_MODEL)
    except Exception as primary_error:
        logger.warning(
            "Primary model %s failed (%s). Retrying with fallback model %s.",
            PRIMARY_MODEL,
            type(primary_error).__name__,
            FALLBACK_MODEL,
        )
        try:
            fallback_llm = _create_llm(FALLBACK_MODEL)
            result = _run_carousel_crew(
                fallback_llm, transcript_text, persona, slide_count, vibe
            )
            logger.info("Carousel generation completed using fallback model %s", FALLBACK_MODEL)
        except Exception as fallback_error:
            raise RuntimeError(
                f"Carousel generation failed with both primary model "
                f"'{PRIMARY_MODEL}' and fallback model '{FALLBACK_MODEL}'."
            ) from fallback_error

    if hasattr(result, "pydantic") and result.pydantic:
        return result.pydantic.model_dump()
    return result.raw
