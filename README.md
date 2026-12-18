# Tech & AI News Publisher

Find recent AI news from technology publishers, draft one factual X post with Codex, and review it before publishing. The post contains text and one or two hashtags. The original article URL appears separately in the terminal and stays in the local publish history.

## Flow

![Flow from news search and Codex drafting through preview, approval, X publishing, and JSON Lines history](diagrams/tweet_publish_flow.svg)

See the [news proxy architecture](news_proxy/README.md) for switching or combining news sources and the [LLM proxy architecture](llm_proxy/README.md) for changing the drafting backend.

## Project layout

| Component | Responsibility |
|---|---|
| [main.py](main.py) | Runs the pipeline: fetch candidates, draft, ask for approval, and publish. |
| [post_creation/](post_creation/) | Prepares news candidates, holds the [prompts and response schemas](post_creation/prompts.py), validates drafts, and retries hashtags. |
| [news_proxy/](news_proxy/) and [llm_proxy/](llm_proxy/) | Supply the news and model adapters independently of the publisher's editorial rules. |
| [post.py](post.py) and [post_history.py](post_history.py) | Send approved text to X and maintain the local publish history. |

## Setup

Use Python 3.10 or later. From the project folder in PowerShell, install the Python dependencies:

```powershell
python -m pip install python-dotenv tweepy
```

Sign in to Codex. The Codex adapter looks for the CLI on `PATH` first and can also find the CLI bundled with the Codex desktop app on Windows. The default backend is `codex`, with `gpt-6.2-sol` as its default model. Set `LLM_BACKEND` or `LLM_MODEL` in your environment or `.env` to change those settings.

Set these Windows user environment variables, then open a fresh PowerShell window so Python can see them:

| Variable | Required for |
|---|---|
| `X_POSTING_FREENEWS_API_TOKEN` | Previewing and publishing with Free News API |
| `X_POSTING_CONSUMER_KEY` | Publishing |
| `X_POSTING_CONSUMER_SECRET` | Publishing |
| `X_POSTING_ACCESS_TOKEN` | Publishing |
| `X_POSTING_ACCESS_TOKEN_SECRET` | Publishing |

Use the environment or an optional local `.env` for noncredential settings:

```dotenv
# NEWS_SOURCES=freenews
# NEWS_QUERY=AI chips
# LLM_BACKEND=codex
# LLM_MODEL=gpt-6.2-sol
```

The default query is `AI`, with English results from technology publishers over the past seven days. The older `FREENEWS_QUERY` setting still works. Free News API is the current default source. Once more sources are registered, list them in `NEWS_SOURCES` separated by commas to combine them.

Publishing requires X credentials with write access and available X API credits. The repo ignores `.env`, `log.jsonl`, and the legacy `log.json`.

## Dry run

```powershell
python -m post_creation
```

This fetches news and drafts a post. The terminal prints the candidate stories, the final draft, and the original source URL. The preview makes Free News API and Codex requests and makes no X request or history entry.

If a usable draft has missing, invalid, or oversized hashtags, the script asks Codex once for tags that fit the existing text. The same check applies when publishing.

To rehearse the publishing flow, run `python .\main.py` and press **Enter** at the confirmation prompt to cancel. This generates a fresh draft.

## Publish one post

```powershell
python .\main.py
```

Run this in an interactive terminal. Review the exact draft and its source when prompted, then type **`y`** or **`yes`** to send it to X. The terminal prints **Posted to X** after X accepts the post and the script records it locally. Each run generates a fresh draft, which may differ from a separate preview.

If X returns `402 Payment Required` with depleted credits, check the [X Developer Console](https://console.x.com/) before retrying.

## Review publish history

```powershell
python .\post_history.py             # Show the latest 15 posts
python .\post_history.py --limit 50  # Show up to 50 posts
```

`log.jsonl` stores one JSON record per successful publish, with a UTC timestamp, the published text, and the original article URL. The archive keeps the full history. Draft selection and duplicate checks use only the latest 15 entries. The old `log.json` can be retained as a backup after migration.
