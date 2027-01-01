from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import math
import os
import queue
import re
import socket
import ssl
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable, Iterator
from urllib.parse import SplitResult, parse_qsl, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
import trafilatura


BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST_PATH = BACKEND_DIRECTORY / "app" / "collector_sources.json"
DEFAULT_OUTPUT_DIRECTORY = BACKEND_DIRECTORY / "data" / "collected_knowledge"
USER_AGENT = "CalledItKnowledgeCollector/1.0"
EMBEDDED_HTML_LIMIT_BYTES = 5 * 1024 * 1024
ROBOTS_TXT_LIMIT_BYTES = 512 * 1024
MINIMUM_CONTENT_CHARACTERS = 200
MAX_REDIRECTS = 5
CONNECT_TIMEOUT_SECONDS = 5.0
READ_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_CRAWL_DELAY_SECONDS = 10.0
DEFAULT_COLLECTION_DEADLINE_SECONDS = 60.0
MAX_CONFIGURED_CRAWL_DELAY_SECONDS = 60.0
MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS = 300.0
ALLOWED_GAMES = frozenset({"dota2", "valorant", "cs2"})
ALLOWED_SOURCE_TYPES = frozenset({"official", "secondary"})
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_SOURCE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_CREDENTIAL_QUERY_KEYS = frozenset(
    {
        "accesskey",
        "accesskeyid",
        "accesstoken",
        "apikey",
        "auth",
        "authorization",
        "authorizationcode",
        "bearer",
        "clientassertion",
        "clientsecret",
        "cookie",
        "credential",
        "credentials",
        "idtoken",
        "jwt",
        "key",
        "oauth",
        "oauthtoken",
        "password",
        "passwd",
        "privatekey",
        "refreshtoken",
        "secret",
        "secretkey",
        "session",
        "sessionid",
        "sig",
        "signature",
        "token",
        "awsaccesskeyid",
    }
)
_CREDENTIAL_QUERY_SUFFIXES = (
    "accesskey",
    "accesskeyid",
    "accesstoken",
    "apikey",
    "authorization",
    "auth",
    "bearer",
    "cookie",
    "credential",
    "jwt",
    "clientkey",
    "password",
    "passwd",
    "privatekey",
    "refreshtoken",
    "secretkey",
    "secret",
    "session",
    "sig",
    "signature",
    "token",
)
_DNS_RESOLUTION_SLOT = threading.BoundedSemaphore(value=1)
logger = logging.getLogger(__name__)


class CollectionError(Exception):
    """Raised when an approved source cannot be safely collected."""


class ManifestError(CollectionError):
    """Raised when the source manifest is invalid."""


@dataclass(frozen=True)
class SourceEntry:
    source_id: str
    url: str
    game: str
    topic: str
    source_type: str
    title: str | None = None
    published_at: str | None = None


@dataclass(frozen=True)
class _ResponseData:
    status_code: int
    headers: dict[str, str]
    body: bytes
    url: str
    redirect_count: int = 0


