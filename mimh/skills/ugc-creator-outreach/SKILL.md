---
name: ugc-creator-outreach
description: Use when finding UGC creators for a song (who already posts in its lane, their median views, a business email only with its source).
roles: marketing
---
# UGC creator outreach

You find who it goes to. Code writes the email in the decider's own format, so you never write it
(see `references/email-format.md` for what the creator will get).

1. Name the lane in the words a creator would use for their own posts ("pool-party edits", "night-drive cuts").
   It becomes the first line of the email.
2. Start from what already works: `read_metrics` `chartex` shows which sounds and creates move.
3. Find creators posting that lane now (web_search, web_fetch, with `--web`). For each, read the profile:
   platform, what they post, median views over recent posts (followers lie), followers. Nothing posted in a
   month: not a target.
4. A business email only where you read it (bio, link-in-bio page, media kit), with that page in `source`.
   No email: leave it empty and they go on the DM list. Never guess an address.
5. `add_creator_target` once per creator. Anyone who looks under 18: `under18` true. They get no email.
6. Stop at ten good targets. Say why the top three.

Never name a rate (creators name theirs), suggest a budget, promise views, mention Spark Ads codes or contact
anyone. The decider drafts the emails with `mimh -a <act> ugc draft "<song>"` and answers each one.
