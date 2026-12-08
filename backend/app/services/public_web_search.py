import asyncio
from dataclasses import dataclass
from functools import lru_cache
from html import unescape
import re
from textwrap import shorten
from time import monotonic

import httpx

from app.core.config import get_settings


WIKIPEDIA_SEARCH_URL = "https://en.wikipedia.org/w/rest.php/v1/search/page"
STACK_SEARCH_URL = "https://api.stackexchange.com/2.3/search/excerpts"
BRAVE_CONTEXT_URL = "https://api.search.brave.com/res/v1/llm/context"
TOPIC_CHARACTERS = re.compile(r"[A-Za-z0-9.#+' -]{2,96}")
PRIVATE_QUERY_MARKERS = re.compile(
    r"(?:\bwww\b|\.(?:com|org|io)\b|\b(?!asp\.net\b)[a-z0-9-]+\.net\b|\d{5,})", re.IGNORECASE,
)
HTML_TAG = re.compile(r"<[^>]*>")


@dataclass(frozen=True)
class WebReference:
    title: str
    url: str
    excerpt: str


def public_search_topic(value: str, interview_context: str) -> str | None:
    """Accept a short topic and reject obvious contact details and candidate names."""
    if not TOPIC_CHARACTERS.fullmatch(value) or PRIVATE_QUERY_MARKERS.search(value):
        return None
    topic = " ".join(value.split())
    if len(topic) < 2 or len(topic.split()) > 9 or not any(character.isalpha() for character in topic):
        return None
    # This is the first line of the context built by the interview API.
    name_line = interview_context.partition("\n")[0]
    if name_line.startswith("Candidate name: "):
        name_parts = set(re.findall(r"[a-z]{2,}", name_line.removeprefix("Candidate name: ").casefold()))
        if name_parts.intersection(re.findall(r"[a-z]{2,}", topic.casefold())):
            return None
    return topic


def clean_result(value: object, width: int) -> str:
    if not isinstance(value, str):
        return ""
    return shorten(unescape(HTML_TAG.sub("", value)), width=width, placeholder="…")


def result_rows(value: object) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


class PublicWebSearch:
    def __init__(self, brave_key: str = "", *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._brave_key = brave_key
        self._transport = transport
        self._cache: dict[str, tuple[float, tuple[WebReference, ...]]] = {}
        self._stack_retry_after = 0.0

    async def search_public_web(self, topic: str) -> tuple[WebReference, ...]:
        """Search reference sites for a public topic and return compact excerpts."""
        topic = public_search_topic(topic, "")
        if topic is None:
            return ()
        key = topic.casefold()
        cached = self._cache.get(key)
        if cached and cached[0] > monotonic():
            return cached[1]

        async with httpx.AsyncClient(
            timeout=3.0, transport=self._transport,
            headers={"Accept": "application/json", "User-Agent": "InterviewPrep/1.0 (public interview-topic research)"},
        ) as client:
            searches = [self._wikipedia(client, topic), self._stack_overflow(client, topic)]
            if self._brave_key:
                searches.insert(0, self._brave(client, topic))
            groups = await asyncio.gather(*searches)
        unique = {}
        for group in groups:
            for result in group:
                unique.setdefault(result.url, result)
        references = tuple(unique.values())[:3]
        self._cache.pop(key, None)
        if len(self._cache) >= 128:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (monotonic() + 600, references)
        return references

    async def _get(self, client: httpx.AsyncClient, url: str, **kwargs) -> dict:
        try:
            async with asyncio.timeout(4):
                response = await client.get(url, **kwargs)
                response.raise_for_status()
                payload = response.json()
        except (TimeoutError, httpx.HTTPError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    async def _wikipedia(self, client: httpx.AsyncClient, topic: str) -> list[WebReference]:
        payload = await self._get(client, WIKIPEDIA_SEARCH_URL, params={"q": topic, "limit": 2})
        results = []
        for page in result_rows(payload.get("pages")):
            page_id = page.get("id")
            title = clean_result(page.get("title"), 160)
            excerpt = clean_result(page.get("excerpt") or page.get("description"), 420)
            if isinstance(page_id, int) and title and excerpt:
                results.append(WebReference(title, f"https://en.wikipedia.org/?curid={page_id}", excerpt))
        return results

    async def _stack_overflow(self, client: httpx.AsyncClient, topic: str) -> list[WebReference]:
        if monotonic() < self._stack_retry_after:
            return []
        payload = await self._get(client, STACK_SEARCH_URL, params={
            "q": topic, "site": "stackoverflow", "pagesize": 3, "sort": "relevance", "answers": 1,
        })
        wait = payload.get("backoff")
        if isinstance(wait, int) and wait > 0:
            self._stack_retry_after = monotonic() + wait
        results = []
        for item in result_rows(payload.get("items")):
            post_id = item.get("answer_id") or item.get("question_id")
            title = clean_result(item.get("title"), 160)
            excerpt = clean_result(item.get("excerpt"), 420)
            if isinstance(post_id, int) and title and excerpt:
                path = "a" if item.get("answer_id") else "q"
                results.append(WebReference(title, f"https://stackoverflow.com/{path}/{post_id}", excerpt))
        return results

    async def _brave(self, client: httpx.AsyncClient, topic: str) -> list[WebReference]:
        payload = await self._get(
            client, BRAVE_CONTEXT_URL, params={"q": topic, "maximum_number_of_urls": 3},
            headers={"X-Subscription-Token": self._brave_key},
        )
        results = []
        grounding = payload.get("grounding")
        if not isinstance(grounding, dict):
            return []
        for item in result_rows(grounding.get("generic")):
            url = item.get("url")
            title = clean_result(item.get("title"), 160)
            snippets = item.get("snippets")
            excerpts = " ".join(clean_result(snippet, 420) for snippet in snippets) if isinstance(snippets, list) else ""
            if isinstance(url, str) and url.startswith("https://") and title and excerpts:
                results.append(WebReference(title, url, shorten(excerpts, width=420, placeholder="…")))
        return results


@lru_cache
def get_public_web_search() -> PublicWebSearch:
    key = get_settings().brave_search_api_key
    return PublicWebSearch(key.get_secret_value() if key else "")
