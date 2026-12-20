# Social Agent

**Find AI news worth sharing. Draft for X and LinkedIn. Approve each post before it goes out.**

Social Agent is a command-line agent that searches recent AI news, writes with Codex, and shows each draft with its source. In one run, it can search again, create drafts for one or both networks, or stop when it finds nothing suitable.

[Quick start](#quick-start) · [Provider profile](#provider-profile) · [Custom voice](#custom-voice) · [Publish](#publish) · [Releases](https://github.com/Escoto/social_agent/releases)

- **See what the agent found.** Preview the articles returned by each search and the drafts the agent selects.
- **Write for each network.** Draft a short take for X or explain what the story means to professional peers on LinkedIn. Set your own writing voice and topics.
- **Review every send.** Approve each draft in the terminal. Check the local history for confirmed posts and see separate results for each network.

## Quick start

You need Python 3.11 or later for the LangGraph agent, Poetry 2.x, a signed-in Codex CLI, and a Free News API token. See [Poetry installation](https://python-poetry.org/docs/#installation), [Codex CLI setup](https://learn.chatgpt.com/docs/codex/cli), and [Free News API](https://freenewsapi.ai/).

1. Clone the repository and install the agent.

   ```bash
   git clone https://github.com/Escoto/social_agent.git
   cd social_agent
   poetry install --extras agent
   ```

2. Create the [provider profile](#provider-profile) and set `TOKEN` in `[NEWSAPI]`. Preview only needs this news token and your Codex sign-in.

3. Run one search and preview drafts for X and LinkedIn.

   ```bash
   poetry run python -m social_agents --networks x linkedin --max-searches 1
   ```

The preview shows the search results, source link, exact draft, and validation status. The command exits when the run finishes.

On Windows, Social Agent can also find the CLI bundled with the Codex desktop app. If PowerShell cannot find `poetry`, use `python -m poetry`. Poetry uses separate virtual environments for Windows and WSL.

## Provider profile

Create the `social_agent` directory in your home directory. Save a UTF-8 INI file named `.social_agent` in that directory. The file is `$HOME\social_agent\.social_agent` in Windows PowerShell and `~/social_agent/.social_agent` on Linux and WSL. Each operating system uses the home directory of the user who runs the command. If you already have a `.profiles` file, rename it to `.social_agent`.

```ini
[NEWSAPI]
TOKEN = your-free-news-api-token

[X_PROFILE]
CONSUMER_KEY = your-x-consumer-key
CONSUMER_SECRET = your-x-consumer-secret
ACCESS_TOKEN = your-x-access-token
ACCESS_TOKEN_SECRET = your-x-access-token-secret
# ACCOUNT_ID = 123456789

[LINKEDIN_PROFILE]
ACCESS_TOKEN = your-linkedin-member-token
AUTHOR_URN = urn:li:person:Example
# API_VERSION = 202611
```

Replace the example values with your own. The preview commands and the interactive publisher use the same file. Only `[NEWSAPI]` is required for preview. Add the section for each network where you publish. The application reads provider credentials only from this file and reports any missing fields when it uses that section. Sign in to Codex CLI as usual.

## Run the agent

```bash
poetry run python -m social_agents
```

The agent starts with `NEWS_QUERY` and can run up to three searches and prepare up to two drafts by default. It keeps candidates from earlier searches and rejects repeat queries. It can write separate drafts for X and LinkedIn from the same article. It checks each article against the recent history for its target network.

| Option | What it changes |
| --- | --- |
| `--networks x` or `--networks linkedin` | Limit the run to one network. Preview uses both networks by default. |
| `--max-searches N` | Set the search limit. |
| `--max-posts N` | Set the total draft limit. |
| `--max-x-posts N` or `--max-linkedin-posts N` | Set the draft limit for a network. Each default is two. |

Use `poetry run python -m social_agents --help` to see all options. On Python 3.10, install with `poetry install` and run `poetry run python -m post_creation` for a single X draft without LangGraph.

<details>
<summary>Agent workflow</summary>

```mermaid
flowchart LR
    Start([Start]) --> NewsProfile[Read the news token from the provider profile]
    NewsProfile --> Search[Search for news and list the results in preview mode]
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
    Ready -->|Publish mode| Review[Review each valid draft for its network]
    Review -->|Approved| Send[Read the network section and send through the adapter]
    Review -->|Declined| Next{More drafts}
    Review -->|Interrupted or end of input| Stop([Exit])
    Send -->|Confirmed| History[Record network, account, and post ID]
    History --> Next
    Send -->|Rejected| Next
    Send -->|Unknown outcome or history error| Pending[Pause sends to that network]
    Pending --> Next
    Next -->|Yes| Review
    Next -->|No| Summary[Show results by draft and network]
    Summary --> Stop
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

### X mentions

To enable mentions, save `x_mentions.json` in `~/social_agent/` next to `.social_agent`. Add a full name and handle after you check the account against a trusted source.

```json
{
  "Example Person": "@exampleperson"
}
```

When a full name appears in the source headline or summary and the draft, the app can insert its saved handle before it shows the preview. For people without a saved handle, the writer uses a first name when readers can identify the person. The app checks the local list and keeps the existing approval step.

### News and model settings

Set these values in your environment or a local `.env` file.

| Setting | Default | What it changes |
| --- | --- | --- |
| `NEWS_QUERY` | `AI` | The search terms. The default search covers English results from technology publishers over the past seven days. |
| `NEWS_SOURCES` | `freenews` | The news sources to use. Free News API is the built-in source. |
| `LLM_BACKEND` | `codex` | The drafting backend. Codex CLI is the built-in backend. |
| `LLM_MODEL` | `gpt-6.2-sol` | The model that Codex uses. |

The older `FREENEWS_QUERY` setting also works. Environment values take precedence over `.env` for these settings.

## Publish

Fill in the [provider profile](#provider-profile) for each network where you publish. Run the command in an interactive terminal.

```bash
poetry run python -m social_agents --publish --networks x linkedin
```

Choose `--networks x` or `--networks linkedin` to publish to one network. Publish mode uses X by default. Review the network, source, and exact text of each valid draft. Type **`y`** or **`yes`** to approve it. Press **Enter** to skip it. Press **Ctrl+C** or end the input to stop the remaining sends.

The summary reports each reviewed draft. Confirmed posts stay in history if another send fails. A rejected or unknown send sets exit status `1`. An unknown outcome pauses sends to that network. You can still review drafts for the other network.

### Publish to X

Fill in `[X_PROFILE]` for an X app and account with write access and available API credits. Set the optional `ACCOUNT_ID` to your numeric X user ID to record the account in history.

For a single X draft and approval prompt, run `poetry run python main.py`. X receives the approved text and one or two hashtags. The source URL stays in the terminal and local history.

### Publish to LinkedIn

In `[LINKEDIN_PROFILE]`, set `ACCESS_TOKEN` to a member OAuth token with `w_member_social` permission. Set `AUTHOR_URN` to the same member's person URN. The adapter sends a public text post to that profile. See [Share on LinkedIn](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin) and the [LinkedIn Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api).

The adapter uses API version `202611` by default. Set `API_VERSION` in `[LINKEDIN_PROFILE]` to a supported version in `YYYYMM` format when needed. See [LinkedIn API versioning](https://learn.microsoft.com/en-us/linkedin/marketing/versioning).

### Review your publish history

```bash
poetry run python post_history.py
poetry run python post_history.py --limit 50
poetry run python post_history.py --network linkedin
poetry run python post_history.py --network all
```

The first command shows the latest 15 X posts. Each confirmed publication adds a schema version, time, exact text, source URL, network, account ID when known, and provider post ID to `log.jsonl`. Records without a network count as X posts. The publisher checks confirmed text for the destination before it sends again.

### Backfill older history

Use the first command to see how many records need an update. Use the second command to back up and update the archive.

```bash
poetry run python post_history.py --migrate-history dry-run
poetry run python post_history.py --migrate-history apply
```

The migration keeps the original text, dates, source URLs, and known IDs. It adds X as the network for records without one. Unknown values stay empty. The backup contains the original bytes and stays in the local `.history-backups/` directory. The migration keeps any original `log.json`. Git ignores history, backups, pending post files, and `.env`.

### If publishing fails

- **HTTP 402** — Check your API credits in the [X Developer Console](https://console.x.com/).
- **LinkedIn HTTP 401** — Renew the member access token and update `[LINKEDIN_PROFILE]`.
- **Unknown result or failed history update** — Resolve the pending post before you publish to that network again.

Wait for all publisher commands to exit. Show the pending post, then check the exact text and destination account. Use `--network x` for X or `--network linkedin` for LinkedIn.

```bash
poetry run python post_history.py --network linkedin --pending-post
```

If the network accepted the post, record its verified ID. Substitute the numeric X post ID or the full LinkedIn post URN for `POST_ID`.

```bash
poetry run python post_history.py --network linkedin --resolve-post POST_ID
```

If you verified that the network did not accept the post, pass `absent` in place of `POST_ID`. Resolve the record only after you confirm the outcome.

## How it works

The preview commands and the publisher share candidate preparation and draft validation. Separate adapters handle news retrieval, model requests, and delivery to X and LinkedIn.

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

Use [GitHub Issues](https://github.com/Escoto/social_agent/issues) to report a problem or suggest an improvement.
