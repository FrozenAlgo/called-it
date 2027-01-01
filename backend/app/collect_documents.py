import argparse
import math
import sys
from collections.abc import Sequence

from app.services.document_collector import (
    DEFAULT_COLLECTION_DEADLINE_SECONDS,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_MAX_CRAWL_DELAY_SECONDS,
    DEFAULT_OUTPUT_DIRECTORY,
    MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS,
    MAX_CONFIGURED_CRAWL_DELAY_SECONDS,
    CollectionError,
    DocumentCollector,
    load_source_manifest,
)


def _positive_finite_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a finite number of seconds") from None
    if (
        not math.isfinite(seconds)
        or seconds <= 0
        or seconds > MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS
    ):
        raise argparse.ArgumentTypeError(
            f"must be greater than zero and at most {MAX_CONFIGURED_COLLECTION_DEADLINE_SECONDS}"
        )
    return seconds


def _nonnegative_finite_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a finite number of seconds") from None
    if (
        not math.isfinite(seconds)
        or seconds < 0
        or seconds > MAX_CONFIGURED_CRAWL_DELAY_SECONDS
    ):
        raise argparse.ArgumentTypeError(
            f"must be between zero and {MAX_CONFIGURED_CRAWL_DELAY_SECONDS}"
        )
    return seconds


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect approved esports webpages into local JSON documents."
    )
    parser.add_argument(
        "--source-id",
        help="Collect only the entry with this id from the approved source manifest.",
    )
    parser.add_argument(
        "--max-crawl-delay-seconds",
        type=_nonnegative_finite_seconds,
        default=DEFAULT_MAX_CRAWL_DELAY_SECONDS,
        help="Maximum accepted robots.txt crawl delay (default: 10 seconds).",
    )
    parser.add_argument(
        "--deadline-seconds",
        type=_positive_finite_seconds,
        default=DEFAULT_COLLECTION_DEADLINE_SECONDS,
        help="Total time limit per source collection (default: 60 seconds).",
    )
    arguments = parser.parse_args(argv)

    try:
        sources = load_source_manifest(DEFAULT_MANIFEST_PATH)
    except CollectionError as error:
        print(f"Manifest error: {error}", file=sys.stderr)
        return 2

    if arguments.source_id:
        sources = [source for source in sources if source.source_id == arguments.source_id]
        if not sources:
            print(
                f"No source with id {arguments.source_id!r} exists in the manifest.",
                file=sys.stderr,
            )
            return 2
    elif not sources:
        print(
            f"No approved sources configured in {DEFAULT_MANIFEST_PATH}.",
            file=sys.stderr,
        )
        return 1

    collector = DocumentCollector(
        DEFAULT_OUTPUT_DIRECTORY,
        max_crawl_delay_seconds=arguments.max_crawl_delay_seconds,
        total_deadline_seconds=arguments.deadline_seconds,
    )
    failed = False
    for source in sources:
        try:
            output_path = collector.collect(source)
            print(f"OK {source.source_id}: {output_path}")
        except CollectionError as error:
            print(f"FAILED {source.source_id}: {error}", file=sys.stderr)
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
