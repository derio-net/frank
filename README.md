# fr's records for this repository

fr keeps its specs, plans, journals, run state and acceptance rows on this branch, not on
the product's branches. Do not edit these files by hand: change them with the `fr`
commands below, from a checkout of the product repository.

## Layout

- `features/`: one directory for each piece of work, grouped by the month
  in which fr first wrote for it: `features/<YYYY-MM>/<name>/`. The name comes from the
  git branch of the work. Nobody makes these directories by hand.
  - `feature.yaml`: which git branch the work is on, and the commits fr has seen
    on it.
  - `spec.md`: what the work is meant to do, with its test plan. Beside it are its
    journal and its acceptance rows.
  - `plans/`: how the work is split into phases. One folder for each plan.
  - `runs/`: the state of each run of fr on this work, its step records and its usage.
  - `debug/`: notes of a debugging session.
  - `evidence/`: files that show a result, such as a log or a screenshot.
  - `after-merge/`: what fr records after the branch has merged. Everything else in
    the directory is then frozen, so this folder is the only place that still changes.
- `epics/`: epics, which are larger goals made of several pieces of
  work, with their journals. They are shared by all features. An epic changes here
  until it closes.
- `repo/`: what belongs to no single feature, such as audits, brainstorms and
  the acceptance rows that have no feature of their own.

You never need to browse this tree to learn the state of the work. Ask `fr`.
`fr status` lists the open features first, ordered by month and name.
`fr spec status <spec file>` shows the state of one feature: its spec and its plans.
`fr debt` lists what the repository still owes.
`fr spec show <feature>` prints where one feature's spec is.

## What "done" means here

- A feature is done when its `features/<feature>/after-merge/merged.yaml` holds a record
  with `closeout: true`. fr writes that record when it closes the feature out. fr does
  not validate or migrate a done feature's files again: they are history.
- An epic is done when `epics/closed.yaml` holds a record for it. Run
  `fr epic close <slug>` to add that record.

## Commands that show the state

- `fr status`: every plan with its phases, so you see which features are unfinished and
  how far along each one is.
- `fr run status <run-id>`: where one run of a feature is, step by step.
- `fr epic status <slug>`: an epic's sub-features, which are delivered and which are
  ready to start.
- `fr acceptance status`: the acceptance rows that are still owed.
- `fr debt`: everything the repository still owes in one report: open rows, plans to
  archive and owed work.
