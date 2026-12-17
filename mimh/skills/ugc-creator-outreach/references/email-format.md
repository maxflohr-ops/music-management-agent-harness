# What the creator receives

Written by code (`mimh -a <act> ugc draft <song>`), queued for the decider's yes, and sent only after it:
by the opt-in email channel (`mimh -a <act> send <code>`), or by a person from the handoff file.

Subject: Paid edits: <song> by <act>

    Hey,

    I'm <sender>, <act>'s <role>. Your <lane> are exactly what we want for <act>'s new single "<song>"
    (<label>), out <when>. <hook>

    Paid edits with the sound, posted <window>. Post from your own account, no paid boosting. Tag each one #ad.

    What's your rate for 1 edit, 3, and 5? For reference, our budget is <budget>. Please also confirm
    you're 18+. We need that for paid posts.

    Sound: <TikTok sound link>
    Spotify: <Spotify link>

    <sender>

Why each part is there:
- The lane line proves you watched their page. Your lane wording goes in as written, so make it theirs.
- The creator names the rate. Rates come back into `mimh -a <act> ugc rate`.
- The budget sentence appears only when the decider set one on the campaign (`ugc campaign --budget`), in
  their words. Nobody else adds money to an email.
- The 18+ check is required for paid posts. An under-18 creator gets no email at all.
- #ad is the paid-post disclosure. "No paid boosting" means no Spark Ads, and no Spark Ads code is ever asked
  for in outreach.
