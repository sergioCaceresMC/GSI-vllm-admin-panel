---
name: vllm-admin-commits
description: Prepare and create local Conventional Commits for verified changes in vllm-admin when asked to commit or organize Git history.
---

Read AGENTS.md for the repository conventions and checks. Inspect git status and both staged and unstaged diffs before selecting changes. Preserve pre-existing edits and staging outside the task. Group related changes into independently verifiable commits and use short imperative Conventional Commit subjects. Run the checks relevant to each group and inspect its staged diff before committing. Verify the resulting commits and report their hashes and any outstanding checks or Git permission failures. Keep commits local unless the user separately requests a push.
