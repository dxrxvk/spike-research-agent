---
name: factory
description: Run one ticket through the software factory (plan, approval, build, fast checks, review, gate, pull request). Use for "/factory T1" or "/factory resume T1".
---
# Factory

Takes one ticket from `factory/backlog.yaml` from plan to merge. The product is the bug
localiser in `src/bugloc/`. You are the line manager:
you start each stage, pass its output to the next and stop at the two approvals: the plan,
and the pull request the line ends with. You do not
write the plan, the code or the review yourself, and you never judge a gate result.

Arguments: a ticket id (`T1`), or `resume <ticket id>`.

Records go in `factory/runs/<ticket>/`: `plan.md`, `review.md`, `gate-*.jsonl`, `heldout.jsonl`, `pr.md`,
`status.json` and `logs/`. On `resume`, read `status.json` and the files there, and carry on
from the first stage that has not passed.

## Stages

1. **Ticket.** Read the ticket from `tickets` in `factory/backlog.yaml`. Stop if it is not
   there; `candidates` and `parked` entries are not tickets.
2. **Plan.** Start the `factory-planner` agent with the ticket. Save its reply as `plan.md`.
3. **Approval 1.** Show the plan to the user and stop. Continue only when they approve.
   If they amend it, save the amended plan.
4. **Build.** Create the worktree and branch from `base_branch` in the backlog:
   `git worktree add .claude/worktrees/<ticket> -b ticket-<ticket> <base_branch>`.
   Start the `factory-builder` agent with the ticket, the approved plan and the worktree path.
5. **Fast checks.** Start the `factory-tester` agent: stage `fast`.
6. **Review.** Start the `factory-reviewer` agent with the ticket, the worktree path and the
   base branch. Do not give it the plan or the builder's report. Save its reply as `review.md`.
   CHANGES NEEDED counts as a failed stage. Record the outcome, which the pull request step
   checks: `uv run python -c "from factory.gate import record; record('<ticket>', 'review', <True or False>, verdict='<verdict line>')"`.
7. **Gate.** Start the `factory-tester` agent: stage `gate`. Every bug case runs on Claude,
   which takes up to 20 minutes and costs under a dollar.
8. **Held-back report.** Only after a gate pass. From the main checkout, run the held-back
   cases on the ticket's code and save the results in the run record:
   `cd <worktree> && FACTORY_TICKET=<ticket>-heldout uv run python -m bugloc_evals.run --cases bugloc_evals/heldout.json --profile anthropic --repeat 3 --workers 3 --out <main checkout>/factory/runs/<ticket>/heldout.jsonl`.
   It is a report, not a gate: nothing passes or fails on it.
9. **Pull request.** Only after a gate pass. A failed ticket gets no pull request.
   - Build the description in plain code: `uv run python -m factory.pr --ticket <ticket> --heldout factory/runs/<ticket>/heldout.jsonl`.
     It prints the title and writes `factory/runs/<ticket>/pr.md`. Do not edit that text.
     It also prints `baseline: replace` or `baseline: keep`. The baseline only moves up: a
     run that passed inside the allowance but scored below the baseline does not replace it.
   - On the ticket branch, add one commit of the line's own: copy `factory/runs/<ticket>/`
     from the main checkout into the worktree and move the ticket to `closed` in
     `factory/backlog.yaml` with its outcome. Only if the builder printed `baseline: replace`,
     also copy the current baseline to `factory/baseline/bugloc-anthropic-before-<ticket>.jsonl`
     and copy the gate results over `factory/baseline/bugloc-anthropic.jsonl`. Merging the
     pull request then moves the code, the record and, when it moved, the baseline together.
   - Push `ticket-<ticket>` and open the pull request against the base branch with
     `gh pr create --base <base_branch> --head ticket-<ticket> --title "<title>" --body-file factory/runs/<ticket>/pr.md`.
     Use the account the user named for pull requests, for that command only.
   - Then delete the tracked files of `factory/runs/<ticket>/` from the main checkout (keep
     `logs/`, which is ignored). The pull request now carries them, and git would refuse to
     fast-forward over untracked copies after the merge.
10. **Approval 2 is the merge.** Give the user the pull request link and stop. The user reads
    it and merges it on GitHub. Never merge it yourself and never record the approval.
11. **After the merge** (`/factory resume <ticket>`): confirm the pull request is merged,
    fast-forward the base branch from origin, run `uv run pytest -q` and
    `uv run python -m bugloc_evals.verify`, and remove the worktree.

## When a stage fails

Send the failing output back to the `factory-builder` agent once, then run the stages again
from fast checks. If the diff changed after a review, the review runs again. A second
failure of any stage stops the line: report which stage failed, with its output, and wait.

## Rules

- Nothing merges without approval 2, which is the user merging the pull request. Only the
  base branch and ticket branches are pushed, and only after a gate pass.
- Never write an approval into the run record. Approvals belong to the user.
- The builder works only in its worktree. The base branch is untouched until the merge.
- Gate stages run from the main checkout, so a change cannot alter how it is judged.
- Report every result as the gate printed it. A failed gate is a result, not a problem to fix.
- The gate spends API credit. Run it once per attempt, and say what it cost.
