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

Install the optional agent to preview up to two drafts per run across X and LinkedIn. The agent starts with `NEWS_QUERY`, then decides whether to search again, select articles for the enabled networks, or stop. It can select the same article for both networks and write a separate post for each.

```bash
poetry install --extras agent
poetry run python -m social_agents
```

Both previews use the same news settings, writing guidance, and draft checks. They contact Free News API and Codex. To send a post from the agent, use `--publish` and approve each draft in the terminal.

The agent keeps articles from earlier searches and rejects repeat queries. It runs up to three searches by default. To change the limit, pass a positive number with `--max-searches`. The terminal reports the search count and drafting result before it shows any drafts.

Use `--networks x` or `--networks linkedin` to limit the preview to one network. `--max-posts` sets the total limit. `--max-x-posts` and `--max-linkedin-posts` set the limits for each network. All three limits default to two.

The agent can return an empty plan. It rejects repeated article and network pairs, unknown article IDs, and articles in the recent history for that network. The writer receives one article at a time. Each preview shows the network, the source headline and summary when available, the source URL, the draft, and the validation result. Valid drafts still appear if another draft fails.

<details>
<summary>Agent workflow</summary>

```mermaid
flowchart LR
    Start([Start]) --> Search[Search for news and keep the results]
    Search --> Decide{Model decision}
    Decide -->|New query within the limit| Search
    Decide -->|Article plan| Plan[Check article and network pairs, history, and limits]
    Decide -->|Stop or search limit reached| Report[Show search count and reason]
    Plan -->|Valid plan| Draft[Write and validate one draft per article and network]
    Plan -->|Empty plan| Report
    Plan -->|Invalid plan| Error[Report the error]
    Draft --> Ready[Show search count and draft count]
    Search -->|Search error| Error[Report the error]
    Decide -->|Invalid decision or provider error| Error
    Ready -->|Preview mode| Preview[Show source note, network draft, and validation]
    Ready -->|Publish mode| Review[Preview LinkedIn drafts and review each valid X draft]
    Review -->|Approved| Send[Send to X and record confirmed results]
    Review -->|Declined| Next{More drafts}
    Review -->|Interrupted or end of input| Stop([Exit])
    Send -->|Confirmed or rejected| Next
    Send -->|Unknown outcome or history error| Stop
    Next -->|Yes| Review
    Next -->|No| Stop
    Preview --> Stop
    Error --> Report
    Report --> Stop
```

</details>

## Custom voice

The built-in prompts set the style for each network. X opens with a direct take and supports it with a fact from the article. The writer can skip a story that offers no useful angle. LinkedIn explains why the story matters to professional peers. Use `post_creation/custom_voice.md` to tell the drafting model which stories to skip, which ones to prefer, and how to sound like you.

```markdown
## Topics to ignore
- Funding announcements that give no product or research details.

## Topics to favor
- Open-source model releases and results on small devices.

## Writing voice
- Use short sentences. Lead with the specific change.

### X
- Sound curious and direct. Skip stock openings.

### LinkedIn
- Explain what the change means for engineering teams.
```

The model gives exclusions priority over preferences. Shared writing guidance applies to both networks. If the matching network subsection gives different guidance, the model uses that subsection. The file is optional and Git ignores it.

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

To review and publish several drafts, run the agent with the same X credentials in an interactive terminal.

```bash
poetry run python -m social_agents --publish
```

Publish mode defaults to X. Approve each valid X draft after you review the network, exact text, and source. Add `--networks x linkedin` to see LinkedIn previews during the same run. Press **Enter** to decline the current X draft. Press **Ctrl+C** or end the input to stop the remaining sends. The agent reports each send result. An unknown outcome or a history error stops the batch.

### Review your publish history

```bash
poetry run python post_history.py
poetry run python post_history.py --limit 50
```

The first command shows the latest 15 posts. Each successful publication adds the time, text, source URL, network, and X post ID to `log.jsonl`. Records without a network count as X posts. Draft selection and similar-text checks use the latest 15 records. Before a send, the publisher also checks the full history for the same text. Keep any old `log.json` as a backup after migration. Git ignores the history files, the pending post file, and `.env`.

### If publishing fails

- **HTTP 402** — Check your API credits in the [X Developer Console](https://console.x.com/).
- **Unknown result or failed history update** — Resolve the pending post before you publish again.

Wait for all publisher commands to exit. Show the pending post, then check the exact text in your X account.

```bash
poetry run python post_history.py --pending-x-post
```

If X accepted the post, record its verified ID. Substitute the actual numeric ID for `POST_ID`.

```bash
poetry run python post_history.py --resolve-x-post POST_ID
```

If you verified that X did not accept the post, clear the record with `poetry run python post_history.py --resolve-x-post absent`. Resolve the record only after you confirm the outcome.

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
