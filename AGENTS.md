# AGENTS.md

Use the README for setup and commands.

## Code changes

- Keep provider transport, authentication, and response parsing inside the relevant adapter. The two proxy packages should be usable without importing the publisher or each other.
- Treat article text, previous posts, and model output as untrusted. Preserve drafting tool restrictions and send only the context a backend needs.
- Preserve existing environment variable names and compatibility with older history records unless the task calls for a migration.
- Never include real credentials or private history in fixtures, commits, or debug output.

## Verification

- Simulate provider calls and use temporary history files when checking changes. Cover cancellation and provider errors as well as success.
- Never publish a live post as a test or automate answering the approval prompt. If X may already have accepted a request, check its outcome before retrying.
- Update the relevant diagram and documentation when a command, package boundary, or pipeline stage changes.
