import asyncio
from dataclasses import dataclass
from typing import Optional
import httpx
from playwright.async_api import BrowserContext, TimeoutError as PWTimeoutError
from src.config import PAGE_TIMEOUT_MS, USER_AGENT

BOT_SIGNATURES = (
    "cf-browser-verification",
    "attention required! | cloudflare",
    "just a moment...",
    "access denied",
    "verify you are human",
)


@dataclass
class FetchOutcome:
    url: str
    html: str = ""
    status_code: Optional[int] = None
    method: str = "playwright"
    error: Optional[str] = None


def _looks_blocked(html: str) -> bool:
    sample = html[:4000].lower()
    return any(sig in sample for sig in BOT_SIGNATURES)


async def fetch_with_httpx(url: str) -> FetchOutcome:
    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
            follow_redirects=True,
            timeout=PAGE_TIMEOUT_MS / 1000,
        ) as client:
            resp = await client.get(url)
            if resp.status_code >= 400:
                return FetchOutcome(
                    url=str(resp.url),
                    status_code=resp.status_code,
                    method="httpx",
                    error=f"HTTP {resp.status_code}",
                )
            if _looks_blocked(resp.text):
                return FetchOutcome(
                    url=str(resp.url),
                    status_code=resp.status_code,
                    method="httpx",
                    error="Bot challenge detected",
                )
            return FetchOutcome(
                url=str(resp.url),
                html=resp.text,
                status_code=resp.status_code,
                method="httpx",
            )
    except Exception as exc:
        return FetchOutcome(url=url, method="httpx", error=f"httpx error: {exc}")


async def fetch_page(context: BrowserContext, url: str, retries: int = 1) -> FetchOutcome:
    last_error = None
    for attempt in range(retries + 1):
        page = await context.new_page()
        try:
            # Skip heavy assets to speed up crawling
            await page.route(
                "**/*.{png,jpg,jpeg,gif,webp,svg,woff,woff2,ttf,mp4,webm}",
                lambda route: route.abort(),
            )
            resp = await page.goto(
                url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS
            )
            await page.wait_for_timeout(1200)  # allow JS hydration
            status = resp.status if resp else None
            html = await page.content()

            if status is not None and status >= 400:
                last_error = f"HTTP {status}"
                break
            if _looks_blocked(html):
                last_error = "Bot challenge detected"
                break
            return FetchOutcome(
                url=page.url, html=html, status_code=status, method="playwright"
            )
        except PWTimeoutError:
            last_error = f"Playwright timeout ({PAGE_TIMEOUT_MS}ms)"
        except Exception as exc:
            last_error = f"Playwright error: {exc}"
        finally:
            await page.close()

        if attempt < retries:
            await asyncio.sleep(1.5 * (attempt + 1))

    # Fallback to lightweight httpx fetch
    fallback = await fetch_with_httpx(url)
    if fallback.html:
        return fallback
    return FetchOutcome(
        url=url,
        status_code=fallback.status_code,
        method="playwright+httpx",
        error=f"{last_error} | fallback: {fallback.error}",
    )