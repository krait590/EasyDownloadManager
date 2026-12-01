# Repository Workflow

## Commit Messages

- Every commit message is the concise version summary for the current Codex session or its recap.
- Use a short subject that states the outcome, then a 1-3 bullet body for the key changes and verification when relevant.
- Summarize only the changes included in that commit. Do not paste the raw transcript, internal reasoning, or secrets.
- When one session produces multiple commits, reuse the same recap and narrow each message to that commit's scope.
- Write the message in the language used by the user in the session.

## Remote Pushes

- Never push unless the user explicitly asks to push to a remote branch. Do not push automatically after a commit, verification, or recap.
- Push to `main` by default. Only push another branch when the user explicitly names it.
- If the target branch is ambiguous, ask before pushing.
- Push `main` as a normal fast-forward history. Do not rewrite or force-push it.
- When the user explicitly requests snapshot-style publishing to a separate branch, push only the latest tree as a single snapshot to that branch; never apply that workflow to `main`.
