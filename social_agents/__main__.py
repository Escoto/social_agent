import argparse
import sys

from . import DEFAULT_POST_LIMIT, DEFAULT_SEARCH_LIMIT
from .networks import NETWORKS


def _positive_int(value: str) -> int:
    try:
        limit = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Use a positive integer.") from None
    if limit < 1:
        raise argparse.ArgumentTypeError("Use a positive integer.")
    return limit


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview posts for X and LinkedIn with LangGraph.")
    parser.add_argument(
        "--max-searches",
        type=_positive_int,
        default=DEFAULT_SEARCH_LIMIT,
        help="Maximum number of news searches (default: %(default)s).",
    )
    parser.add_argument(
        "--networks", nargs="+", choices=tuple(NETWORKS),
        help="Networks to include. Preview defaults to both. Publish mode defaults to X.",
    )
    for network, profile in NETWORKS.items():
        parser.add_argument(
            f"--max-{network}-posts", type=_positive_int, default=DEFAULT_POST_LIMIT,
            help=f"Maximum {profile.name} drafts (default: %(default)s).",
        )
    parser.add_argument(
        "--max-posts",
        type=_positive_int,
        default=DEFAULT_POST_LIMIT,
        help="Maximum number of posts to preview (default: %(default)s).",
    )
    parser.add_argument("--publish", action="store_true", help="Ask for approval before each post.")
    args = parser.parse_args()

    if args.publish and not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Publishing requires an interactive terminal.", file=sys.stderr)
        return 1

    try:
        from .graph import preview_posts
    except ModuleNotFoundError as exc:
        if exc.name != "langgraph":
            raise
        print(
            "The agent requires Python 3.11 or later. Run poetry install --extras agent.",
            file=sys.stderr,
        )
        return 1

    from .publishing import review_and_publish, show_draft, show_fetched_articles

    try:
        networks = args.networks or (("x",) if args.publish else tuple(NETWORKS))
        result = preview_posts(
            max_searches=args.max_searches,
            max_posts=args.max_posts,
            network_limits={name: getattr(args, f"max_{name}_posts") for name in networks},
            on_search=None if args.publish else show_fetched_articles,
        )
    except KeyboardInterrupt:
        print("Canceled.", file=sys.stderr)
        return 130
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    stream = sys.stderr if result.failed else sys.stdout
    print(
        f"Searches performed: {result.searches}\n{result.reason}",
        file=stream,
        end="\n\n" if result.drafts else "\n",
        flush=True,
    )
    try:
        if args.publish:
            publish_status = review_and_publish(result.drafts)
        else:
            for number, draft in enumerate(result.drafts, start=1):
                show_draft(number, draft)
            publish_status = 0
    except (EOFError, KeyboardInterrupt):
        print("Canceled. The remaining drafts were skipped.", file=sys.stderr)
        return 130
    return 1 if result.failed and publish_status == 0 else publish_status


if __name__ == "__main__":
    raise SystemExit(main())
