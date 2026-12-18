import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview one X post with LangGraph.")
    parser.parse_args()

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
        draft = preview_x_post()
    except KeyboardInterrupt:
        print("Canceled.", file=sys.stderr)
        return 130
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    if draft is None:
        print("No suitable article to preview.")
    else:
        text, source_url = draft
        print(f"Preview:\n{text}\n\nArticle source:\n{source_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
