"""Preview an X draft from the command line."""

import argparse

from console_exit import run_with_exit_pause

from . import get_top_ai_story, get_tweet


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview an X post without publishing it.")
    parser.parse_args()
    stories = get_top_ai_story()
    print(f"Selected stories:\n{stories}\n")
    draft, source_url = get_tweet(stories)
    print(f"Preview:\n{draft}\n\nArticle source:\n{source_url}")


if __name__ == "__main__":
    run_with_exit_pause(main)
