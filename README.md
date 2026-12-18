# Tech & AI News Publisher

Find recent AI news from technology publishers, draft one factual X post with Codex, and review it before publishing. The post contains text and one or two hashtags. The original article URL appears separately in the terminal and stays in the local publish history.

## Flow

![News search, draft, approval, social proxy, and history](diagrams/tweet_publish_flow.svg)

See the [news proxy architecture](news_proxy/README.md) for switching or combining news sources and the [LLM proxy architecture](llm_proxy/README.md) for changing the drafting backend.

## Project layout

| Component | Responsibility |
|---|---|
| [main.py](main.py) | Runs the pipeline: fetch candidates, draft, ask for approval, and publish. |
| [post_creation/](post_creation/) | Prepares news candidates, holds the [prompts and response schemas](post_creation/prompts.py), validates drafts, and retries hashtags. |
| [news_proxy/](news_proxy/) and [llm_proxy/](llm_proxy/) | Supply the news and model adapters independently of the publisher's editorial rules. |
| [post.py](post.py) | Checks the approved X text for links and duplicates. Sends the text through the social proxy. |
| [social_proxy/](social_proxy/) | Uses a common request and result for each network. The X adapter reads the X credentials, sends the text, and reads the X response. |
| [post_history.py](post_history.py) | Reads and writes the local publish history. |
| [social_agents/](social_agents/) | Uses LangGraph to preview one X post. |

## Setup

Use Python 3.10 or later and Poetry 2.x. From the project directory, run:

```powershell
poetry install
```

Poetry keeps its virtual environment outside the project directory. This lets Windows and WSL use separate environments with the same checkout.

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
poetry run python -m post_creation
```

This fetches news and drafts a post. The terminal prints the candidate stories, the final draft, and the original source URL. The preview makes Free News API and Codex requests and makes no X request or history entry.

If a usable draft has missing, invalid, or oversized hashtags, the script asks Codex once for tags that fit the existing text. The same check applies when publishing.

To check the publishing flow, run `poetry run python main.py` and press **Enter** at the approval prompt to cancel. This makes a new draft.

## Preview with the agent

Use Python 3.11 or later for the agent. From the project directory, run:

```bash
poetry install --extras agent
poetry run python -m social_agents
```

The agent runs one news search. It uses the same news settings, Codex tool restrictions, and draft checks as the publisher. It shows the validated draft and the source URL, then exits. The agent can read recent history for duplicate checks. It sends no post to X and writes no history.

```mermaid
flowchart TD
    Start([Start]) --> Search[Search for news once]
    Search -->|Usable articles| Draft[Select an article and check the draft]
    Search -->|No usable articles| Skip[Report no suitable article]
    Draft -->|No suitable article| Skip
    Draft -->|Valid draft| Preview[Show draft and source URL]
    Search -->|Search error| Error[Report the error]
    Draft -->|Draft error| Error
    Skip --> Stop([Exit])
    Preview --> Stop
    Error --> Stop
```

## Custom voice

Use `post_creation/custom_voice.md` to guide the agent preview and the publisher. Create the file with these headings:

- **Topics to ignore** lists stories or subjects to skip.
- **Topics to favor** lists subjects to prefer when they meet the drafting rules.
- **Writing voice** describes the tone and wording to use.

Exclusions take priority over preferences. Git ignores this optional file.

## Publish one post

```powershell
poetry run python main.py
```

Run this in an interactive terminal. Review the exact draft and its source when prompted, then type **`y`** or **`yes`** to send it to X. The terminal prints **Posted to X** after X accepts the post and the script records it locally. Each run generates a fresh draft, which may differ from a separate preview.

If X returns `402 Payment Required` with depleted credits, check the [X Developer Console](https://console.x.com/) before retrying.

If the result is unknown, check your X account before you try again. If X accepted the post and the history write failed, the error shows the post ID. Check your X account and the local history before you run the command again.

## Run the unit tests

On Ubuntu, run `make test` from the project directory after you run `poetry install`.

```bash
make test
```

In PowerShell, run:

```powershell
poetry run pytest -p no:cacheprovider
```

The tests do not need credentials or network access. They use simulated responses from Free News API, Codex, and X. They use temporary files for current and legacy history. The tests block network connections and process launches.

Install the `agent` extra before you run the agent tests.

## Review publish history

```powershell
poetry run python post_history.py             # Show the latest 15 posts
poetry run python post_history.py --limit 50  # Show up to 50 posts
```

`log.jsonl` stores one JSON record per successful publish, with a UTC timestamp, the published text, and the original article URL. The archive keeps the full history. Draft selection and duplicate checks use only the latest 15 entries. The old `log.json` can be retained as a backup after migration.
