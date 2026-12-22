from typing import Any, Literal, TypedDict
from langgraph.graph import END, START, StateGraph
from playwright.async_api import async_playwright

from src.browser import fetch_page
from src.cleaner import extract_signals_and_clean
from src.config import (
    FREE_TIER,
    GEMINI_MODEL,
    MAX_CHARS_PER_DOMAIN,
    MAX_SUBPAGES,
    USER_AGENT,
    estimate_cost_usd,
)
from src.extractor import call_gemini_structured
from src.models import (
    DomainResult,
    Leader,
    LLMEnrichment,
    SearchLeadersOutput,
    TokenUsage,
)
from src.search import search_founder_linkedin
from src.verifier import verify_and_score


class LeadState(TypedDict, total=False):
    domain: str
    pages_fetched: list[str]
    pages_failed: list[str]
    errors: list[str]
    markdown_corpus: str
    raw_emails: list[str]
    linkedin_people: list[str]
    linkedin_companies: list[str]
    enrichment: LLMEnrichment | None
    search_results: list[dict[str, str]]
    search_leaders: list[Leader]
    prompt_tokens: int
    output_tokens: int
    thinking_tokens: int
    total_tokens: int
    result: DomainResult


def _add_usage(state: LeadState, usage: dict[str, int]) -> dict[str, int]:
    return {
        "prompt_tokens": state.get("prompt_tokens", 0) + usage["prompt_tokens"],
        "output_tokens": state.get("output_tokens", 0) + usage["output_tokens"],
        "thinking_tokens": state.get("thinking_tokens", 0) + usage["thinking_tokens"],
        "total_tokens": state.get("total_tokens", 0) + usage["total_tokens"],
    }


async def crawl_node(state: LeadState) -> dict[str, Any]:
    domain = state["domain"].strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    homepage_url = f"https://{domain}"
    pages_fetched: list[str] = []
    pages_failed: list[str] = []
    errors: list[str] = []
    emails: set[str] = set()
    li_people: set[str] = set()
    li_companies: set[str] = set()
    chunks: list[str] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=USER_AGENT)
        try:
            home = await fetch_page(context, homepage_url)
            if not home.html:
                pages_failed.append(f"{homepage_url} ({home.error})")
                errors.append(f"Homepage failed: {home.error}")
                return {
                    "pages_fetched": pages_fetched,
                    "pages_failed": pages_failed,
                    "errors": errors,
                    "markdown_corpus": "",
                    "raw_emails": [],
                    "linkedin_people": [],
                    "linkedin_companies": [],
                }

            pages_fetched.append(home.url)
            home_sig = extract_signals_and_clean(home.url, home.html, domain)
            emails |= home_sig.emails
            li_people |= home_sig.linkedin_people
            li_companies |= home_sig.linkedin_companies
            chunks.append(f"=== SOURCE: {home.url} ===\n{home_sig.markdown}")

            # Rank and fetch top relevant subpages
            ranked = sorted(
                home_sig.candidate_links.items(), key=lambda kv: kv[1], reverse=True
            )
            seen = {home.url.rstrip("/")}
            targets = []
            for url, _ in ranked:
                norm = url.rstrip("/")
                if norm not in seen:
                    seen.add(norm)
                    targets.append(url)
                if len(targets) >= MAX_SUBPAGES:
                    break

            for sub_url in targets:
                outcome = await fetch_page(context, sub_url)
                if not outcome.html:
                    pages_failed.append(f"{sub_url} ({outcome.error})")
                    continue
                pages_fetched.append(outcome.url)
                sig = extract_signals_and_clean(outcome.url, outcome.html, domain)
                emails |= sig.emails
                li_people |= sig.linkedin_people
                li_companies |= sig.linkedin_companies
                chunks.append(f"=== SOURCE: {outcome.url} ===\n{sig.markdown}")
        finally:
            await context.close()
            await browser.close()

    corpus = "\n\n".join(chunks)[:MAX_CHARS_PER_DOMAIN]
    return {
        "pages_fetched": pages_fetched,
        "pages_failed": pages_failed,
        "errors": errors,
        "markdown_corpus": corpus,
        "raw_emails": sorted(emails),
        "linkedin_people": sorted(li_people),
        "linkedin_companies": sorted(li_companies),
    }


def extract_node(state: LeadState) -> dict[str, Any]:
    corpus = state.get("markdown_corpus", "")
    if not corpus:
        return {"enrichment": None}

    system_instruction = (
        "You are a precise B2B company intelligence extractor. "
        "Extract ONLY facts directly supported by the provided website markdown and signals. "
        "Never invent emails, names, titles, or LinkedIn URLs. "
        "For leadership, include ONLY people explicitly employed by or founders/executives of the target company itself. "
        "STRICTLY EXCLUDE customer testimonial authors, quoted clients, case-study speakers, and investors."
    )
    prompt = (
        f"Target domain: {state['domain']}\n"
        f"Discovered emails from HTML/mailto: {state.get('raw_emails', [])}\n"
        f"Discovered LinkedIn profile URLs: {state.get('linkedin_people', [])}\n\n"
        f"Cleaned Website Content:\n{corpus}"
    )
    try:
        parsed, usage = call_gemini_structured(prompt, system_instruction, LLMEnrichment)
        return {"enrichment": parsed, **_add_usage(state, usage)}
    except Exception as exc:
        errs = list(state.get("errors", []))
        errs.append(f"LLM extraction error: {exc}")
        return {"enrichment": None, "errors": errs}


