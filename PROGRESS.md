# Music Management Agent Harness

## Review candidate · 0.3.2rc1

- [x] Model routes and monthly cost per desk job (`mimh models`). Checks in tests/test_routing.py.
- [x] The florra chat: requests by iMessage, your yes by text, then the link change and the approved reply. Florra's own line, the Sendblue line and the Android line run the same flow. Checks in tests/test_imessage.py, test_florra_line.py, test_sendblue.py and test_android.py.
- [x] @accounting: tag a text, email or call, and your yes puts it on the ledger. 18 checks in tests/test_accounting.py.
- [x] Soundcharts and the fan page tracker are back. 10 checks in tests/test_fan_pages_soundcharts.py.
- [x] UGC outreach, Bounty Sounds listings, `send` and the 11 built-in skills are back. Checks in tests/test_outreach.py and tests/test_skills.py.

Not verified live: Sendblue, the Android gateway on a real phone, SMTP, Bounty Sounds, Soundcharts and Hyperbolic were all tested against fakes. M11 and M15 are still outside this candidate.

## Review candidate · 0.3.1rc1

- [x] Exclusivity overlap includes paid media and usage. Seven checks in tests/test_deal_usage_overlap.py, five of which failed on 0.3.0rc1.
- [x] Brand and sync leads are checked against active exclusive holds. Eight checks in tests/test_opportunity_holds.py. On 0.3.0rc1 a footwear lead in a held US market reached **qualified** with no mention of the hold.
- [x] Muted-post cases match platform names regardless of capitalization. Five checks in tests/test_post_mute_identity.py, two of which failed on 0.3.0rc1.

M11 Release manager and the proposed M15 Warm Introduction Finder are not part of this candidate.

## Local workflow candidate · 0.3.0rc1

- [x] M9 Follow-through cases, separate next moves, replies and proof of completion.
- [x] M10 Opportunity stages, show matching, evidence conflicts and outcomes.
- [x] M12 Dated artist direction, disagreement checks, relationship history and lessons.
- [x] M13 Creative testing, Phone Lab review imports and measured results.
- [x] M14 Draft layouts and limited offline artist editions with separate review.

[Manager walkthrough](docs/workflows.md) · [Fictional example](examples/workflows.py). M11 remains outside this candidate. No external sync, publishing or hosting is included.

## Previous milestones

- [x] M0 Reproduce the supplied archive. All 56 tests passed including four loopback browser checks on Python 3.9.6 and Chromium.
- [x] M1 Protect artist boundaries, transcript evidence and source quality. All 74 tests passed via npm run verify, including 18 regression cases in tests/test_trust.py which originally failed.
- [x] M2 Record management decisions, rights, collections, goals and tour economics. All 109 tests passed via npm run verify, including concurrency, payment corrections, approval readiness and 350 randomized show budgets in tests/test_management.py.
- [x] M3 Put the most important decisions in one usable roster and individual desks. All 125 tests passed via npm run verify, including 10 checks in tests/test_desk.py. See PLAYTEST.md and qa/screens.
- [x] M4 Reconcile statements, source quality and manager follow-through. All 149 tests passed via npm run verify. The example reconciles EUR exactly, retains a USD 74.39 variance and preserves the receipt ledger. See tests/test_royalties.py, tests/test_quality.py and qa/screens/mobile-royalty.png.
- [x] M5 Linked notes, templates and Bases in Kepano’s structure. All 166 tests passed via npm run verify, including 16 vault tests and the phone capture flow. See tests/test_vault.py and PLAYTEST.md.
- [x] M6 Chief of staff ticket decision and human review. All 198 tests passed via npm run verify. 29 synthetic evals in tests/test_agent_decisions.py cover evidence, retry, actor boundaries and approval checks. The phone flow and a mid-review ticket correction passed in tests/test_desk.py.
- [x] M7 Verified private intake, evidence-bound ticket corrections, release ZIPs, fictional samples, wheel installation, field guide and private handoff. All 243 tests passed after clean extraction, including 50 agent checks and 18 offline desk tests. See CHECKPOINT.md.
- [x] M8 Offline muted-post review on the development branch. The single [acceptance test](tests/test_post_mute.py) failed against v0.2.0 with zero cards and three artists in the snapshot. The branch passed all 244 tests. [Inputs and commands](docs/sources.md#review-a-reported-mute) · [Phone](qa/screens/mobile-mute.png).

## M8 checkpoint

The fictional case produced one urgent review with five references and only the focal artist’s 314 streams. Its missing comparison remained unknown. An earlier incomplete report, reimport and duplicate rows preserved the same issue. A later matching playback report closed it without a draft or follow-up. The independent failed CSV import reminder cleared on recovery. Offline Chromium checks passed at 320, 390 and 1440 px with no HTTP requests or page errors.

No blocker remains for the offline regression. Playback, inbox and calendar evidence requires structured local observations. Only configured analytics imports expose source health. Live source access and a general inbox availability model remain outside this change. The original ZIP, v0.2.0 tag and four release artifacts were verified unchanged.
