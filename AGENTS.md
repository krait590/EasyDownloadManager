# Repository Workflow

## Commit Messages

- Every commit message is the concise version summary for the current Codex session or its recap.
- Use a short subject that states the outcome, then a 1-3 bullet body for the key changes and verification when relevant.
- Summarize only the changes included in that commit. Do not paste the raw transcript, internal reasoning, or secrets.
- When one session produces multiple commits, reuse the same recap and narrow each message to that commit's scope.
- Write the message in the language used by the user in the session.

## Remote Pushes

- Never push unless the user explicitly asks to push to a remote branch. Do not push automatically after a commit, verification, or recap.
- Before every push, ask which remote branch to target. The default branch is `desktop-max`, created from `main`.
- By default, push only the latest local version as a single snapshot; do not push earlier local commits or local history.
- Do not rewrite local `main` or replace the remote branch unless the user explicitly requests it.
- Push only after the target branch has been explicitly confirmed by the user.