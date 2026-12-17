---
name: call-actions
description: Use when turning a meeting transcript into decisions, actions and open questions on the call's action thread.
roles: chief
---
# Call actions

1. Read the call: `search_calls` for the decision words ("we'll", "let's", "by Friday", names).
2. `add_thread_item`, one per item:
   - `quote`: the exact words from the transcript. Code checks them, so copy, don't paraphrase.
   - action: the owner must be named in the call. No owner said means it's an open question.
   - `due`: only if a date was said, as YYYY-MM-DD.
3. What someone said on a call is a claim, not a checked fact. Numbers from a call stay "said on the call"
   until `read_metrics` backs them.
4. Skip small talk and anything personal.

The manager closes an action with evidence (`mimh -a <act> actions --done <id> --evidence ...`). You never do.
