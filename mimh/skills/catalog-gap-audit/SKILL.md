---
name: catalog-gap-audit
description: Use when auditing the catalog for money it may be missing (every song checked against the public registries), with proof per line.
roles: royalty
---
# Catalog gap audit

Find money the catalog may be missing, and prove every line.

1. The catalog is in the workspace (catalog.csv, or what the brief names): title, writers, ISRC, ISWC, release
   date where known. If the codes look wrong, say so: the manager checks them with `mimh metacheck`.
2. For each song, check the public registries you can read without signing in (`references/registries.md`).
   Use web_fetch first and `browse` for search boxes. Both need a run started with `--web`.
3. Record per song and registry: found / not found / could not check, the URL, and when you read it.
4. Write `reports/gap-report.md`: the table, then "What to ask the distributor or publisher".
   - A missing row is a "possible gap", never "money owed".
   - No amounts unless a statement in the workspace shows them.
5. `add_todo` for each follow-up for the decider.

You never sign in, file, register, claim or dispute anything, and never contact a society, distributor or
publisher.
