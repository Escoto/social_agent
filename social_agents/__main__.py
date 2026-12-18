import argparse
import sys

from . import DEFAULT_SEARCH_LIMIT


def _positive_int(value: str) -> int:
    try:
        limit = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Use a positive integer.") from None
    if limit < 1:
        raise argparse.ArgumentTypeError("Use a positive integer.")
    return limit


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview one X post with LangGraph.")
    parser.add_argument(
        "--max-searches",
        type=_positive_int,
        default=DEFAULT_SEARCH_LIMIT,
        help="Maximum number of news searches (default: %(default)s).",
    )
    args = parser.parse_args()

    try:
        from .graph import preview_x_post
    except ModuleNotFoundError as exc:
        if exc.name != "langgraph":
            raise
        print(
            "The agent requires Python 3.11 or later. Run poetry install --extras agent.",
            file=sys.stderr,
        )
        return 1

    try:
        result = preview_x_post(max_searches=args.max_searches)
    except KeyboardInterrupt:
        print("Canceled.", file=sys.stderr)
        return 130
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    if result.draft is not None:
        text, source_url = result.draft
        print(f"Preview:\n{text}\n\nArticle source:\n{source_url}")
    stream = sys.stderr if result.failed else sys.stdout
    print(f"Searches performed: {result.searches}\n{result.reason}", file=stream)
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
