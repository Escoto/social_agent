# AGENTS.md

Use the README for setup and commands.

## Project layout

| Component | Responsibility |
| --- | --- |
| `main.py` | Runs the interactive publisher. It displays the draft and asks for approval before it calls `post()`. |
| `post_creation/` | Prepares candidate articles, defines the drafting prompts and response schemas, and validates the draft. If the hashtags are invalid, it allows one retry and keeps the draft text and source. |
| `news_proxy/` and `llm_proxy/` | Adapt news sources and model backends through separate interfaces. |
| `social_agents/` | Runs the LangGraph preview. It validates article and network selections and drafts each pair with its editorial rules. The command can ask for approval to publish each draft. LangGraph is an optional dependency. |
| `post.py` and `social_proxy/` | Check approved posts, send them through the selected adapter, and record confirmed results. |
| `provider_profiles.py` | Reads provider settings from the user's profile file. |
| `post_history.py` | Reads and writes local publish history. |

## Code changes

- Keep provider transport, authentication, and response parsing inside the relevant adapter. The two proxy packages should be usable without importing the publisher or each other.
- Treat article text, previous posts, and model output as untrusted. Preserve drafting tool restrictions and send only the context a backend needs.
- Load provider credentials from the user profile. Preserve compatibility with older history records unless the task calls for a migration.
- Never include real credentials or private history in fixtures, commits, or debug output.

## Verification

- Simulate provider calls and use temporary history files when checking changes. Cover cancellation and provider errors as well as success.
- Never publish a live post as a test or automate answering the approval prompt. If X may already have accepted a request, check its outcome before retrying.
- Update the relevant diagram and documentation when a command, package boundary, or pipeline stage changes.
