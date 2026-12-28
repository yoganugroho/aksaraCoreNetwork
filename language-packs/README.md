# Language packs

Interface translations that sit on top of the English messages in `apps/web/messages/en.json`. Any key a pack doesn't have is shown in English.

| File | Language |
|---|---|
| `id.json` | Bahasa Indonesia (terms in [`id.glossary.md`](id.glossary.md)) |

## Install

These packs come with the app. A new install gets them, and every deploy updates an installed pack whose `version` is lower than the one here. An edited pack keeps its place only with a higher `version`. A pack an admin removed stays removed.

For any other pack, or to put one back, a platform admin can upload the file under **Settings → Language packs**. You can also install it on the server:

```bash
cd apps/api && python -m app.cli.language_pack install ../../language-packs/id.json
```

Installing the same locale again replaces the existing pack.

## Keeping a pack current

The API checks every message against the English one: it must be valid ICU and use the same `{arguments}` and `<tags>`. `apps/api/tests/test_language_pack_id.py` runs the same check, so CI fails when an English message's arguments change or a key is removed.

When `en.json` changes:

1. Run `make sync-messages`. It also copies the packs into the API, so run it again after step 3.
2. Translate the new or changed keys in the pack. Delete any keys English no longer has.
3. Bump `version` in the pack. Without that, deploys don't update installed copies.
4. Run `pytest tests/test_language_pack_id.py -s` from `apps/api`. It prints the coverage.
