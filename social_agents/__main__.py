import argparse
import sys

from . import DEFAULT_POST_LIMIT, DEFAULT_SEARCH_LIMIT


def _positive_int(value: str) -> int:
    try:
        limit = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Use a positive integer.") from None
    if limit < 1:
        raise argparse.ArgumentTypeError("Use a positive integer.")
    return limit


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview X posts with LangGraph.")
    parser.add_argument(
        "--max-searches",
        type=_positive_int,
        default=DEFAULT_SEARCH_LIMIT,
        help="Maximum number of news searches (default: %(default)s).",
    )
    parser.add_argument(
        "--max-posts",
        type=_positive_int,
        default=DEFAULT_POST_LIMIT,
        help="Maximum number of posts to preview (default: %(default)s).",
    )
    args = parser.parse_args()

    try:
        from .graph import preview_x_posts
    except ModuleNotFoundError as exc:
        if exc.name != "langgraph":
            raise
        print(
            "The agent requires Python 3.11 or later. Run poetry install --extras agent.",
            file=sys.stderr,
        )
        return 1

    try:
        result = preview_x_posts(max_searches=args.max_searches, max_posts=args.max_posts)
    except KeyboardInterrupt:
        print("Canceled.", file=sys.stderr)
        return 130
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    for number, draft in enumerate(result.drafts, start=1):
        print(f"Draft {number} ({draft.article_id})")
        if draft.text is not None:
            print(f"Preview:\n{draft.text}\n")
        print(f"Article source:\n{draft.source_url}")
        print(f"Validation: {draft.status.capitalize()}")
        if draft.reason:
            print(draft.reason)
        print()
    stream = sys.stderr if result.failed else sys.stdout
    print(f"Searches performed: {result.searches}\n{result.reason}", file=stream)
    return 1 if result.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