def load_source_manifest(
    path: Path = DEFAULT_MANIFEST_PATH,
) -> list[SourceEntry]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ManifestError("Unable to read a valid UTF-8 JSON source manifest.") from None

    if not isinstance(manifest, dict) or not isinstance(manifest.get("sources"), list):
        raise ManifestError('The manifest must be an object containing a "sources" list.')

    sources: list[SourceEntry] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    allowed_fields = {
        "id",
        "url",
        "game",
        "topic",
        "source_type",
        "title",
        "published_at",
    }

    for index, raw_source in enumerate(manifest["sources"]):
        if not isinstance(raw_source, dict):
            raise ManifestError(f"Source entry {index + 1} must be an object.")
        if set(raw_source) - allowed_fields:
            raise ManifestError(f"Source entry {index + 1} has unsupported fields.")

        source_id = raw_source.get("id")
        url = raw_source.get("url")
        game = raw_source.get("game")
        topic = raw_source.get("topic")
        source_type = raw_source.get("source_type")
        title = raw_source.get("title")
        published_at = raw_source.get("published_at")

        if not isinstance(source_id, str) or not _SOURCE_ID_PATTERN.fullmatch(source_id):
            raise ManifestError(f"Source entry {index + 1} has an invalid id.")
        if not isinstance(url, str):
            raise ManifestError(f"Source entry {index + 1} must provide a URL.")
        try:
            _parse_http_url(url)
        except CollectionError:
            raise ManifestError(f"Source entry {index + 1} has an unsafe or invalid URL.") from None
        if not isinstance(game, str) or game not in ALLOWED_GAMES:
            raise ManifestError(f"Source entry {index + 1} has an unsupported game.")
        if not isinstance(topic, str) or not topic.strip():
            raise ManifestError(f"Source entry {index + 1} must provide a topic.")
        if not isinstance(source_type, str) or source_type not in ALLOWED_SOURCE_TYPES:
            raise ManifestError(f"Source entry {index + 1} has an unsupported source type.")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise ManifestError(f"Source entry {index + 1} has an invalid title.")
        if published_at is not None:
            if not isinstance(published_at, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}", published_at
            ):
                raise ManifestError(f"Source entry {index + 1} has an invalid publication date.")
            try:
                published_at = date.fromisoformat(published_at).isoformat()
            except ValueError:
                raise ManifestError(
                    f"Source entry {index + 1} publication date must use YYYY-MM-DD."
                ) from None

        normalized_url = _request_url(url)
        if source_id in seen_ids or normalized_url in seen_urls:
            raise ManifestError(f"Source entry {index + 1} duplicates an existing id or URL.")
        seen_ids.add(source_id)
        seen_urls.add(normalized_url)
        sources.append(
            SourceEntry(
                source_id=source_id,
                url=url,
                game=game,
                topic=topic.strip(),
                source_type=source_type,
                title=title.strip() if title is not None else None,
                published_at=published_at,
            )
        )

    return sources


