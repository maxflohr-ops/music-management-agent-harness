---
name: fan-page-bounty
description: Use when accounts are already posting the act's sound and the question is whether to back them with a Bounty Sounds clipping bounty.
roles: marketing
---
# Fan pages and bounties

1. `read_metrics` `chartex`: the sound's creates over the last week, with the pull date. `read_metrics`
   `fan_pages`: the fan page tracker, fan-run pages by median views and last post, which the decider keeps with
   `mimh -a ID fanpages`. With `--web`, read the sound's public page for who is posting it. Median views and
   last post decide. Followers don't.
2. A bounty fits when several accounts already post the sound and creates are flat or rising. One account
   alone is a creator to reach (ugc-creator-outreach), not a bounty.
3. You don't draft bounties. File the choice with `ask_owner`: for example "Bounty on <song>", "UGC creators
   first", "Wait two weeks". Give your pick and the numbers behind it (with source and date). The rate per 1K
   views and the purse are the decider's call. Never suggest a figure.
4. What happens after a yes, so you can say it plainly:
   - The decider runs `mimh -a <act> bounty draft "<song>" --per-1k <rate> --purse <amount> --sound <TikTok link>`
     and answers its code yes.
   - `mimh -a <act> send <code>` lists it on Bounty Sounds when listing is on, or writes a handoff for a
     person to list at bountysounds.com/list-sound.
   - Bounty Sounds returns a checkout link for the listing fee. A person pays it and posts the purse.
     Money never moves through the harness, and featured placement is never bought.
