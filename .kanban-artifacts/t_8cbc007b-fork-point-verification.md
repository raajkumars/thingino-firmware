# Fork point verification: t_40faee96 worktree vs ux/wire-account-ota-storage

Task: t_8cbc007b
Verdict: MISMATCH

## Evidence (all read-only; no files modified/staged/committed/checked out anywhere)

- `git worktree list` identifies task t_40faee96's worktree as
  `/Users/raajkumars/qwickwatch-poc/workspace/qwickwatch-edge-os-fw/qwickwatch-edge-os/.worktrees/t_40faee96`,
  branch `fix/arebi-hopeway-hevc-vlc`, tip `bcd76a57c36e7ed4dad823ad6d609f59b2c25866`.

- `git rev-parse ux/wire-account-ota-storage` = `14beed68ca329ee6110a35188913ef4c8fad88fc`.

- `git merge-base fix/arebi-hopeway-hevc-vlc ux/wire-account-ota-storage` = `14beed68ca329ee6110a35188913ef4c8fad88fc`
  (numerically equal to the branch tip above).

- However, `git log -1 --format='%H parent=%P' fix/arebi-hopeway-hevc-vlc` shows the branch tip's
  **sole parent** is `d8c879ba21baab76c611402a865fc2b069eebcb8`
  ("webui: integrate all 7 QwickWatch portal panels into mockup-portal-rebuild"), NOT
  `14beed68c`.

- `git log --oneline ux/wire-account-ota-storage..d8c879ba21baab76c611402a865fc2b069eebcb8`
  shows 7 intervening commits between the two, including merges of
  `ux/wire-all-panels` (which itself merges `ux/wire-account-ota-storage` at `71a24f418`),
  `ux/t_6fad7a8b-wire-network-notify`, a tool-upgrade.cgi packaging fix, and the final
  7-panel integration commit (`d8c879ba2`).

## Conclusion

`fix/arebi-hopeway-hevc-vlc` was forked from `d8c879ba2` (a downstream integration commit
on `ux/mockup-portal-rebuild` / `wt/t_8cbc007b` that already has `ux/wire-account-ota-storage`
merged in among three other panel branches) — not directly from
`ux/wire-account-ota-storage`'s own head. `git merge-base` returning that branch's tip is a
mathematical artifact of it being a fully-merged ancestor several steps upstream, not evidence
of a direct fork. Per the task's own acceptance wording ("forked exactly at the head of that
branch, with no other intervening commits diverging"), this is a **MISMATCH**, confirmed with
direct parent-commit evidence and independently reproduced by multiple prior passes recorded in
this card's comment thread (qwickwatch-dev 2026-12-02 10:15, momo re-verification, momo-lead
re-verification).

No files in the repository were modified, staged, or checked out during this verification.