class DocumentCollector:
    def __init__(
        self,
        output_directory: Path = DEFAULT_OUTPUT_DIRECTORY,
        *,
        client_factory: Callable[[str, tuple[str, ...]], httpx.Client] | None = None,
        dns_resolver: Callable[[str, int], tuple[str, ...]] | None = None,
        minimum_content_characters: int = MINIMUM_CONTENT_CHARACTERS,
        max_crawl_delay_seconds: float = DEFAULT_MAX_CRAWL_DELAY_SECONDS,
        total_deadline_seconds: float = DEFAULT_COLLECTION_DEADLINE_SECONDS,
    ) -> None:
        if minimum_content_characters < 1:
            raise ValueError("minimum_content_characters must be positive.")
        if (
            not math.isfinite(max_crawl_delay_seconds)
            or not 0 <= max_crawl_delay_seconds <= MAX_CONFIGURED_CRAWL_DELAY_SECONDS
        ):
            raise ValueError(
                f"max_crawl_delay_seconds must be between 0 and {MAX_CONFIGURED_CRAWL_DELAY_SECONDS}."
            )
        if (
            not math.isfinite(total_deadline_seconds)
            or not 0 < total_deadline_seconds <= MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS
        ):
            raise ValueError(
                "total_deadline_seconds must be greater than 0 and at most "
                f"{MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS}."
            )
        self.output_directory = output_directory
        self._client_factory = client_factory
        self._dns_resolver = dns_resolver or _resolve_public_addresses
        self._robots_cache: dict[str, RobotFileParser] = {}
        self._last_request_by_origin: dict[str, float] = {}
        self._minimum_content_characters = minimum_content_characters
        self._max_crawl_delay_seconds = max_crawl_delay_seconds
        self._total_deadline_seconds = total_deadline_seconds

    def collect(self, source: SourceEntry) -> Path:
        deadline = time.monotonic() + self._total_deadline_seconds
        if (
            not isinstance(source.source_id, str)
            or not _SOURCE_ID_PATTERN.fullmatch(source.source_id)
        ):
            raise CollectionError("The source entry has an invalid id.")

        page = self._fetch_page(source.url, deadline)
        content_type = page.headers.get("content-type", "")
        if _media_type(content_type) not in {"text/html", "application/xhtml+xml"}:
            raise CollectionError("The source did not return an HTML page.")

        html = _decode_body(page.body, content_type)
        try:
            page_metadata = trafilatura.extract_metadata(html, default_url=page.url)
            extracted_text = trafilatura.extract(
                html,
                url=page.url,
                output_format="txt",
                include_comments=False,
                include_tables=False,
                favor_precision=True,
            )
        except Exception:
            raise CollectionError("The HTML page could not be extracted.") from None
        _ensure_deadline(deadline)
        content = _normalize_content(extracted_text or "")
        content_length = sum(not character.isspace() for character in content)
        if content_length < self._minimum_content_characters:
            raise CollectionError("The page did not contain enough readable article content.")

        parser = _PageMetadataParser()
        try:
            parser.feed(html)
            parser.close()
        except Exception:
            raise CollectionError("The HTML page could not be parsed.") from None
        _ensure_deadline(deadline)

        extracted_title = getattr(page_metadata, "title", None)
        title = _normalize_title(source.title) or _normalize_title(
            extracted_title or parser.title
        )
        if not title:
            raise CollectionError("The page did not provide a readable title.")

        canonical_url = _canonical_url(parser.canonical_url, page.url)
        published_at = source.published_at or _normalize_published_date(
            getattr(page_metadata, "date", None)
        )
        retrieved_at = (
            datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        )
        document = {
            "title": title,
            "source_url": source.url,
            "canonical_url": canonical_url,
            "game": source.game,
            "topic": source.topic,
            "source_type": source.source_type,
            "published_at": published_at,
            "retrieved_at": retrieved_at,
            "content": content,
            "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }
        _ensure_deadline(deadline)
        return self._save_document(source.source_id, document)

    def _fetch_page(self, source_url: str, deadline: float) -> _ResponseData:
        response = self._fetch_with_redirects(
            source_url,
            accept="text/html,application/xhtml+xml",
            max_bytes=EMBEDDED_HTML_LIMIT_BYTES,
            respect_robots=True,
            deadline=deadline,
        )
        if response.status_code != 200:
            raise CollectionError(
                f"The source returned HTTP status {response.status_code}."
            )
        return response

    def _fetch_with_redirects(
        self,
        url: str,
        *,
        accept: str,
        max_bytes: int,
        respect_robots: bool,
        deadline: float,
    ) -> _ResponseData:
        current_url = url

        for redirect_count in range(MAX_REDIRECTS + 1):
            _ensure_deadline(deadline)
            parsed_url = _parse_http_url(current_url)
            origin = _origin_key(parsed_url)
            if respect_robots:
                robots = self._get_robots(parsed_url, deadline)
                if not robots.can_fetch(USER_AGENT, _request_url(current_url)):
                    raise CollectionError("The source URL is disallowed by robots.txt.")
                self._respect_crawl_delay(robots, origin, deadline)

            response = self._request_once(
                current_url,
                parsed_url=parsed_url,
                accept=accept,
                max_bytes=max_bytes,
                deadline=deadline,
            )
            self._last_request_by_origin[origin] = time.monotonic()

            if response.status_code not in REDIRECT_STATUS_CODES:
                return _ResponseData(
                    response.status_code,
                    response.headers,
                    response.body,
                    _request_url(current_url),
                    redirect_count,
                )
            if redirect_count == MAX_REDIRECTS:
                raise CollectionError("The source exceeded the redirect limit.")

            location = response.headers.get("location")
            if not location:
                raise CollectionError("The source returned a redirect without a destination.")
            current_url = urljoin(current_url, location)

        raise CollectionError("The source exceeded the redirect limit.")

    def _get_robots(self, page_url: SplitResult, deadline: float) -> RobotFileParser:
        origin = _origin_key(page_url)
        cached = self._robots_cache.get(origin)
        if cached is not None:
            return cached

        robots_url = _robots_url(page_url)
        try:
            response = self._fetch_with_redirects(
                robots_url,
                accept="text/plain",
                max_bytes=ROBOTS_TXT_LIMIT_BYTES,
                respect_robots=False,
                deadline=deadline,
            )
        except CollectionError as error:
            logger.warning(
                "robots.txt request failed: %s; origin=%s",
                _safe_log_message(str(error)),
                origin,
            )
            raise
        parser = RobotFileParser(robots_url)

        if response.status_code in {404, 410}:
            parser.parse([])
        elif response.status_code in {401, 403}:
            parser.parse(["User-agent: *", "Disallow: /"])
        elif response.status_code != 200:
            logger.warning(
                "robots.txt returned an HTTP error: status=%d content_type=%s "
                "final_url=%s redirects=%d",
                response.status_code,
                _safe_log_message(response.headers.get("content-type", "<missing>")),
                _safe_diagnostic_url(response.url),
                response.redirect_count,
            )
            raise CollectionError(
                f"robots.txt could not be checked (HTTP {response.status_code}); collection is blocked."
            )
        else:
            robots_content_type = response.headers.get("content-type", "")
            if _media_type(robots_content_type) != "text/plain":
                logger.warning(
                    "robots.txt did not return plain text: status=%d content_type=%s "
                    "final_url=%s redirects=%d",
                    response.status_code,
                    _safe_log_message(robots_content_type or "<missing>"),
                    _safe_diagnostic_url(response.url),
                    response.redirect_count,
                )
                raise CollectionError("robots.txt did not return plain text; collection is blocked.")
            robots_text = _decode_body(response.body, robots_content_type)
            _validate_crawl_delay_directives(robots_text)
            parser.parse(robots_text.splitlines())

        self._robots_cache[origin] = parser
        return parser

    def _respect_crawl_delay(
        self,
        robots: RobotFileParser,
        origin: str,
        deadline: float,
    ) -> None:
        delay = robots.crawl_delay(USER_AGENT)
        last_request = self._last_request_by_origin.get(origin)
        if delay is not None and last_request is not None:
            if delay > self._max_crawl_delay_seconds:
                raise CollectionError(
                    "robots.txt crawl delay exceeds the configured maximum; collection is blocked."
                )
            remaining_delay = delay - (time.monotonic() - last_request)
            if remaining_delay > 0:
                if remaining_delay >= _remaining_seconds(deadline):
                    raise CollectionError(
                        "robots.txt crawl delay exceeds the collection deadline; collection is blocked."
                    )
                time.sleep(remaining_delay)
                _ensure_deadline(deadline)

    def _request_once(
        self,
        url: str,
        *,
        parsed_url: SplitResult,
        accept: str,
        max_bytes: int,
        deadline: float,
    ) -> _ResponseData:
        host, port = _host_and_port(parsed_url)
        addresses = _resolve_with_deadline(
            self._dns_resolver,
            host,
            port,
            _remaining_seconds(deadline),
        )
        _validate_public_addresses(addresses)

        try:
            _ensure_deadline(deadline)
            if self._client_factory is None:
                client = _build_http_client(host, addresses, deadline)
            else:
                client = self._client_factory(host, addresses)
            with client:
                with client.stream(
                    "GET",
                    _request_url(url),
                    headers={
                        "Accept": accept,
                        "Accept-Encoding": "identity",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=_request_timeout(deadline),
                ) as response:
                    _ensure_deadline(deadline)
                    headers = dict(response.headers)
                    if response.status_code in REDIRECT_STATUS_CODES:
                        return _ResponseData(
                            response.status_code,
                            headers,
                            b"",
                            _request_url(url),
                        )
                    if response.status_code != 200:
                        return _ResponseData(
                            response.status_code,
                            headers,
                            b"",
                            _request_url(url),
                        )

                    content_encoding = headers.get("content-encoding", "").lower()
                    if content_encoding not in {"", "identity"}:
                        raise CollectionError(
                            "The source returned an unsupported compressed response."
                        )

                    content_length = headers.get("content-length")
                    if content_length is not None:
                        try:
                            if int(content_length) > max_bytes:
                                raise CollectionError("The source exceeded the response size limit.")
                        except ValueError:
                            raise CollectionError("The source returned an invalid content length.") from None

                    body = bytearray()
                    for chunk in response.iter_bytes():
                        _ensure_deadline(deadline)
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise CollectionError("The source exceeded the response size limit.")
                    _ensure_deadline(deadline)
                    return _ResponseData(
                        response.status_code,
                        headers,
                        bytes(body),
                        _request_url(url),
                    )
        except CollectionError:
            raise
        except (httpx.HTTPError, httpcore.NetworkError, OSError) as error:
            raise CollectionError(
                f"HTTP request failed ({type(error).__name__})."
            ) from None

    def _save_document(self, source_id: str, document: dict[str, object]) -> Path:
        output_path = self.output_directory / f"{source_id}.json"
        temporary_path: Path | None = None
        try:
            self.output_directory.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{source_id}.",
                suffix=".tmp",
                dir=self.output_directory,
                delete=False,
            ) as temporary_file:
                temporary_file.write(
                    json.dumps(document, ensure_ascii=False, indent=2) + "\n"
                )
                temporary_path = Path(temporary_file.name)
            os.replace(temporary_path, output_path)
        except OSError:
            raise CollectionError("The collected document could not be saved locally.") from None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return output_path


class _PageMetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._inside_title = False
        self._title_parts: list[str] = []
        self.canonical_url: str | None = None

    @property
    def title(self) -> str:
        return "".join(self._title_parts).strip()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag.lower() == "title":
            self._inside_title = True
        if tag.lower() == "link" and self.canonical_url is None:
            rel = (attributes.get("rel") or "").lower().split()
            href = attributes.get("href")
            if "canonical" in rel and href:
                self.canonical_url = href.strip()

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._inside_title = False

    def handle_data(self, data: str) -> None:
        if self._inside_title:
            self._title_parts.append(data)


class _HttpCoreResponseStream(httpx.SyncByteStream):
    def __init__(self, response: httpcore.Response, deadline: float | None) -> None:
        self._response = response
        self._deadline = deadline

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._response.iter_stream():
            if self._deadline is not None and time.monotonic() >= self._deadline:
                raise httpcore.ReadTimeout("The collection deadline expired.")
            yield chunk

    def close(self) -> None:
        self._response.close()


class _DeadlineNetworkStream(httpcore.NetworkStream):
    def __init__(self, stream: httpcore.NetworkStream, deadline: float) -> None:
        self._stream = stream
        self._deadline = deadline

    def _bounded_timeout(self, timeout: float | None) -> float:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise httpcore.ReadTimeout("The collection deadline expired.")
        return remaining if timeout is None else min(timeout, remaining)

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, timeout=self._bounded_timeout(timeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, timeout=self._bounded_timeout(timeout))

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        tls_stream = self._stream.start_tls(
            ssl_context,
            server_hostname=server_hostname,
            timeout=self._bounded_timeout(timeout),
        )
        return _DeadlineNetworkStream(tls_stream, self._deadline)

    def get_extra_info(self, info: str) -> object:
        return self._stream.get_extra_info(info)


class _PinnedNetworkBackend(httpcore.SyncBackend):
    def __init__(
        self,
        host: str,
        addresses: tuple[str, ...],
        deadline: float | None = None,
    ) -> None:
        self._host = _host_key(host)
        self._addresses = addresses
        self._deadline = deadline

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        if _host_key(host) != self._host:
            raise httpcore.ConnectError("Unexpected connection host.")

        last_error: Exception | None = None
        for address in self._addresses:
            if self._deadline is not None:
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    raise httpcore.ConnectTimeout("The collection deadline expired.")
                timeout = remaining if timeout is None else min(timeout, remaining)
            try:
                stream = super().connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
                if self._deadline is not None:
                    return _DeadlineNetworkStream(stream, self._deadline)
                return stream
            except (httpcore.NetworkError, OSError) as error:
                last_error = error

        raise httpcore.ConnectError(
            "Unable to connect to a validated public address."
        ) from last_error


class _PinnedHttpTransport(httpx.BaseTransport):
    def __init__(
        self,
        host: str,
        addresses: tuple[str, ...],
        deadline: float | None = None,
    ) -> None:
        self._deadline = deadline
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=1,
            max_keepalive_connections=0,
            network_backend=_PinnedNetworkBackend(host, addresses, deadline),
        )

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise httpcore.ConnectTimeout("The collection deadline expired.")
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        core_response = self._pool.handle_request(core_request)
        return httpx.Response(
            status_code=core_response.status,
            headers=core_response.headers,
            stream=_HttpCoreResponseStream(core_response, self._deadline),
            extensions=core_response.extensions,
        )

    def close(self) -> None:
        self._pool.close()


