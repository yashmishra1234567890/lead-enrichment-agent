import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from markdownify import markdownify as md

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
LINKEDIN_PERSON_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?")
LINKEDIN_COMPANY_RE = re.compile(
    r"https?://(?:www\.)?linkedin\.com/company/[A-Za-z0-9\-_%]+/?"
)

IGNORED_EMAIL_FRAGMENTS = (
    "example.com",
    "sentry.io",
    "wixpress.com",
    "domain.com",
    "yourdomain",
    "email.com",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".webp",
    ".gif",
)

SUBPAGE_WEIGHTS = {
    "/about": 10,
    "/company": 10,
    "/team": 10,
    "/leadership": 10,
    "/founders": 10,
    "/contact": 9,
    "/pricing": 7,
    "/customers": 5,
    "/careers": 4,
    "/security": 3,
}


@dataclass
class PageSignals:
    url: str
    markdown: str
    emails: set[str] = field(default_factory=set)
    linkedin_people: set[str] = field(default_factory=set)
    linkedin_companies: set[str] = field(default_factory=set)
    candidate_links: dict[str, int] = field(default_factory=dict)


def _normalize_domain(url_or_domain: str) -> str:
    host = urlparse(url_or_domain if "://" in url_or_domain else f"https://{url_or_domain}").netloc
    return host.lower().removeprefix("www.")


def _valid_email(email: str) -> bool:
    e = email.lower().strip(".")
    return len(e) <= 80 and not any(bad in e for bad in IGNORED_EMAIL_FRAGMENTS)


def extract_signals_and_clean(
    url: str, html: str, base_domain: str, max_page_chars: int = 5500
) -> PageSignals:
    soup = BeautifulSoup(html, "html.parser")
    target_root = _normalize_domain(base_domain)
    signals = PageSignals(url=url, markdown="")

    # 1) Save emails, LinkedIn links & candidate subpages BEFORE stripping nav/footer
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        lower = href.lower()

        if lower.startswith("mailto:"):
            addr = href[7:].split("?")[0].strip().lower()
            if _valid_email(addr):
                signals.emails.add(addr)
            continue

        if "linkedin.com/in/" in lower:
            clean_url = href.split("?")[0].rstrip("/")
            if LINKEDIN_PERSON_RE.match(clean_url):
                signals.linkedin_people.add(clean_url)
            continue

        if "linkedin.com/company/" in lower:
            clean_url = href.split("?")[0].rstrip("/")
            if LINKEDIN_COMPANY_RE.match(clean_url):
                signals.linkedin_companies.add(clean_url)
            continue

        full = urljoin(url, href).split("#")[0].split("?")[0]
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https"):
            continue
        if _normalize_domain(full) != target_root:
            continue
        if any(parsed.path.lower().endswith(ext) for ext in (".pdf", ".xml", ".png", ".jpg", ".zip")):
            continue

        path = parsed.path.lower().rstrip("/")
        for kw, score in SUBPAGE_WEIGHTS.items():
            if path == kw or path.startswith(f"{kw}/") or kw in path:
                # Prefer shallow URLs
                depth_penalty = max(0, path.count("/") - 1)
                final_score = score - depth_penalty
                if full.rstrip("/") != url.rstrip("/"):
                    signals.candidate_links[full] = max(
                        signals.candidate_links.get(full, 0), final_score
                    )

    # Also catch plain-text emails from full text before stripping footer
    raw_text = soup.get_text(" ", strip=True)
    for match in EMAIL_RE.findall(raw_text):
        if _valid_email(match):
            signals.emails.add(match.lower())

    # 2) Strip non-content boilerplate to cut token usage
    for tag in soup(["script", "style", "svg", "noscript", "iframe", "nav", "footer", "form"]):
        tag.decompose()

    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    body_html = str(soup.body or soup)
    cleaned_md = md(body_html, heading_style="ATX", strip=["img"])
    lines = [line.strip() for line in cleaned_md.splitlines() if line.strip()]
    compact = "\n".join(lines)
    compact = re.sub(r"\n{3,}", "\n\n", compact)

    if title:
        compact = f"# {title}\n\n{compact}"
    signals.markdown = compact[:max_page_chars]
    return signals