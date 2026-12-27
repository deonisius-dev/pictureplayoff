## What and why

<!-- What this changes for players, hosts or contributors, and why. Link the issue if there is one. -->

## Checklist

- [ ] `.venv/bin/python -m pytest` passes
- [ ] `.venv/bin/ruff check pictureplayoff tests` is clean
- [ ] New game rules or endpoints have tests
- [ ] Screen changes checked at phone width (about 375 px) in English and Russian, on a tablet and on the big screen, with before-and-after screenshots below
- [ ] New or changed text is in every language file
- [ ] Prompt changes (`content/prompts.py`): how the AI players' behavior changes is described above
- [ ] The docs that describe this still match it ([which doc](../blob/main/CONTRIBUTING.md#which-doc-to-update)), and `CHANGELOG.md` has a line under **Unreleased** for what players notice
