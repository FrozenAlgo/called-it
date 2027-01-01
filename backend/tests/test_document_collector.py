import hashlib
import json
import logging
import socket
import threading
import time
from datetime import date
from pathlib import Path

import httpcore
import httpx
import pytest

from app import collect_documents
from app.services import document_collector
from app.services.document_collector import (
    CollectionError,
    DocumentCollector,
    ManifestError,
    SourceEntry,
    load_source_manifest,
)


TEST_URL = "https://collector.example.test/article"
ARTICLE_TEXT = (
    "This synthetic test paragraph checks article extraction without relying "
    "on external webpages. It describes a competition update and includes "
    "enough readable text for the collector's minimum-content check. "
)
ARTICLE_HTML = f"""
<!doctype html>
<html>
  <head>
    <title>Extracted Article Title</title>
    <link rel="canonical" href="/articles/canonical">
    <meta property="article:published_time" content="2026-12-12T08:30:00Z">
    <script>UNWANTED_SCRIPT_CONTENT</script>
  </head>
  <body>
    <nav>UNWANTED_NAV_CONTENT</nav>
    <article>
      <h1>Extracted Article Title</h1>
      <p>{ARTICLE_TEXT} First section.</p>
      <p>{ARTICLE_TEXT} Second section.</p>
      <p>{ARTICLE_TEXT} Third section.</p>
      <p>{ARTICLE_TEXT} Fourth section.</p>
    </article>
    <footer>UNWANTED_FOOTER_CONTENT</footer>
  </body>
</html>
"""


def _source(**overrides: object) -> SourceEntry:
    values: dict[str, object] = {
        "source_id": "test-article",
        "url": TEST_URL,
        "game": "dota2",
        "topic": "tournament-format",
        "source_type": "official",
        "title": None,
        "published_at": None,
    }
    values.update(overrides)
    return SourceEntry(**values)  # type: ignore[arg-type]


def _make_collector(
    output_directory: Path,
    handler,
    *,
    dns_resolver=None,
    max_crawl_delay_seconds: float = document_collector.DEFAULT_MAX_CRAWL_DELAY_SECONDS,
    total_deadline_seconds: float = document_collector.DEFAULT_COLLECTION_DEADLINE_SECONDS,
) -> DocumentCollector:
    def client_factory(_host: str, _addresses: tuple[str, ...]) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(handler))

    return DocumentCollector(
        output_directory,
        client_factory=client_factory,
        dns_resolver=dns_resolver or (lambda _host, _port: ("93.184.216.34",)),
        max_crawl_delay_seconds=max_crawl_delay_seconds,
        total_deadline_seconds=total_deadline_seconds,
    )


def _respond_to_robots(request: httpx.Request) -> httpx.Response | None:
    if request.url.path == "/robots.txt":
        return httpx.Response(404, request=request)
    return None


def test_successful_extraction_writes_structured_json_and_hash(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            text=ARTICLE_HTML,
            request=request,
        )

    output_path = _make_collector(tmp_path, handler).collect(_source())
    document = json.loads(output_path.read_text(encoding="utf-8"))

    assert output_path.name == "test-article.json"
    assert set(document) == {
        "title",
        "source_url",
        "canonical_url",
        "game",
        "topic",
        "source_type",
        "published_at",
        "retrieved_at",
        "content",
        "content_hash",
    }
    assert document["title"] == "Extracted Article Title"
    assert document["source_url"] == TEST_URL
    assert document["canonical_url"] == "https://collector.example.test/articles/canonical"
    assert document["game"] == "dota2"
    assert document["topic"] == "tournament-format"
    assert document["source_type"] == "official"
    assert document["published_at"] == "2026-12-12"
    assert document["retrieved_at"].endswith("Z")
    assert "UNWANTED_" not in document["content"]
    assert document["content_hash"] == hashlib.sha256(
        document["content"].encode("utf-8")
    ).hexdigest()
    assert all(request.headers["user-agent"] == document_collector.USER_AGENT for request in requests)
    assert all(request.headers["accept-encoding"] == "identity" for request in requests)
    assert all("authorization" not in request.headers for request in requests)
    assert all("cookie" not in request.headers for request in requests)


