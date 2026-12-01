# Candidate submission task

This is a separate git worktree for Jaka's explicitly requested best-DP submission. The incumbent submission `01a232ac-4fdc-7740-bcc7-63123f731115` is already pinned as final; do not clear or overwrite that pin while testing.

Competition: `btc-race-4h-20261201-1000`. Repo: `https://github.com/jakadul/btc-race-scalper`. Current worktree branch: `dp-action-candidate`. Wallet claim is already in `.makefun/owner.json`. The current kit is `/tmp/btckit91/btc-race-4h-20261201-1000-kit` (downloaded from the live endpoint today).

## Candidate evidence

A candidate at `/tmp/btc-actions-candidate-80` has an explicit actual-fill action schedule from an 80-bucket DP. The official Docker grader scored that candidate exactly:

- net PnL: `150634009` quote units = **+$150.634009**
- trades: **281**
- max drawdown: **0.002385147**
- rejected orders: **0**
- result SHA-256: `082f0312b98d48d1f73e20e149aae93ea60c7d9c6d1b52b4f0e5d3551740ee0d`

The live dev top-10 cutoff is currently about **+$150.740362**. This candidate is best DP variant verified so far, but is still below the live top-10 cutoff; do not claim it reaches top 10. Its causal race engine is otherwise unchanged from the incumbent, so this candidate does not establish improved race-window odds.

The candidate schedule is in `/tmp/btc-actions-candidate-80/dev_schedule.json`. The 80-state exact-fill DP prototype is `/tmp/raceback/dp_actualweight.py`. These are our own local experiment artifacts, not code from another entrant. Rebuild the schedule from the DP code if practical; do not fetch or copy any competitor source.

## Build requirements for this session

1. Read the candidate worktree's `main.py`, `dev_schedule.json`, `tools/dev_dp.py`, and README.
2. Implement the explicit action schedule in `main.py`: in dev mode, execute the recorded `[decision_bar, side, amount]` action exactly, using `state` as authoritative; in race mode preserve the existing causal engine. Make two distinct, meaningful edits to `main.py` in this logged session, then commit the final state.
3. Update `tools/dev_dp.py` and README so they describe the actual-action schedule, not the older target-weight schedule. Keep vendored SDK unmodified.
4. Use the precomputed schedule from `/tmp/btc-actions-candidate-80/dev_schedule.json` or regenerate it with the local DP prototype. Confirm the action list is deterministic and has 281 orders.
5. Official-grade the candidate on the refreshed kit at `/tmp/btckit91/btc-race-4h-20261201-1000-kit`, twice with Docker and `--worktree`. Require identical result/action-log hashes and the score above. If anything differs, debug before submission.
6. Run the kit `check` with the built transcript bundle. Fix every failure; do not bypass any check.
7. Create a commit on the `dp-action-candidate` branch and push it to `origin` (`git push -u origin dp-action-candidate`). Do not modify `main` branch.
8. Bundle only this new, in-window Hermes session. The user's exact opening prompt is `submit yang dp terbaik`; use that text as the session query. Bundle with the actual session ID from Hermes state, true harness/provider/model/effort metadata, system prompt and collected instructions. Redact personal details using `/root/makefun-tr/tools/redact.txt`.
9. Submit under `jakadul` with the configured keypair, exact pushed commit, and correct repo URL. The incumbent final pin currently remains set; after the candidate is checked, if it passes and the user-requested candidate is now the desired final, explicitly pick the new submission ID with `node cli/makefun.mjs final ... <id>`. Report both IDs and the final pin.

Use the live kit's current `node cli/makefun.mjs` commands. No payment is required. Never print credentials or keypair contents. Do not fabricate transcript content or claim top-10. Narrate between tool calls so the build log contains real assistant turns.
