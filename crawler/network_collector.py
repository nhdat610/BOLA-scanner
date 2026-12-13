"""Collect in-scope HTTP requests and responses made by the browser."""

import asyncio
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit

from core.redaction import clean_headers, clean_url, redact_data, sanitize_response_body


class NetworkCollector:
    def __init__(self, scope, max_response_body, quiet_ms, quiet_timeout_ms):
        self.scope = scope
        self.max_response_body = max_response_body
        self.quiet_ms = quiet_ms
        self.quiet_timeout_ms = quiet_timeout_ms
        self.records = []
        self.authorization_by_host = {}
        self._records_by_request = {}
        self._pending = set()
        self._activity = asyncio.Event()
        self._tasks = []

    def attach(self, page):
        page.on("request", lambda request: self._on_request(request, page.url))
        page.on("response", self._on_response)
        page.on("requestfinished", self._on_request_finished)
        page.on("requestfailed", self._on_request_failed)

    def _on_request(self, request, source_page):
        if not self.scope.contains(request.url):
            return
        if self.scope.allows(request.url) and request.headers.get("authorization"):
            host = (urlsplit(request.url).hostname or "").lower()
            self.authorization_by_host[host] = request.headers["authorization"]
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "method": request.method.upper(),
            "url": clean_url(request.url),
            "resource_type": request.resource_type,
            "source_page": clean_url(source_page),
            "request_headers": clean_headers(request.headers),
            "request_body": sanitize_response_body(
                request.post_data, request.headers.get("content-type")
            ),
            "response": None,
            "error": None,
        }
        self.records.append(record)
        self._records_by_request[request] = record
        self._pending.add(request)
        self._activity.set()

    def _on_response(self, response):
        record = self._records_by_request.get(response.request)
        if record is None:
            return
        record["response"] = {
            "status": response.status,
            "headers": clean_headers(response.headers),
            "body": None,
        }
        if "json" in response.headers.get("content-type", "").lower():
            self._tasks.append(asyncio.create_task(self._capture_body(response, record)))

    async def _capture_body(self, response, record):
        target = record["response"]
        try:
            length = response.headers.get("content-length")
            if length and int(length) > self.max_response_body:
                target["body_truncated"] = True
                return
            body = await response.body()
            if len(body) > self.max_response_body:
                target["body_truncated"] = True
                return
            target["body"] = redact_data(json.loads(body.decode("utf-8")))
        except Exception as error:  # a body that cannot be read must not stop the crawl
            target["body_error"] = str(error)

    def _on_request_finished(self, request):
        self._pending.discard(request)
        self._activity.set()

    def _on_request_failed(self, request):
        record = self._records_by_request.get(request)
        if record is not None:
            record["error"] = request.failure
        self._pending.discard(request)
        self._activity.set()

    async def wait_for_network_quiet(self):
        """Wait until no request is pending and none started for quiet_ms."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.quiet_timeout_ms / 1000
        quiet_seconds = self.quiet_ms / 1000
        while (remaining := deadline - loop.time()) > 0:
            self._activity.clear()
            wait = remaining if self._pending else min(quiet_seconds, remaining)
            try:
                await asyncio.wait_for(self._activity.wait(), timeout=wait)
            except asyncio.TimeoutError:
                return

    async def settle(self):
        """Wait for network activity and pending body downloads to finish."""
        await self.wait_for_network_quiet()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks.clear()