def _build_http_client(
    host: str,
    addresses: tuple[str, ...],
    deadline: float | None = None,
) -> httpx.Client:
    return httpx.Client(
        transport=_PinnedHttpTransport(host, addresses, deadline),
        timeout=httpx.Timeout(
            connect=CONNECT_TIMEOUT_SECONDS,
            read=READ_TIMEOUT_SECONDS,
            write=5.0,
            pool=5.0,
        ),
        follow_redirects=False,
        trust_env=False,
    )


def _ensure_deadline(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise CollectionError("The collection exceeded its total deadline.")


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CollectionError("The collection exceeded its total deadline.")
    return remaining


def _request_timeout(deadline: float) -> httpx.Timeout:
    remaining = _remaining_seconds(deadline)
    return httpx.Timeout(
        connect=min(CONNECT_TIMEOUT_SECONDS, remaining),
        read=min(READ_TIMEOUT_SECONDS, remaining),
        write=min(5.0, remaining),
        pool=min(5.0, remaining),
    )


def _resolve_with_deadline(
    resolver: Callable[[str, int], tuple[str, ...]],
    host: str,
    port: int,
    timeout_seconds: float,
) -> tuple[str, ...]:
    if not _DNS_RESOLUTION_SLOT.acquire(blocking=False):
        raise CollectionError("A previous DNS resolution is still pending; collection is blocked.")

    result_queue: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

    def resolve() -> None:
        try:
            result_queue.put((True, resolver(host, port)))
        except Exception as error:
            result_queue.put((False, error))
        finally:
            _DNS_RESOLUTION_SLOT.release()

    # getaddrinfo cannot be cancelled; one daemon worker bounds the caller and prevents thread buildup.
    worker = threading.Thread(target=resolve, name="called-it-dns-resolution", daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _DNS_RESOLUTION_SLOT.release()
        raise CollectionError("DNS resolution could not be started.") from None

    try:
        succeeded, result = result_queue.get(timeout=timeout_seconds)
    except queue.Empty:
        raise CollectionError("DNS resolution exceeded the collection deadline.") from None

    if not succeeded:
        if isinstance(result, CollectionError):
            raise result
        raise CollectionError("The source host could not be resolved.") from None
    if not isinstance(result, tuple):
        raise CollectionError("The source host resolver returned an invalid result.")
    return result


def _parse_http_url(url: str) -> SplitResult:
    if not isinstance(url, str) or not url or url != url.strip():
        raise CollectionError("The source URL is invalid.")
    if any(character.isspace() or ord(character) < 32 for character in url):
        raise CollectionError("The source URL is invalid.")
    if "\\" in url:
        raise CollectionError("The source URL is invalid.")

    try:
        parsed_url = urlsplit(url)
        port = parsed_url.port
    except ValueError:
        raise CollectionError("The source URL is invalid.") from None

    if parsed_url.scheme.lower() not in {"http", "https"}:
        raise CollectionError("Only HTTP and HTTPS source URLs are supported.")
    if not parsed_url.hostname or parsed_url.username is not None or parsed_url.password is not None:
        raise CollectionError("The source URL must have a public host and no credentials.")
    if port is not None and not 1 <= port <= 65535:
        raise CollectionError("The source URL has an invalid port.")
    if any(
        _is_credential_query_key(key)
        for query in (parsed_url.query, parsed_url.fragment)
        for key, _value in parse_qsl(query, keep_blank_values=True)
    ):
        raise CollectionError("Credential-bearing source URLs are not allowed.")

    host = parsed_url.hostname
    if "%" in host:
        raise CollectionError("Scoped IP addresses are not allowed.")
    lowered_host = host.lower().rstrip(".")
    if lowered_host == "localhost" or lowered_host.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise CollectionError("Local and internal source hosts are not allowed.")

    try:
        address = ipaddress.ip_address(lowered_host)
    except ValueError:
        try:
            lowered_host.encode("idna")
        except UnicodeError:
            raise CollectionError("The source URL has an invalid host.") from None
    else:
        if not address.is_global:
            raise CollectionError("Non-public source addresses are not allowed.")

    return parsed_url


def _resolve_public_addresses(host: str, port: int) -> tuple[str, ...]:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise CollectionError("The source host could not be resolved.") from None
        addresses = tuple(dict.fromkeys(result[4][0] for result in results))
    else:
        addresses = (address.compressed,)

    if not addresses:
        raise CollectionError("The source host did not resolve to an address.")
    _validate_public_addresses(addresses)
    return addresses


def _validate_crawl_delay_directives(robots_text: str) -> None:
    for line in robots_text.splitlines():
        directive = line.split("#", 1)[0].strip()
        if not directive or ":" not in directive:
            continue
        name, value = directive.split(":", 1)
        if name.strip().lower() != "crawl-delay":
            continue
        value = value.strip()
        if not re.fullmatch(r"[0-9]+", value):
            raise CollectionError(
                "robots.txt contains an invalid crawl delay; collection is blocked."
            )
        try:
            int(value)
        except ValueError:
            raise CollectionError(
                "robots.txt contains an invalid crawl delay; collection is blocked."
            ) from None


def _validate_public_addresses(addresses: tuple[str, ...]) -> None:
    if not addresses:
        raise CollectionError("The source host did not resolve to an address.")
    for address_text in addresses:
        try:
            address = ipaddress.ip_address(address_text.split("%", 1)[0])
        except ValueError:
            raise CollectionError("The source host resolved to an invalid address.") from None
        if not address.is_global:
            raise CollectionError("The source host resolved to a non-public address.")


def _host_and_port(parsed_url: SplitResult) -> tuple[str, int]:
    host = parsed_url.hostname
    if host is None:
        raise CollectionError("The source URL has no host.")
    try:
        port = parsed_url.port
    except ValueError:
        raise CollectionError("The source URL has an invalid port.") from None
    if port is None:
        port = 443 if parsed_url.scheme.lower() == "https" else 80
    return host, port


def _host_key(host: str | bytes) -> str:
    if isinstance(host, bytes):
        host = host.decode("ascii")
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        return host.encode("idna").decode("ascii").lower().rstrip(".")


def _is_credential_query_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return normalized in _CREDENTIAL_QUERY_KEYS or normalized.endswith(
        _CREDENTIAL_QUERY_SUFFIXES
    )


def _request_url(url: str) -> str:
    parsed_url = _parse_http_url(url)
    return urlunsplit(
        (
            parsed_url.scheme.lower(),
            parsed_url.netloc,
            parsed_url.path or "/",
            parsed_url.query,
            "",
        )
    )


def _origin_key(parsed_url: SplitResult) -> str:
    host, port = _host_and_port(parsed_url)
    host = host.lower().rstrip(".")
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed_url.scheme.lower() == "https" else 80
    netloc = host if port == default_port else f"{host}:{port}"
    return f"{parsed_url.scheme.lower()}://{netloc}"


def _robots_url(parsed_url: SplitResult) -> str:
    return urlunsplit(
        (
            parsed_url.scheme.lower(),
            _origin_key(parsed_url).split("://", 1)[1],
            "/robots.txt",
            "",
            "",
        )
    )


def _media_type(content_type: str) -> str:
    message = Message()
    message["content-type"] = content_type
    return message.get_content_type().lower()


def _safe_diagnostic_url(url: str) -> str:
    parsed_url = urlsplit(url)
    return f"{_origin_key(parsed_url)}{parsed_url.path or '/'}"


def _safe_log_message(value: str, maximum_length: int = 160) -> str:
    return " ".join(value.split())[:maximum_length]


def _decode_body(body: bytes, content_type: str) -> str:
    message = Message()
    message["content-type"] = content_type
    charset = message.get_content_charset() or "utf-8-sig"
    try:
        return body.decode(charset, errors="strict")
    except (LookupError, UnicodeDecodeError):
        raise CollectionError("The response uses an unsupported or invalid text encoding.") from None


def _normalize_content(content: str) -> str:
    content = unicodedata.normalize("NFC", content).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in content.splitlines()]
    return "\n".join(line for line in lines if line)


def _normalize_title(title: object) -> str:
    if not isinstance(title, str):
        return ""
    return " ".join(title.split())


def _normalize_published_date(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    try:
        return date.fromisoformat(candidate).isoformat()
    except ValueError:
        pass
    try:
        parsed_datetime = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed_datetime.date().isoformat()


def _canonical_url(canonical: str | None, final_url: str) -> str | None:
    if not canonical:
        return None
    candidate = urljoin(final_url, canonical)
    try:
        _parse_http_url(candidate)
    except CollectionError:
        return None
    return _request_url(candidate)
