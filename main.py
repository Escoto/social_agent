import sys

from console_exit import run_with_exit_pause
from post import x_post
from post_creation import get_top_ai_story, get_tweet


def _approve_draft() -> bool:
    try:
        return input("Publish this exact draft to X? [y/N] ").strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        return False


def main() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError(
            "Publishing requires interactive confirmation. Run python -m post_creation to preview."
        )

    stories = get_top_ai_story()
    print(f"Selected stories:\n============================\n{stories}\n============================\n")

    post_text, source_url = get_tweet(stories)
    print(f"Draft:\n============================\n{post_text}\n============================\n")
    print(f"Article source: {source_url}\n")

    if not _approve_draft():
        print("Canceled. Nothing was published.")
        return

    x_post(post_text, source_url=source_url)


if __name__ == "__main__":
    run_with_exit_pause(main)
