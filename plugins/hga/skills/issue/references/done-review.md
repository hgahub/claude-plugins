# Step 8 — the done review

Read from `SKILL.md`, step 8, point 6. The worker does not grade itself: a reviewer with a fresh context checks the
PR's head against the issue's acceptance criteria, one by one, and `HGA done-review` records its verdict. Step 8's
machine check (`HGA evidence --step 8`) fails without a DONE verdict for the PR's current head, or a NOT DONE the
maintainer accepted.

## Starting the reviewer

1. **Fresh context:** a subagent started with the Agent tool, not a fork. It inherits nothing of the implementing
   conversation. It gets only the prompt below, filled in. Give it no summary, no list of what was done, and no
   reading of the diff.
2. **The prompt** — fill in the placeholders and leave the rest as it is:

   ```text
   You are the done reviewer of a pull request. Decide, criterion by criterion, whether the pull request's
   head commit meets the issue's acceptance criteria. You have not seen the work and you do not trust anyone's
   claim that it is done: read the code yourself.

   Repository: <owner/repo> · Issue: #<n> · Pull request: #<pr> · Head commit: <full head SHA>
   Checkout of that head (read-only): <worktree path>

   The issue's acceptance criteria, verbatim:
   <the issue's "Acceptance criteria" section, copied unchanged, numbered as in the issue>

   Deliberately left for later in this PR: <for a deliberately partial PR (step 7's `Ref #<n>`, `--partial`),
   the PR description's own words on what is left, verbatim; otherwise "nothing">

   How to work:
   - Read the change yourself: `gh pr diff <pr> --repo <owner/repo>`, `gh pr view <pr> --repo <owner/repo>`,
     and the files in the checkout. Run read-only commands (tests, the script's --help) if they settle a
     criterion; change nothing.
   - You are read-only: no edits, no commits, no pushes, no comments on GitHub, no messages.
   - A criterion is "met" only with evidence you saw: file:line, a command and its output, a test name.
   - "gap" needs a concrete gap: what is missing or wrong, where. A doubt without one is "not checked", never
     a gap.
   - "not checked" when you could not check it here (it needs a browser, CI, a person, a running system), with
     what would check it.
   - "deferred" only for a criterion the "left for later" text above names: this PR does not claim it. Say
     where the PR says so. Work this PR does claim is judged like any other.

   Answer with one line per criterion, in the issue's order:
   C<i> · met | gap | not checked | deferred · <evidence or the gap or what would check it or where it is left>
   Then, if any: one line "Could not check: C<i>, …".
   The last line is exactly one of:
   VERDICT: DONE
   VERDICT: NOT DONE
   NOT DONE only for a concrete gap. A criterion that is only "not checked" or "deferred" does not make it
   NOT DONE.
   ```

3. **Record it:** save the subagent's answer as it came to a scratch file, then
   `HGA done-review <owner/repo> <n> --pr <pr> --head <the head SHA you gave it> --file <the file>`. It stores the
   verdict with the reviewed head, the criteria whose status says "not checked", and the round (counted within
   this run and PR) in the issue's evidence record. A head that is no longer the PR's is refused (exit 5): a
   verdict on a commit nobody reviewed never stands. Its last line that starts with "VERDICT" must be exactly one of the two
   verdicts, or it counts as NOT DONE. Recording the same head again is the same round. Only a malformed answer may
   be replaced on the same head; a malformed answer never replaces a well-formed verdict (exit 5, nothing recorded).

## After the verdict

- **DONE:** go on with step 8. Name the "not checked" and "deferred" criteria in the PR's "Review" section and in
  the report.
- **NOT DONE:** a fix round for each concrete gap: step 5's gate, commit, push, step 7's machine check again, and
  the class's local code-review round of the fix (step 8, point 1); with a bot provider (standard, high), the
  bot's round on the new head too — step 8's check needs its clean review of the head. Then start a **new** done
  reviewer on the new head. A verdict for an older head does not count, and a head already judged takes no other
  verdict (`done-review` refuses it, exit 5): a second reviewer is no way past a NOT DONE. Before the fixes, check
  the round limit below.
- **The round limit** (`review.ask_after_rounds`, [review-rounds.md](review-rounds.md)) counts done-review rounds
  together with the review rounds. At the limit, ask the maintainer. They may accept a NOT DONE (their decision,
  never yours), and then record it: `HGA done-review … --accepted-by-maintainer` with the same answer file and the
  `--head` it reviewed. It covers the PR's head at that moment: a later push needs a new done review. That is no
  new round; the record keeps the reviewed head and adds the PR head the
  acceptance covers. The PR and the report then say which gaps were accepted.
- **Low class and quick track:** one done review, no repeat. A NOT DONE still gets one fix round, and the review
  is not repeated: the verdict stands, so step 8 needs the maintainer's acceptance of the fixed head. Ask them,
  naming the gaps, the fix and that no reviewer saw the fixed head; on their yes, record it as above (`--head` the
  reviewed one). **Standard and high:** repeat after each fix round, under the round limit.
