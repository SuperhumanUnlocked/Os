# CLAUDE.md — Bootstrap (Gepetto OS engineering repo)

This file is a **pointer, not a contract**. It binds you to this worktree and
tells you where the real rules live. It carries no policy of its own — never
copy contract content into it.

## Executor binding

- **Worktree root:** the directory containing this file. All engineering work
  happens here; do not read or write another lane's worktree.
- **Package root** = this root; imports are `Gepetto.<subpackage>`.

## Canonical contract — READ IT FIRST

    D:\Gepetto_PM\Contracts\CLAUDE.md

Read it at the start of every session, before any other file. It is the single
source for operating authority, validation gates, commit rules, and conventions.
If this bootstrap and the canonical contract ever disagree, the canonical
contract wins — report the conflict, do not resolve it yourself.

## PM truth

    GEPETTO_PM_HOME=D:\Gepetto_PM

Governing documents (master.md, BacklogMaster.md, concepts, architecture,
contracts) live there and are **not** tracked in this repo. Never derive a PM
path as `<engineering-root>\workspace`.

## Live git is forbidden

You never run git commands that mutate state (commit, push, merge, rebase,
branch, reset, rm). Emit ready-to-run commands; the operator executes them.
