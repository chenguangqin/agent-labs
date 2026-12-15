---
name: release-notes
description: Write release notes from the git history of the workspace
---
# Release notes

1. Run `git log --oneline <since>..HEAD` (ask for `<since>` if the user did not give it).
2. Group commits: Features, Fixes, Other. Drop merge commits and pure formatting changes.
3. Use the layout in `template.md` (read it with `load_skill_file`).
4. One line per change, in plain language for users, not commit-message style.
