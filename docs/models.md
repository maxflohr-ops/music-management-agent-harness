# Model routes

A price list for the jobs a cheaper model could run. Nothing in the desk calls these models yet. Run `mimh models` to see each route and a month's estimated cost.

Agent runs (`mimh run`) call tools, so they stay on Claude through `brain.py`, and `mimh report` meters them. The jobs below only read text and write text, so they can run on any OpenAI-compatible endpoint. Hyperbolic is the low-cost default.

## The routes

Rates were read from [hyperbolic.ai/inference](https://hyperbolic.ai/inference) on 15 December 2026, in USD per million tokens. The volumes are assumptions. Change them for your roster.

| Job | What it does | Model | Assumed volume | $/month |
| --- | --- | --- | --- | ---: |
| `watchers` | Reads Shazam and YouTube views-per-hour snapshots and says what moved | deepseek-v4-flash-0731 | 4 artists × 2 watchers, hourly | 1.56 |
| `transcripts` | Turns a meeting transcript into a draft action thread | deepseek-v4.1-flash | 60 calls, ~15k tokens each | 0.21 |
| `phone` | The thinking behind a live call or meeting | glm-5.3-flash | 20 hours, a reply about every 10 s | 3.08 |
| `research` | Reads the day's fetched trend pages, charts and news | deepseek-v4.1-flash | one ~300k-token sweep a day | 1.53 |
| `deep_pass` | Weekly read that proposes three ideas with sources | kimi-k3 | one pass a week | 4.80 |
| `stream_chat` | Reads your own show's chat and surfaces questions, commands and moments | glm-5.3-flash | 4-hour show daily, every 30 s | 3.11 |
| `clip_picks` | Picks clip moments and hooks from a show transcript | deepseek-v4.1-flash | one 4-hour transcript a day | 0.27 |
| `comment_replies` | Drafts replies to real comments on accounts you run | deepseek-v4-flash-0731 | 3,000 comments | 0.32 |
| **Total** | | | | **14.88** |

The `phone` cost covers the model only. Speech, transcription and phone numbers are billed by your voice provider.

## Change a route

Price one job on another model without changing anything:

```sh
mimh models --use watchers=glm-5.3-flash
mimh models --use deep_pass=glm-5.3 --json
```

Keep a choice for one artist in `act.json`. The `--use` flag wins over it:

```json
"models": {"watchers": "glm-5.3-flash"}
```

Unknown jobs and models are refused. Live jobs (`phone`, `stream_chat`) refuse glm-5.3, which reasons on every turn and is too slow for a live reply.

## Call a model

`mimh.routing.OpenAICompatible` sends one Chat Completions request with the job's model and returns a draft with its token use and cost. It sends no tools and has no way to post, send or pay. Set `HYPERBOLIC_API_KEY` first. Inference keys start with `sk_live_`. Personal Hyperbolic accounts need the Pro tier, which takes a one-time deposit of $5 or more.

```python
from mimh.routing import OpenAICompatible
draft = OpenAICompatible().complete("transcripts", [{"role": "user", "content": transcript}])
```

## Rules that travel with each job

- **Watchers.** A spike is a signal to investigate. It does not prove why a song is moving.
- **Phone.** Say it is an AI when asked.
- **Research.** The models cannot browse. The harness fetches the pages and keeps a source and date on every claim.
- **Stream chat.** Your own channel and real viewers only. Nothing that adds plays, views or streams.
- **Comment replies.** Drafts only, approved before anyone posts. No persona or burner accounts, and no comments posing as fans.

## Not verified yet

- **Tool calling.** Hyperbolic documents Chat Completions and streaming. Tool use isn't confirmed, so agent runs stay on Claude.
- **Video and audio input.** The model page says some models accept images, video or audio, but the rate card lists every model as text. Test before routing clip picks from video instead of transcripts.
- **Live behavior.** These routes are priced, not benchmarked. Check latency before putting a model on a live call or stream.
