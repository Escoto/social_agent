# Social Posting

**Turn recent AI news into an X post you can review before you publish.**

Social Posting finds a story, drafts a short post with Codex, and shows the original article so you can check the facts. Use a preview to try it without X credentials. When you are ready to publish, you approve the exact text in the terminal.

[Quick start](#quick-start) · [Custom voice](#custom-voice) · [Publish to X](#publish-to-x) · [Contribute](#contribute)

## Quick start

You need Python 3.10 or later, Poetry 2.x, a signed-in Codex CLI, and a Free News API token. The optional LangGraph preview needs Python 3.11 or later. See [Poetry installation](https://python-poetry.org/docs/#installation), [Codex CLI setup](https://learn.chatgpt.com/docs/codex/cli), and [Free News API](https://freenewsapi.ai/).

1. Clone the repository and install the project.

   ```bash
   git clone https://github.com/Escoto/social_posting.git
   cd social_posting
   poetry install
   ```

2. Set your news token in the current terminal.

   **PowerShell**

   ```powershell
   $env:X_POSTING_FREENEWS_API_TOKEN = "your-token"
   ```

   **Bash**

   ```bash
   export X_POSTING_FREENEWS_API_TOKEN="your-token"
   ```

3. Preview a post.

   ```bash
   poetry run python -m post_creation
   ```

The preview lists the candidate articles before it shows the draft and source.

```text
Preview:
Example Lab released a smaller model for speech recognition on phones. #AI #SpeechRecognition

Article source:
https://example.org/news/speech-model
```

On Windows, Social Posting can also find the CLI bundled with the Codex desktop app. If PowerShell cannot find `poetry`, try `python -m poetry` in its place. Poetry uses separate virtual environments for Windows and WSL.

## Preview with LangGraph

Install the optional agent to preview up to two X drafts per run. The agent starts with `NEWS_QUERY`, then decides whether to search again, select articles, or stop.

```bash
poetry install --extras agent
poetry run python -m social_agents
```

Both previews use the same news settings, writing guidance, and draft checks. They contact Free News API and Codex. The interactive publisher is the only command that sends a post to X.

The agent keeps articles from earlier searches and rejects repeat queries. It runs up to three searches by default. To change the limit, pass a positive number with `--max-searches`. At the end, the terminal shows the number of searches and why the agent stopped.

Use `--max-posts` to change the post limit. The agent can return an empty plan. It rejects a plan with duplicate article IDs, unknown IDs, or articles from recent X history. The writer receives one article at a time. The preview shows each article's source and validation result. The terminal still shows valid drafts if another draft fails.

<details>
<summary>Agent workflow</summary>

```mermaid
flowchart LR
    Start([Start]) --> Search[Search for news and keep the results]
    Search --> Decide{Model decision}
    Decide -->|New query within the limit| Search
    Decide -->|Article plan| Plan[Check article IDs, history, and post limit]
    Decide -->|Stop or search limit reached| Report[Show search count and reason]
    Plan -->|Valid plan| Draft[Write and validate one draft per article]
    Plan -->|Empty plan| Report
    Plan -->|Invalid plan| Error[Report the error]
    Draft --> Preview[Show each source and validation result]
    Search -->|Search error| Error[Report the error]
    Decide -->|Invalid decision or provider error| Error
    Preview --> Report
    Error --> Report
    Report --> Stop([Exit])
```

</details>

## Custom voice

Create `post_creation/custom_voice.md` to tell the drafting model which stories to skip, which ones to prefer, and how to write in your voice. Use the three headings in this sample file.

```markdown
## Topics to ignore
- Funding announcements that give no product or research details.

## Topics to favor
- Open-source model releases and results on small devices.

## Writing voice
- Use short sentences. Lead with the specific change.
```

The model gives exclusions priority over preferences. The file is optional and Git ignores it.

### News and model settings

Set these values in your environment or a local `.env` file.

| Setting | Default | What it changes |
| --- | --- | --- |
| `NEWS_QUERY` | `AI` | The search terms. The default search covers English results from technology publishers over the past seven days. |
| `NEWS_SOURCES` | `freenews` | The news sources to use. Free News API is the built-in source. |
| `LLM_BACKEND` | `codex` | The drafting backend. Codex CLI is the built-in backend. |
| `LLM_MODEL` | `gpt-6.2-sol` | The model that Codex uses. |

The older `FREENEWS_QUERY` setting also works. Store credentials in environment variables.

## Publish to X

Set these four environment variables for an X app and account with write access and available API credits.

- `X_POSTING_CONSUMER_KEY`
- `X_POSTING_CONSUMER_SECRET`
- `X_POSTING_ACCESS_TOKEN`
- `X_POSTING_ACCESS_TOKEN_SECRET`

Run this command in an interactive terminal to start the review.

```bash
poetry run python main.py
```

This command makes a fresh draft. Review the text and source, then type **`y`** or **`yes`** to publish, or press **Enter** to cancel. X receives the text and one or two hashtags. The source URL stays in the terminal and local history.

### Review your publish history

```bash
poetry run python post_history.py
poetry run python post_history.py --limit 50
```

The first command shows the latest 15 posts. Each successful publication adds the time, text, and source URL to `log.jsonl`. Draft selection and duplicate checks use the latest 15 records. Keep any old `log.json` as a backup after migration. Git ignores both history files and `.env`.

### If publishing fails

- **HTTP 402** — Check your API credits in the [X Developer Console](https://console.x.com/).
- **Unknown result** — Check your X account before you try again.
- **History write failed after X accepted the post** — Use the post ID in the error to check your X account. Check the local history before you run the command again.

## How it works

The preview commands and the publisher share candidate preparation and draft validation. Separate adapters handle news retrieval, model requests, and X publishing.

<details>
<summary>Publisher workflow</summary>

![News search, draft, approval, X publishing, and local history](diagrams/tweet_publish_flow.svg)

</details>

To extend the project, see the [news adapter guide](news_proxy/README.md) and the [drafting backend guide](llm_proxy/README.md).

## Contribute

Run the full suite with simulated providers and temporary history files. The tests run without credentials or network access.

```bash
poetry install --extras agent
poetry run pytest -p no:cacheprovider
```

On Ubuntu, you can also run `make test`. See [AGENTS.md](AGENTS.md) for the package layout and verification rules.

Use [GitHub Issues](https://github.com/Escoto/social_posting/issues) to report a problem or suggest an improvement.
