from src.models import Leader, LLMEnrichment


def _norm_url(url: str | None) -> str | None:
    if not url:
        return None
    return url.split("?")[0].rstrip("/").lower()


def verify_and_score(
    enrichment: LLMEnrichment | None,
    raw_emails: set[str],
    website_linkedin_people: set[str],
    search_linkedin_people: set[str],
    extra_search_leaders: list[Leader],
    pages_fetched: list[str],
    pages_failed: list[str],
) -> tuple[list[str], list[Leader], float, dict[str, float]]:
    # 1) Ground emails strictly against scraped signals (drop hallucinations)
    raw_email_lower = {e.lower() for e in raw_emails}
    verified_emails = sorted(
        {
            e.lower()
            for e in (enrichment.contact_emails if enrichment else [])
            if e.lower() in raw_email_lower
        }
        | raw_email_lower
    )

    # 2) Ground leadership LinkedIn URLs against actually discovered URLs
    allowed_site_li = {_norm_url(u): u for u in website_linkedin_people}
    allowed_search_li = {_norm_url(u): u for u in search_linkedin_people}

    leaders_by_key: dict[str, Leader] = {}
    if enrichment:
        for item in enrichment.leadership:
            key = item.name.strip().lower()
            li_norm = _norm_url(item.linkedin_url)
            li_verified = allowed_site_li.get(li_norm) or allowed_search_li.get(li_norm)
            source = "website" if (li_norm in allowed_site_li or not li_norm) else "web_search"
            leaders_by_key[key] = Leader(
                name=item.name.strip(),
                role=item.role.strip(),
                linkedin_url=li_verified,
                source=source,
                source_url=item.source_url,
            )

    # Merge verified web-search leaders
    for sl in extra_search_leaders:
        key = sl.name.strip().lower()
        li_norm = _norm_url(sl.linkedin_url)
        li_verified = allowed_search_li.get(li_norm)
        if not li_verified:
            continue
        if key in leaders_by_key:
            if not leaders_by_key[key].linkedin_url:
                leaders_by_key[key].linkedin_url = li_verified
                leaders_by_key[key].source = "web_search"
                leaders_by_key[key].source_url = sl.source_url
        else:
            leaders_by_key[key] = Leader(
                name=sl.name.strip(),
                role=sl.role.strip(),
                linkedin_url=li_verified,
                source="web_search",
                source_url=sl.source_url,
            )

    verified_leaders = list(leaders_by_key.values())

    # 3) Deterministic confidence breakdown (0.0 - 1.0)
    overview_ok = bool(enrichment and enrichment.company_overview.strip())
    icp_ok = bool(enrichment and enrichment.target_audience_icp.strip())
    has_li = any(l.linkedin_url for l in verified_leaders)

    breakdown = {
        "overview_and_icp": round((0.15 if overview_ok else 0.0) + (0.10 if icp_ok else 0.0), 2),
        "contact_emails": 0.20 if verified_emails else 0.0,
        "leadership_found": 0.25 if len(verified_leaders) >= 2 else (0.15 if verified_leaders else 0.0),
        "linkedin_verified": 0.15 if has_li else 0.0,
        "crawl_coverage": 0.15 if len(pages_fetched) >= 2 else (0.08 if pages_fetched else 0.0),
        "failure_penalty": -min(0.15, round(0.03 * len(pages_failed), 2)),
    }
    score = round(max(0.0, min(1.0, sum(breakdown.values()))), 2)
    return verified_emails, verified_leaders, score, breakdown