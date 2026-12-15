# The manager’s Obsidian vault

Use **one private vault for a roster**. A person, company, recording, concert and decision each get a linkable note. The link between them carries the context. You can read the Markdown files in any editor and browse the links in the desk without installing Obsidian.

## Three ways to begin

- **Explore the sample.** In Obsidian, choose Open folder as vault and select [demo/Vault](demo/Vault). Start at [Readme](demo/Vault/Readme.md). This is a public example. Keep real material out of this copy.
- **Use the harness.** Run `python3 -m mimh desk` from the project root. Open `acts/Vault`. A new profile, deal or count is reflected when you rebuild the desk or save in the editor.
- **Start with notes only.** Unpack the separate starter ZIP and open the folder containing `Readme.md` and `.obsidian`. You can make the same blank folder with `python3 -m mimh vault --starter --out private-roster/Vault`. It contains categories, templates, settings, Bases and a blank review. No roster examples are included.

For the starter, create a file named after your artist in References. Run **Templates → Insert template** and choose Artist Template or Creator Template. Create a new meeting note in Notes and insert Meeting Template. Add a link to the profile under the artist property. Open the profile’s backlinks and the Meetings category.

To connect that starter later, back it up and place it at `acts/Vault` **before** the first desk build. With a custom data root use its Vault folder. Never combine it with an existing managed vault by copying one tree over another.

```sh
python3 -m mimh vault --adopt-starter --dry-run
python3 -m mimh vault --adopt-starter
python3 -m mimh vault --check
```

Only the marked starter can be adopted. This preserves your notes and links the folder to the private roster. It does not turn handwritten notes into act settings, tasks, receipts or approvals. If you already made a manual artist profile, link that page to its new managed counterpart. The generator uses a distinguishing suffix when a title is taken.

## How it maps to Kepano

The layout follows [Kepano’s public template](https://github.com/kepano/kepano-obsidian). [Steph Ango describes](https://stephango.com/vault) his personal use of notes at the vault root. The published download includes Notes, so the harness puts generated working notes there and leaves your root available for personal writing. It uses a short folder list, shared properties, internal links and ISO dates. The management templates, prompts and views are project-specific.

| Path | Use |
| --- | --- |
| `.obsidian/` | Core plugin settings, attachment location, property types, templates and daily note defaults. Community plugins are unnecessary. |
| `Attachments/` | Dated, limited audience updates linked from artist profiles. Every changed update has a distinct filename. Review them before sharing. |
| `Categories/` | One page per plural category. Roster, Artists, Creators, Meetings, Actions, Deals, Approvals and other collections embed live Base views. |
| `Clippings/` | Pointers to the local transcript and supporting lines. Full source files stay with the artist’s private work folder. |
| `Daily/` | A YYYY-MM-DD note for a referenced date. Open it to see the corresponding Base. Use monthly and yearly templates for broader reviews. |
| `Notes/` | The manager review, weekly artist reviews, decisions, agreements, receipts, campaigns and private captures. |
| `References/` | The people, companies, places, recordings and talent profiles that notes point to. People with the same name in different artist files stay distinct. |
| `Templates/` | Reusable templates with linked categories and prompts. Insert them from the core Templates command. |
| `Templates/Bases/` | The 25 category Bases plus Everything, Daily, Attachments and Backlinks. Relationship views filter by the note that embeds them. |
| `Readme.md`, `LICENSE`, `.gitignore` | Start here, MIT attribution and local workspace exclusions. The vault’s own ignore file is not protection for private data. |

The [Meetings example in Kepano’s template](https://github.com/kepano/kepano-obsidian/blob/main/Templates/Bases/Meetings.base) and [the Obsidian syntax reference](https://help.obsidian.md/bases/syntax) explain how a view can refer to its current file. The manager vault uses typed [properties](https://help.obsidian.md/properties) such as the following.

```yaml
---
categories:
  - "[[Meetings]]"
artist:
  - "[[Harbor Lights]]"
people:
  - "[[Dana Reyes]]"
date: 2026-12-12
---
```

## What to open each week

1. **Manager review** links all profiles, their current weekly files and urgent work.
2. **An artist’s weekly review** starts on Monday in the profile time zone. The generated section refreshes during that week. Write the rationale, trade-offs and next owner under My notes. Earlier weeks remain in place.
3. **A meeting** links to a clipping, numbered transcript evidence, people and actions. Relative dates stay tentative until confirmed.
4. **A show decision** can link to its show, reported figures, separate estimate and a draft review. The draft still needs an explicit decision in the desk.
5. **A recording** links rights checks. **A deal** links billing, deliverables and any potential conflict. The manager should still inspect the primary documents.

## Capture and refresh

```sh
python3 -m mimh -a riverside note "Tour direction" --type decision --body "Check the calendar before accepting a second date."
python3 -m mimh vault --dry-run
python3 -m mimh vault
python3 -m mimh vault --check
```

The editor’s **Vault → New note** flow also supports journal, meeting, project, decision and review notes. A captured note is yours to edit. Its title and profile may appear in the desk. The note body and free writing under My notes are excluded. A full-text search in Obsidian will also find your private writing. The desk searches its own generated entries and capture titles. Agent access to imported calls is separate and described in [Sources](sources.md).

The default refresh omits direct excerpts from clippings. `vault --quotes` includes supported excerpts only after checking their source again. A normal rebuild returns to the default. Action descriptions, names and meeting metadata can still be sensitive. Keep the entire vault private.

`python3 -m mimh -a riverside vault` produces a separate private vault at `acts/riverside/Vault`. A custom `--out` is a separate export. Regular desk rebuilds refresh their default locations. Single-profile and team vaults have different ownership markers. A single-profile vault can still contain the deal file and internal decisions. Use an [artist update](manager-guide.md#review-before-sharing) for external communication.

## Preserve your writing

- In a generated file, write below **My notes**. Keep the hidden comment above it. The checksum covers only the generated portion.
- A modified generated block is preserved and reported as a conflict. Copy your work to a separate personal note, correct the underlying business record, then restore the managed block from a known good backup or move the changed file outside the vault and regenerate it. Restore your annotation under My notes. Do not erase the only copy of your work.
- Leave the managed Readme marker and the private roster’s `.vault-id` together in backups. A refresh refuses an unrelated nonempty directory, another roster’s vault or a linked file. Avoid editing in a second process during refresh.
- A refresh adds and updates files. It never purges old notes or attachments. Review archived material yourself. Back up the whole data root before upgrades, naming changes or moving a roster.
- The checker reports unresolved note names, missing embedded Base views, duplicate titles and modified generated text. A personal link to a future page may be intentional. The checker is a structural test. Inspect the interactive views in the version of Obsidian you use.
