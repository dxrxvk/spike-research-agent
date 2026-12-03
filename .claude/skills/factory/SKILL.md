---
name: factory
description: Run one ticket through the software factory (plan, approval, build, fast checks, review, ticket run, approval, merge). Use for "/factory T1" or "/factory resume T1".
---
# Factory

Takes one ticket from `factory/backlog.yaml` from plan to merge. You are the line manager:
you start each stage, pass its output to the next and stop at the two approvals. You do not
write the plan, the code or the review yourself, and you never judge a gate result.

Arguments: a ticket id (`T1`), or `resume <ticket id>`.

Records go in `factory/runs/<ticket>/`: `plan.md`, `review.md`, `ticket-run-*.jsonl`,
`status.json` and `logs/`. On `resume`, read `status.json` and the files there, and carry on
from the first stage that has not passed.

## Stages

1. **Ticket.** Read the ticket from `factory/backlog.yaml`. Stop if its `status` is `not ready`.
2. **Plan.** Start the `factory-planner` agent with the ticket. Save its reply as `plan.md`.
3. **Approval 1.** Show the plan to the user and stop. Continue only when they approve.
   If they amend it, save the amended plan.
4. **Build.** Create the worktree and branch from `base_branch` in the backlog:
   `git worktree add .claude/worktrees/<ticket> -b ticket-<ticket> <base_branch>`.
   Start the `factory-builder` agent with the ticket, the approved plan and the worktree path.
5. **Fast checks.** Start the `factory-tester` agent: stage `fast`.
6. **Review.** Start the `factory-reviewer` agent with the ticket, the worktree path and the
   base branch. Do not give it the plan or the builder's report. Save its reply as `review.md`.
   CHANGES NEEDED counts as a failed stage.
7. **Ticket run.** Start the `factory-tester` agent: stage `ticket`. It can take 90 minutes.
8. **Approval 2.** Show the score table, the review verdict and the diff summary
   (`git -C <worktree> diff --stat <base>...HEAD`), then stop. Continue only when the user approves.
9. **Merge.** `git merge --no-ff ticket-<ticket>` into the base branch, copy the ticket-run
   results to the path the user names if they want a new baseline, remove the worktree, and
   commit `factory/runs/<ticket>/`. Never push.

## When a stage fails

Send the failing output back to the `factory-builder` agent once, then run the stages again
from fast checks. If the diff changed after a review, the review runs again. A second
failure of any stage stops the line: report which stage failed, with its output, and wait.

## Rules

- Nothing merges without approval 2. Nothing is pushed.
- The builder works only in its worktree. The base branch is untouched until the merge.
- Gate stages run from the main checkout, so a change cannot alter how it is judged.
- Report every result as the gate printed it. A failed ticket run is a result, not a problem to fix.
