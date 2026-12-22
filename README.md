# Autonomous Lead Enrichment Agent

A Python-based multi-step agent pipeline that accepts target company domains, crawls public JS-rendered pages with Playwright (falling back to `httpx`), strips boilerplate into token-efficient Markdown, extracts strict Pydantic v2 structured intelligence via Gemini, optionally enriches missing founder LinkedIn profiles via DuckDuckGo search, verifies outputs deterministically, and logs per-domain token/cost traces.

## Architecture

```mermaid
flowchart LR
    A["Input Domains CLI"] --> B["crawl_node<br/>Playwright + httpx fallback"]
    B --> C["Signal Extraction & Cleaning<br/>Save emails/LinkedIn before stripping nav/footer"]
    C --> D["extract_node<br/>Gemini Structured Output - Pydantic v2"]
    D --> E{"Missing leadership<br/>or LinkedIn URLs?"}
    E -->|Yes| F["search_node<br/>DuckDuckGo site:[linkedin.com/in](https://linkedin.com/in)"]
    E -->|No| G["verify_node<br/>Grounding check + confidence score"]
    F --> G
    G --> H["output.json + runs.jsonl"]
```

## Key Features

- **Resilient Crawling:** Async Playwright Chromium fetcher (`domcontentloaded` + JS settle, heavy media/fonts aborted) with retry backoff, bot-challenge detection, and lightweight `httpx` fallback. An isolated failure on one domain records its error without halting the batch.
- **Signal-Preserving Token Optimization:** Extracts `mailto:` links, regex email hits, `linkedin.com/in/` and `linkedin.com/company/` URLs *before* decomposing `<script>`, `<style>`, `<svg>`, `<nav>`, `<footer>`, and `<form>`, then converts remaining body content to compact Markdown capped at `MAX_CHARS_PER_DOMAIN`.
- **Smart Subpage Discovery:** Ranks same-domain links across `/about`, `/company`, `/team`, `/leadership`, `/founders`, `/contact`, `/pricing`, `/customers`, `/careers`, `/security`, `/privacy`, `/terms`, and `/legal`, fetching up to `MAX_SUBPAGES` shallow pages.
- **Strict Grounded Structured Outputs:** Uses `google-genai` (`gemini-3.5-flash-lite` with `ThinkingLevel.MINIMAL`) and Pydantic v2 JSON schemas. Prompts explicitly exclude customer testimonials and case-study speakers from leadership.
- **Conditional Web Search Enrichment (Bonus):** LangGraph routes to `search_linkedin` (`ddgs`) only when website pages lack leadership or verified LinkedIn profile URLs. External hits are tagged with `"source": "web_search"`.
- **Deterministic Verification & Confidence Scoring:** Drops any email or LinkedIn URL not grounded in actual crawled HTML signals or search results. Computes a transparent `0.0–1.0` `confidence_score` with a per-signal `confidence_breakdown` instead of relying purely on LLM self-confidence.
- **Token & Cost Tracking (Bonus):** Tracks prompt, output, thinking, and total tokens per domain in both `output.json` and append-only `runs.jsonl`. Logs both `actual_cost_usd` (`0.0` on free tier) and `estimated_paid_tier_cost_usd` (at `$0.30/1M` input, `$2.50/1M` output + thinking).

## Project Structure

```text
lead-enrichment-agent/
├── src/
│   ├── config.py            # Env config, crawl limits, pricing map
│   ├── models.py            # Pydantic v2 schemas (LLMEnrichment, Leader, DomainResult)
│   ├── browser.py           # Async Playwright + bot-check + httpx fallback
│   ├── cleaner.py           # Signal extraction, subpage scoring, HTML -> Markdown
│   ├── search.py            # DuckDuckGo founder LinkedIn lookup (ddgs)
│   ├── extractor.py         # Gemini structured output wrapper with retries
│   ├── verifier.py          # Grounding filter + deterministic confidence scoring
│   └── graph.py             # LangGraph StateGraph & conditional routing
├── main.py                  # CLI entrypoint
├── output.json              # Sample output for postman.com, supabase.com, vapi.ai
├── test_resilience.json     # Mixed valid + invalid domain resilience run
├── runs.jsonl               # Append-only execution & cost trace
├── requirements.txt
└── .env.example
```

## Setup & Usage

1. **Create and activate a virtual environment**

   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\activate
   # Linux / macOS
   source .venv/bin/activate
   ```

2. **Install dependencies and Playwright browser**

   ```bash
   pip install -r requirements.txt
   playwright install chromium
   ```

3. **Configure environment variables**

   ```bash
   cp .env.example .env
   ```

   Set `GEMINI_API_KEY` in `.env` (from Google AI Studio). Key optional settings:
   - `GEMINI_MODEL` (default: `gemini-3.5-flash-lite`)
   - `FREE_TIER` (`true` sets `actual_cost_usd` to `0.0` while still computing paid-tier equivalent cost)
   - `MAX_SUBPAGES` (default: `5`)
   - `MAX_CHARS_PER_DOMAIN` (default: `22000`)
   - `PAGE_TIMEOUT_MS` (default: `20000`)
   - `DOMAIN_DELAY_SEC` (default: `4.0`)

4. **Run the pipeline**

   ```bash
   # Target 3 domains
   python main.py --domains postman.com supabase.com vapi.ai --out output.json

   # Resilience check (invalid domain does not crash the batch)
   python main.py --domains postman.com nonexistent-domain-404.invalid --out test_resilience.json
   ```

## Sample Run Results

### Target Domains (`output.json`)

| Domain | Status | Pages | Emails | Leaders | Confidence | Total Tokens | Est. Paid Cost (USD) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `postman.com` | `success` | 6 | 4 | 3 | 1.0 | 6,690 | `$0.002843` |
| `supabase.com` | `success` | 6 | 5 | 4 | 1.0 | 8,301 | `$0.003586` |
| `vapi.ai` | `success` | 4 | 0 | 2 | 0.8 | 6,950 | `$0.002703` |
| **Total** | **3/3** | **16** | **9** | **9** | **0.93 avg** | **21,941** | **`$0.009132`** |

*Actual API spend on Gemini free tier: `$0.00`. Estimated production cost is calculated using paid-tier rates (`$0.30 / 1M` input tokens, `$2.50 / 1M` output/thinking tokens).*

### Resilience Check (`test_resilience.json`)

- `postman.com`: `success` (`6` pages, `4` emails, `3` leaders, `confidence_score: 1.0`, `6,703` tokens, `$0.002875` est.)
- `nonexistent-domain-404.invalid`: `failed` (`0` pages, `0` tokens, `failure_penalty: -0.03`), capturing both Playwright `net::ERR_NAME_NOT_RESOLVED` and `httpx` `getaddrinfo failed` cleanly without aborting the run.

## Known Limitations & Trade-offs

- **No-email domains:** Sites like `vapi.ai` may omit public plaintext emails from crawled pages (e.g., relying on contact forms or JS-obfuscated widgets); the scorer reflects this honestly (`0.8` instead of `1.0`).
- **DuckDuckGo rate limits:** `ddgs` requires no API key, making setup easy, though repeated runs can occasionally face throttling or yield slightly varying snippets. Swapping in Tavily/SerpAPI in `src/search.py` is straightforward for high-volume production.
- **Headless anti-bot walls:** Basic bot signatures trigger the `httpx` fallback, though strict WAFs/CAPTCHAs on some domains may still require residential proxies or authenticated browser sessions.
- **Slight run-to-run variance:** Live website content and LLM phrasing can shift token counts slightly across runs (e.g., `postman.com` used `6,690` vs `6,703` tokens across two runs).