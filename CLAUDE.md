# CLAUDE.md — Bootstrap (Os engineering repo)

This file is a **pointer, not a contract**. It binds you to this worktree and
tells you where the real rules live. It carries no policy of its own — never
copy contract content into it.

## Executor binding

- **Worktree root:** the directory containing this file. All engineering work
  happens here; do not read or write another lane's worktree.
- **Package root** = this root; imports are `os_organism.<subpackage>`.

## Canonical executor contract — READ IT FIRST

    <GEPETTO_PM_HOME>\master.md §3

Read §3 at the start of every executor session together with the current WO.
Read §6 only when required by the WO's declared evidence or gates.
Do not bootstrap-read BL concepts, backlog, prior WOs, mailbox, or history.

## PM truth

GEPETTO_PM_HOME is machine-local and not recorded in this repo. The current WO
names it, and so does the untracked workspace pointer in the parent folder of
this worktree (`..\CLAUDE.md`).

Governing documents (master.md, the backlog, concepts, architecture,
contracts) live there and are **not** tracked in this repo. Never derive a PM
path as `<engineering-root>\workspace`.

## Live git is forbidden

You never run a Git command that mutates state. Whether it does is judged by
its effect, not by a verb list: `master.md` §2.10. Emit ready-to-run commands;
the operator executes them.

Only exception: commit authority explicitly granted by the WO in a section
`GIT AUTHORITY IN THIS WO` (`master.md` §2.10): `git add` of your own
in-scope changes and `git commit` on the lane branch. Nothing else.
