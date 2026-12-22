import time
from typing import Type, TypeVar
from google import genai
from google.genai import types
from pydantic import BaseModel
from src.config import GEMINI_API_KEY, GEMINI_MODEL

T = TypeVar("T", bound=BaseModel)


def call_gemini_structured(
    prompt: str,
    system_instruction: str,
    schema: Type[T],
    retries: int = 3,
) -> tuple[T, dict[str, int]]:
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is missing. Copy .env.example to .env and add your key.")

    last_exc = None
    with genai.Client(api_key=GEMINI_API_KEY) as client:
        for attempt in range(retries):
            try:
                # Note: do NOT pass temperature/top_p/top_k on gemini-3.5-flash-lite
                response = client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=schema,
                        thinking_config=types.ThinkingConfig(
                            thinking_level=types.ThinkingLevel.MINIMAL
                        ),
                    ),
                )
                parsed = schema.model_validate_json(response.text)
                meta = response.usage_metadata
                usage = {
                    "prompt_tokens": (meta.prompt_token_count or 0) if meta else 0,
                    "output_tokens": (meta.candidates_token_count or 0) if meta else 0,
                    "thinking_tokens": (meta.thoughts_token_count or 0) if meta else 0,
                    "total_tokens": (meta.total_token_count or 0) if meta else 0,
                }
                return parsed, usage
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                is_transient = any(
                    tok in msg for tok in ("429", "resource_exhausted", "503", "timeout", "rate")
                )
                if attempt < retries - 1 and is_transient:
                    time.sleep(3.0 * (2 ** attempt))
                    continue
                if attempt < retries - 1:
                    time.sleep(1.5)
                    continue
                raise last_exc
    raise RuntimeError(f"Gemini call failed: {last_exc}")