def test_manifest_metadata_overrides_extracted_metadata(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    source = _source(title="  Manifest Title  ", published_at="2025-09-08")
    output_path = _make_collector(tmp_path, handler).collect(source)
    document = json.loads(output_path.read_text(encoding="utf-8"))

    assert document["title"] == "Manifest Title"
    assert document["published_at"] == "2025-09-08"


def test_missing_publication_date_is_saved_as_null(tmp_path: Path) -> None:
    html_without_date = ARTICLE_HTML.replace(
        '<meta property="article:published_time" content="2026-12-12T08:30:00Z">',
        "",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=html_without_date,
            request=request,
        )

    output_path = _make_collector(tmp_path, handler).collect(_source())

    assert json.loads(output_path.read_text(encoding="utf-8"))["published_at"] is None


def test_safe_redirect_is_followed_and_original_url_is_preserved(
    tmp_path: Path,
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        if request.url.path == "/article":
            return httpx.Response(
                302,
                headers={"location": "/final-article"},
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    output_path = _make_collector(tmp_path, handler).collect(_source())
    document = json.loads(output_path.read_text(encoding="utf-8"))

    assert [request.url.path for request in requests] == [
        "/robots.txt",
        "/article",
        "/final-article",
    ]
    assert document["source_url"] == TEST_URL


def test_invalid_html_encoding_is_rejected(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"\xff",
            request=request,
        )

    with pytest.raises(CollectionError, match="invalid text encoding"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


def test_oversized_response_is_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(document_collector, "EMBEDDED_HTML_LIMIT_BYTES", 64)

    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"x" * 65,
            request=request,
        )

    with pytest.raises(CollectionError, match="response size limit"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize(
    "html",
    [
        "<html><head><title>Empty</title></head><body></body></html>",
        "<html><body><article><p>Too little content.</p></article></body></html>",
    ],
)
def test_insufficient_content_is_not_saved(tmp_path: Path, html: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=html,
            request=request,
        )

    with pytest.raises(CollectionError, match="enough readable article content"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


def test_http_error_is_reported_without_writing_document(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(503, request=request)

    with pytest.raises(CollectionError, match="HTTP status 503"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


def test_timeout_is_reported_without_writing_document(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        raise httpx.ReadTimeout("test timeout", request=request)

    with pytest.raises(CollectionError, match="ReadTimeout"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


def test_non_html_content_type_is_rejected(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            text="Not HTML.",
            request=request,
        )

    with pytest.raises(CollectionError, match="did not return an HTML page"):
        _make_collector(tmp_path, handler).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/admin",
        "http://localhost/",
        "https://user:password@collector.example.test/article",
        "https://collector.example.test/article?API_KEY=fake-value",
        "https://collector.example.test/article?X-API-Key=fake-value",
        "https://collector.example.test/article?accessToken=fake-value",
        "https://collector.example.test/article?AUTHORIZATION=fake-value",
        "https://collector.example.test/article?auth_token=fake-value",
        "https://collector.example.test/article?client_secret=fake-value",
        "https://collector.example.test/article?client-key=fake-value",
        "https://collector.example.test/article?password=fake-value",
        "https://collector.example.test/article?X-Amz-Signature=fake-value",
        "https://collector.example.test/article?AWSAccessKeyId=fake-value",
        "https://collector.example.test/article#access_token=fake-value",
    ],
)
def test_unsafe_source_urls_are_rejected_before_request(
    tmp_path: Path,
    url: str,
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404, request=request)

    with pytest.raises(CollectionError) as error:
        _make_collector(tmp_path, handler).collect(_source(url=url))

    assert requests == []
    assert list(tmp_path.glob("*.json")) == []
    assert "fake-value" not in str(error.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:fake-value@collector.example.test/article",
        "https://collector.example.test/article?api_key=fake-value",
        "https://collector.example.test/article?access_token=fake-value",
        "https://collector.example.test/article?signature=fake-value",
    ],
)
def test_manifest_rejects_sensitive_url_parameters_without_echoing_values(
    tmp_path: Path,
    url: str,
) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "sensitive-url",
                        "url": url,
                        "game": "cs2",
                        "topic": "event-rules",
                        "source_type": "official",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError) as error:
        load_source_manifest(manifest_path)

    assert "fake-value" not in str(error.value)


def test_redirect_to_private_destination_is_rejected(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        robots_response = _respond_to_robots(request)
        if robots_response is not None:
            return robots_response
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/private"},
            request=request,
        )

    with pytest.raises(CollectionError, match="Non-public source addresses"):
        _make_collector(tmp_path, handler).collect(_source())

    assert [request.url.path for request in requests] == ["/robots.txt", "/article"]


def test_private_dns_answer_is_rejected_before_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_factory = httpx.MockTransport(
        lambda request: httpx.Response(404, request=request)
    )
    client_factory = lambda _host, _addresses: httpx.Client(transport=request_factory)
    monkeypatch.setattr(
        document_collector.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.5", 443))
        ],
    )
    collector = DocumentCollector(tmp_path, client_factory=client_factory)

    with pytest.raises(CollectionError, match="non-public address"):
        collector.collect(_source())


def test_robots_disallow_prevents_page_request(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain; charset=utf-8"},
                text="User-agent: *\nDisallow: /article",
                request=request,
            )
        return httpx.Response(200, text=ARTICLE_HTML, request=request)

    with pytest.raises(CollectionError, match="disallowed by robots.txt"):
        _make_collector(tmp_path, handler).collect(_source())

    assert [request.url.path for request in requests] == ["/robots.txt"]


def test_robots_content_type_failure_logs_sanitized_final_response(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                302,
                headers={"location": "/robots-redirect?tracking=private-value"},
                request=request,
            )
        if request.url.path == "/robots-redirect":
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text="Not a robots policy.",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    caplog.set_level(logging.WARNING, logger=document_collector.__name__)
    with pytest.raises(CollectionError, match="did not return plain text"):
        _make_collector(tmp_path, handler).collect(_source())

    assert "status=200" in caplog.text
    assert "content_type=text/html; charset=utf-8" in caplog.text
    assert "final_url=https://collector.example.test/robots-redirect" in caplog.text
    assert "redirects=1" in caplog.text
    assert "private-value" not in caplog.text
    assert "Not a robots policy." not in caplog.text
    assert list(tmp_path.glob("*.json")) == []


def test_robots_http_error_logs_status_without_response_body(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                503,
                headers={"content-type": "text/html"},
                text="private response body",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    caplog.set_level(logging.WARNING, logger=document_collector.__name__)
    with pytest.raises(CollectionError, match="HTTP 503"):
        _make_collector(tmp_path, handler).collect(_source())

    assert "status=503" in caplog.text
    assert "content_type=text/html" in caplog.text
    assert "final_url=https://collector.example.test/robots.txt" in caplog.text
    assert "redirects=0" in caplog.text
    assert "private response body" not in caplog.text
    assert list(tmp_path.glob("*.json")) == []


def test_normal_robots_crawl_delay_is_respected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep_durations: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                text="User-agent: *\nCrawl-delay: 2",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    monkeypatch.setattr(document_collector.time, "sleep", sleep_durations.append)

    _make_collector(
        tmp_path,
        handler,
        max_crawl_delay_seconds=3,
    ).collect(_source())

    assert len(sleep_durations) == 1
    assert 0 < sleep_durations[0] <= 2


def test_excessive_robots_crawl_delay_blocks_collection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                text="User-agent: *\nCrawl-delay: 11",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    monkeypatch.setattr(document_collector.time, "sleep", lambda _seconds: pytest.fail("slept"))
    with pytest.raises(CollectionError, match="exceeds the configured maximum"):
        _make_collector(tmp_path, handler).collect(_source())

    assert requests == ["/robots.txt"]
    assert list(tmp_path.glob("*.json")) == []


def test_missing_robots_crawl_delay_does_not_sleep(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep_durations: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                text="User-agent: *\nAllow: /",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    monkeypatch.setattr(document_collector.time, "sleep", sleep_durations.append)

    _make_collector(tmp_path, handler).collect(_source())

    assert sleep_durations == []


@pytest.mark.parametrize("crawl_delay", ["not-a-number", "-1", "1.5"])
def test_invalid_robots_crawl_delay_blocks_collection(
    tmp_path: Path,
    crawl_delay: str,
) -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            text=f"User-agent: *\nCrawl-delay: {crawl_delay}",
            request=request,
        )

    with pytest.raises(CollectionError, match="invalid crawl delay"):
        _make_collector(tmp_path, handler).collect(_source())

    assert requests == ["/robots.txt"]
    assert list(tmp_path.glob("*.json")) == []


def test_crawl_delay_longer_than_remaining_deadline_blocks_without_sleep(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "text/plain"},
                text="User-agent: *\nCrawl-delay: 5",
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=ARTICLE_HTML,
            request=request,
        )

    monkeypatch.setattr(document_collector.time, "sleep", lambda _seconds: pytest.fail("slept"))
    with pytest.raises(CollectionError, match="exceeds the collection deadline"):
        _make_collector(
            tmp_path,
            handler,
            max_crawl_delay_seconds=10,
            total_deadline_seconds=0.1,
        ).collect(_source())

    assert list(tmp_path.glob("*.json")) == []


def test_slow_response_stream_is_stopped_by_total_deadline(tmp_path: Path) -> None:
    stream_started = threading.Event()

    class SlowResponseStream(httpx.SyncByteStream):
        def __iter__(self):
            stream_started.set()
            yield b"<html><body>"
            time.sleep(0.15)
            yield ARTICLE_HTML.encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            stream=SlowResponseStream(),
            request=request,
        )

    with pytest.raises(CollectionError, match="total deadline"):
        _make_collector(
            tmp_path,
            handler,
            total_deadline_seconds=0.08,
        ).collect(_source())

    assert stream_started.is_set()
    assert list(tmp_path.glob("*.json")) == []


def test_blocked_dns_resolution_is_bounded_and_fails_closed(tmp_path: Path) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_resolver(_host: str, _port: int) -> tuple[str, ...]:
        started.set()
        release.wait()
        return ("93.184.216.34",)

    collector = _make_collector(
        tmp_path,
        lambda request: httpx.Response(404, request=request),
        dns_resolver=blocking_resolver,
        total_deadline_seconds=0.05,
    )
    try:
        with pytest.raises(CollectionError, match="DNS resolution exceeded"):
            collector.collect(_source())
        assert started.is_set()
        assert list(tmp_path.glob("*.json")) == []
    finally:
        release.set()
        assert document_collector._DNS_RESOLUTION_SLOT.acquire(timeout=1)
        document_collector._DNS_RESOLUTION_SLOT.release()


@pytest.mark.parametrize(
    "options",
    [
        {"max_crawl_delay_seconds": 61},
        {"max_crawl_delay_seconds": float("inf")},
        {"total_deadline_seconds": 301},
        {"total_deadline_seconds": float("nan")},
    ],
)
def test_collector_rejects_unbounded_timeout_configuration(
    tmp_path: Path,
    options: dict[str, float],
) -> None:
    with pytest.raises(ValueError):
        DocumentCollector(tmp_path, **options)


def test_pinned_backend_connects_to_only_the_validated_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempted_hosts: list[str] = []

    def fake_connect(
        _self,
        host: str,
        _port: int,
        **_kwargs: object,
    ) -> str:
        attempted_hosts.append(host)
        return host

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", fake_connect)
    backend = document_collector._PinnedNetworkBackend(
        "collector.example.test",
        ("93.184.216.34",),
    )

    result = backend.connect_tcp("collector.example.test", 443)

    assert result == "93.184.216.34"
    assert attempted_hosts == ["93.184.216.34"]


def test_deadline_stream_caps_each_socket_read_to_remaining_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StubNetworkStream:
        def __init__(self) -> None:
            self.read_timeouts: list[float | None] = []

        def read(self, _max_bytes: int, timeout: float | None = None) -> bytes:
            self.read_timeouts.append(timeout)
            return b""

    clock = [10.0]
    monkeypatch.setattr(document_collector.time, "monotonic", lambda: clock[0])
    underlying = StubNetworkStream()
    stream = document_collector._DeadlineNetworkStream(underlying, deadline=15.0)

    stream.read(1, timeout=10.0)
    clock[0] = 14.0
    stream.read(1, timeout=10.0)
    assert underlying.read_timeouts == [5.0, 1.0]

    clock[0] = 15.0
    with pytest.raises(httpcore.ReadTimeout, match="deadline expired"):
        stream.read(1, timeout=10.0)


def test_pinned_transport_streams_httpcore_response_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = document_collector._PinnedHttpTransport(
        "collector.example.test",
        ("93.184.216.34",),
    )
    core_response = httpcore.Response(200, content=b"mock response")
    monkeypatch.setattr(transport._pool, "handle_request", lambda _request: core_response)

    response = transport.handle_request(
        httpx.Request("GET", "https://collector.example.test/article")
    )

    assert response.read() == b"mock response"
    response.close()
    transport.close()


def test_empty_approved_manifest_is_supported(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text('{"sources": []}', encoding="utf-8")

    assert load_source_manifest(manifest_path) == []


def test_manifest_validates_game_and_publication_date(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "approved-item",
                        "url": TEST_URL,
                        "game": "cs2",
                        "topic": "event-rules",
                        "source_type": "secondary",
                        "published_at": "2026-12-20",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    source = load_source_manifest(manifest_path)[0]

    assert source.game == "cs2"
    assert source.published_at == date(2026, 12, 20).isoformat()


@pytest.mark.parametrize(
    "published_at",
    ["20261220", "2026-W51-7", "2026-2-01", "2026-02-30"],
)
def test_manifest_rejects_noncanonical_or_invalid_publication_dates(
    tmp_path: Path,
    published_at: str,
) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "dated-item",
                        "url": TEST_URL,
                        "game": "cs2",
                        "topic": "event-rules",
                        "source_type": "secondary",
                        "published_at": published_at,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="publication date"):
        load_source_manifest(manifest_path)


def test_cli_returns_failure_when_no_sources_are_approved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(collect_documents, "load_source_manifest", lambda _path: [])

    exit_code = collect_documents.main([])

    assert exit_code == 1
    assert "No approved sources configured" in capsys.readouterr().err


def test_cli_collects_only_the_selected_source(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first_source = _source(source_id="first")
    selected_source = _source(source_id="selected")
    collected: list[str] = []

    class CollectorStub:
        def __init__(self, _output_directory: Path, **_kwargs: object) -> None:
            pass

        def collect(self, source: SourceEntry) -> Path:
            collected.append(source.source_id)
            return Path(f"{source.source_id}.json")

    monkeypatch.setattr(
        collect_documents,
        "load_source_manifest",
        lambda _path: [first_source, selected_source],
    )
    monkeypatch.setattr(collect_documents, "DocumentCollector", CollectorStub)

    exit_code = collect_documents.main(["--source-id", "selected"])

    assert exit_code == 0
    assert collected == ["selected"]
    assert "OK selected:" in capsys.readouterr().out


def test_cli_passes_explicit_deadline_and_crawl_delay_limits(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = _source()
    collector_options: dict[str, object] = {}

    class CollectorStub:
        def __init__(self, _output_directory: Path, **kwargs: object) -> None:
            collector_options.update(kwargs)

        def collect(self, _source: SourceEntry) -> Path:
            return Path("test-article.json")

    monkeypatch.setattr(
        collect_documents,
        "load_source_manifest",
        lambda _path: [source],
    )
    monkeypatch.setattr(collect_documents, "DocumentCollector", CollectorStub)

    exit_code = collect_documents.main(
        ["--deadline-seconds", "30", "--max-crawl-delay-seconds", "4"]
    )

    assert exit_code == 0
    assert collector_options == {
        "total_deadline_seconds": 30.0,
        "max_crawl_delay_seconds": 4.0,
    }
    assert "OK test-article:" in capsys.readouterr().out


def test_cli_returns_nonzero_when_any_source_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = _source()

    class CollectorStub:
        def __init__(self, _output_directory: Path, **_kwargs: object) -> None:
            pass

        def collect(self, _source: SourceEntry) -> Path:
            raise CollectionError("mocked collection failure")

    monkeypatch.setattr(
        collect_documents,
        "load_source_manifest",
        lambda _path: [source],
    )
    monkeypatch.setattr(collect_documents, "DocumentCollector", CollectorStub)

    exit_code = collect_documents.main([])

    assert exit_code == 1
    assert "FAILED test-article" in capsys.readouterr().err
