from ddgs import DDGS


def search_founder_linkedin(
    company_name: str, domain: str, max_results: int = 6
) -> list[dict[str, str]]:
    brand = (company_name or domain.split(".")[0]).strip()
    query = f'site:linkedin.com/in "{brand}" (founder OR "co-founder" OR CEO OR CTO)'
    try:
        with DDGS() as ddgs:
            results = ddgs.text(query, region="us-en", safesearch="moderate", max_results=max_results)
        return [
            {
                "title": r.get("title", ""),
                "href": r.get("href", "").split("?")[0].rstrip("/"),
                "body": r.get("body", ""),
            }
            for r in (results or [])
            if "linkedin.com/in/" in r.get("href", "").lower()
        ]
    except Exception:
        return []