def should_run_search(state: LeadState) -> Literal["search_linkedin", "verify"]:
    enrichment = state.get("enrichment")
    if not enrichment:
        return "verify"
    has_li = any(l.linkedin_url for l in enrichment.leadership)
    if not enrichment.leadership or not has_li:
        return "search_linkedin"
    return "verify"


def search_node(state: LeadState) -> dict[str, Any]:
    enrichment = state.get("enrichment")
    company_name = enrichment.company_name if enrichment else state["domain"]
    hits = search_founder_linkedin(company_name, state["domain"])
    if not hits:
        return {"search_results": [], "search_leaders": []}

    system_instruction = (
        "Extract ONLY founders, co-founders, CEOs, CTOs, COOs, or C-level executives who currently lead the target company, "
        "strictly from the provided search snippets. "
        "Use their most specific title shown in the snippet (avoid vague labels like 'Executive'). "
        "Copy linkedin_url verbatim from the snippet href. Do not fabricate anything."
    )
    formatted = "\n".join(
        f"- Title: {h['title']}\n  URL: {h['href']}\n  Snippet: {h['body']}" for h in hits
    )
    prompt = f"Company: {company_name} ({state['domain']})\n\nSearch Results:\n{formatted}"

    try:
        parsed, usage = call_gemini_structured(prompt, system_instruction, SearchLeadersOutput)
        leaders = [
            Leader(
                name=l.name,
                role=l.role,
                linkedin_url=l.linkedin_url,
                source="web_search",
                source_url=l.linkedin_url,
            )
            for l in parsed.leadership
        ]
        return {"search_results": hits, "search_leaders": leaders, **_add_usage(state, usage)}
    except Exception as exc:
        errs = list(state.get("errors", []))
        errs.append(f"Search enrichment error: {exc}")
        return {"search_results": hits, "search_leaders": [], "errors": errs}


def verify_node(state: LeadState) -> dict[str, Any]:
    enrichment = state.get("enrichment")
    pages_fetched = state.get("pages_fetched", [])
    pages_failed = state.get("pages_failed", [])
    errors = state.get("errors", [])
    search_urls = {h["href"] for h in state.get("search_results", [])}

    verified_emails, verified_leaders, score, breakdown = verify_and_score(
        enrichment=enrichment,
        raw_emails=set(state.get("raw_emails", [])),
        website_linkedin_people=set(state.get("linkedin_people", [])),
        search_linkedin_people=search_urls,
        extra_search_leaders=state.get("search_leaders", []),
        pages_fetched=pages_fetched,
        pages_failed=pages_failed,
    )

    p_tok = state.get("prompt_tokens", 0)
    o_tok = state.get("output_tokens", 0)
    t_tok = state.get("thinking_tokens", 0)
    tot_tok = state.get("total_tokens", p_tok + o_tok + t_tok)
    est_cost = estimate_cost_usd(GEMINI_MODEL, p_tok, o_tok, t_tok)

    if not pages_fetched:
        status: Literal["success", "partial", "failed"] = "failed"
    elif enrichment is None or errors:
        status = "partial"
    else:
        status = "success"

    li_companies = state.get("linkedin_companies", [])
    result = DomainResult(
        domain=state["domain"],
        company_name=enrichment.company_name if enrichment else None,
        status=status,
        company_overview=enrichment.company_overview if enrichment else None,
        target_audience_icp=enrichment.target_audience_icp if enrichment else None,
        contact_emails=verified_emails,
        linkedin_company_url=li_companies[0] if li_companies else None,
        leadership=verified_leaders,
        confidence_score=score,
        confidence_breakdown=breakdown,
        pages_fetched=pages_fetched,
        pages_failed=pages_failed,
        errors=errors,
        usage=TokenUsage(
            prompt_tokens=p_tok,
            output_tokens=o_tok,
            thinking_tokens=t_tok,
            total_tokens=tot_tok,
            estimated_paid_tier_cost_usd=est_cost,
            actual_cost_usd=0.0 if FREE_TIER else est_cost,
        ),
    )
    return {"result": result}


def build_graph():
    workflow = StateGraph(LeadState)
    workflow.add_node("crawl", crawl_node)
    workflow.add_node("extract", extract_node)
    workflow.add_node("search_linkedin", search_node)
    workflow.add_node("verify", verify_node)

    workflow.add_edge(START, "crawl")
    workflow.add_edge("crawl", "extract")
    workflow.add_conditional_edges(
        "extract",
        should_run_search,
        {"search_linkedin": "search_linkedin", "verify": "verify"},
    )
    workflow.add_edge("search_linkedin", "verify")
    workflow.add_edge("verify", END)
    return workflow.compile()