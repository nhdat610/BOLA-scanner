"""Browser-based in-scope crawling and HTTP traffic collection."""

import asyncio
import logging
import re
from collections import deque
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from core.config import section

logger = logging.getLogger(__name__)


def normalize_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def _is_excluded(url, patterns):
    path = urlsplit(url).path.lower()
    return any(re.search(pattern, path, re.IGNORECASE) for pattern in patterns)


async def extract_navigation_urls(page, current_url, scope, exclude_patterns):
    urls = set()
    try:
        links = await page.locator('a[href], [role="link"][href]').evaluate_all(
            "elements => elements.map(element => element.getAttribute('href')).filter(Boolean)"
        )
    except PlaywrightError as error:
        logger.warning("Could not extract navigation links: %s", error)
        return urls
    for link in links:
        candidate = normalize_url(urljoin(current_url, link))
        if scope.allows(candidate) and not _is_excluded(candidate, exclude_patterns):
            urls.add(candidate)
    return urls


async def _wait_for_page(page, timeout_ms):
    for state in ("domcontentloaded", "networkidle"):
        try:
            await page.wait_for_load_state(state, timeout=timeout_ms)
        except PlaywrightError:
            logger.debug("Page did not reach %s before timeout", state)


async def automatic_crawl(page, collector, scope, start_url, crawl_config):
    """Breadth-first crawl of in-scope links within the configured page and depth limits."""
    max_pages, max_depth = crawl_config["max_pages"], crawl_config["max_depth"]
    exclusions = crawl_config["exclude_patterns"]
    queue, queued, visited = deque(), set(), set()
    for candidate in (scope.target_url, start_url):
        candidate = normalize_url(candidate)
        if (
            scope.allows(candidate)
            and not _is_excluded(candidate, exclusions)
            and candidate not in queued
        ):
            queue.append((candidate, 0))
            queued.add(candidate)
    while queue and len(visited) < max_pages:
        current_url, depth = queue.popleft()
        if current_url in visited:
            continue
        visited.add(current_url)
        try:
            response = await page.goto(
                current_url, wait_until="domcontentloaded", timeout=crawl_config["timeout_ms"]
            )
            await _wait_for_page(page, crawl_config["network_wait_timeout_ms"])
            await collector.settle()
            final_url = normalize_url(page.url)
            if not scope.allows(final_url):
                logger.warning("Navigation redirected outside configured scope")
                continue
            logger.info(
                "Crawled [%d/%d] depth=%d status=%s %s",
                len(visited),
                max_pages,
                depth,
                response.status if response else None,
                final_url,
            )
            if depth >= max_depth:
                continue
            for found in await extract_navigation_urls(page, final_url, scope, exclusions):
                if found not in queued and found not in visited:
                    queue.append((found, depth + 1))
                    queued.add(found)
        except PlaywrightError as error:
            logger.warning("Navigation failed for %s: %s", current_url, error)
    await collector.settle()
    return sorted(visited)


async def crawl(config, scope, collector):
    """Let the tester log in manually, then crawl in scope and return (pages, session)."""
    scope.validate_target()
    crawl_config = section(config, "crawl")
    account = (config.get("auth") or {}).get("active_account", "anonymous")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=crawl_config["headless"])
        context = await browser.new_context()
        try:
            page = await context.new_page()
            collector.attach(page)
            await page.goto(
                scope.target_url, wait_until="domcontentloaded", timeout=crawl_config["timeout_ms"]
            )
            await _wait_for_page(page, crawl_config["network_wait_timeout_ms"])
            await asyncio.to_thread(
                input, f"Log in as '{account}' in the browser, then press Enter to start crawling: "
            )
            pages = await automatic_crawl(page, collector, scope, page.url, crawl_config)
            session = {
                "cookies": await context.cookies(),
                "captured_headers": {"authorization_by_host": collector.authorization_by_host},
            }
            return pages, session
        finally:
            await context.close()
            await browser.close()
