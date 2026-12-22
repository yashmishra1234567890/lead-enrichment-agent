import os
from dotenv import load_dotenv

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
FREE_TIER = os.getenv("FREE_TIER", "true").lower() == "true"

MAX_SUBPAGES = int(os.getenv("MAX_SUBPAGES", "5"))
MAX_CHARS_PER_DOMAIN = int(os.getenv("MAX_CHARS_PER_DOMAIN", "22000"))
PAGE_TIMEOUT_MS = int(os.getenv("PAGE_TIMEOUT_MS", "20000"))
DOMAIN_DELAY_SEC = float(os.getenv("DOMAIN_DELAY_SEC", "4.0"))

# Paid-tier USD pricing per 1M tokens (used to estimate production cost)
MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
    "gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50},
    "gemini-3.8-flash": {"input": 0.75, "output": 3.75},
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/134.0.0.0 Safari/537.36"
)


def estimate_cost_usd(
    model: str,
    prompt_tokens: int,
    output_tokens: int,
    thinking_tokens: int = 0,
) -> float:
    rates = MODEL_PRICING_PER_1M.get(model, MODEL_PRICING_PER_1M["gemini-3.5-flash-lite"])
    billable_out = output_tokens + thinking_tokens  # thinking bills at output rate
    return round(
        (prompt_tokens / 1_000_000) * rates["input"]
        + (billable_out / 1_000_000) * rates["output"],
        6,
    )