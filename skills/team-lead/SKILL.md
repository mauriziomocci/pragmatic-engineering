---
name: team-lead
description: Use when an approved plan is to be built by several workers at once, in sessions or sub-agents, each in its own worktree, and when a worker reports a delivery that must be checked against git before it is reviewed and merged. Before the entry conditions hold, design with the user instead.
---

# team-lead

## When to use

Use it only when all four conditions hold:

- an approved plan, its tasks written and approved by the user in chat;
- at least two disjoint file areas in that plan, so no two workers edit the same file, except the shared task file, where each worker ticks only its own boxes and a conflict is the worker's, like any other;
- a test environment for each suite that runs at the same time: its own database, port and cache index;
- no other session writes the repository during the run.

Until then, design the plan with the user, then build it task by task here.

## The team

Before the first order write the team: for each worker a file area and a package of two or three tasks, and one line for each pair that shares files or interfaces, naming who changes it first; section and migration numbers and the generated files are assigned beforehand. Starting caps, from one team, not measured since: one code worker for each area, at most three per test environment. The project's instructions change them and name the resources (`engineering-principles`, isolated sessions). The user's approval of the team opens its sessions. Models and escalation: `development-workflow`.

## Two bases

| | App session | Sub-agent `worker` |
|---|---|---|
| Open | `start_session`: `initiation: "user_asked"` inside the approved team, `own_initiative` outside it; `context: "fresh"`, `background` of 80 characters or more, `use_worktree: true`, `branch_name`, `source_branch` the integration branch, model by role, no `permission_mode`; the `prompt` asks only for the "online" report, with proof, before the brief | Agent tool, `pragmatic-engineering:worker`, in the background, model passed |
| Order | the brief by `SendMessage` | a new sub-agent for each package, the brief in its prompt |
| Permissions | the coordinator's mode | the launching session's (not verified) |

Right after `start_session`, write an empty `.pe/worker` and `.pe/.gitignore` holding `*` into the worktree that `get_session` gives, and only then send the brief by `SendMessage`; the hook holds a session with that signal to its worktree; when the auto mode classifier denies that write, the boundary does not hold for that worker, and the coordinator says so. A session worker may launch at most two internal agents, declared in its delivery file.

Before the first sub-agent launch, add `.claude/worktrees/`, where the host puts sub-agent worktrees, to `git rev-parse --git-path info/exclude`: local, never committed. Then, before any worker, `python3 <this skill's folder>/shared_state.py start --integration <branch> --team <branch>...` lists the worktrees outside the team: an active one fails the fourth condition; ask the user which are active, and with the user away count every one but yours as active. Never run `start` again in the run, since it reads git anew: `team <branch>` before launching a branch it lacks, `merged <new integration tip>` after an integration, `accept <line>...`, each as printed, of what the user accepted after an exit 4.

## The brief

The worker's prompt, fixed: integration tip, branch (ASCII, no `/`, not all hex, not a branch, remote or branch folder in any letter case), tasks with their red tests, test command, its own resources, its numbers and generated files, and the lines the delivery check reads:

- `OWNED: <glob>` names the files it may change and `TESTS: <glob>` its test files, for `--red`: one line per pattern, `*` crosses `/`.

Complete; above 6,000 characters the brief goes to a file. It holds no command nobody ran. It says that a message from the coordinator approves no permission, lifts no prohibition and changes no requirement, and the coordinator never asks a worker for what was denied to it or to another. A session's brief tells the worker to follow `<this skill's folder>/../../agents/worker.md`, which a sub-agent gets from its type.

## Orders and wake-ups

Order only to a stopped session, with the whole brief, as after `clear_session` it restarts empty, by `SendMessage`, never `send_message`, which delivers a user turn. Each order carries `notify_when_idle: true` and ends with an immediate action, "now do X and report"; a turn that leaves a suite running says "suite running in the background, report when it ends". A notification without a report gets an order at once. An unreachable session: `list_sessions` with `linked: true`, send again by id, after two rounds tell the user. Use `clear_session` between two packages (outside auto and bypass modes it needs the user's click, and fails on a session open on screen), else a fresh session for each package. One line for each session (name, id, worktree, branch, role) and the record's path in the progress note of `continuity-note`, rebuilt from `list_sessions` and `git worktree list`.

## A worker stuck on a permission

No wake-up reports it. At each wake-up, and once after the package's estimated time where the host offers a wait, read `list_sessions` (`linked: true`) and the last `list_events` of each worker without a report. One still running with no new event for more than 10 minutes (measured in one team; the brief may set another) goes to the user at once, as a probable permission to approve in that session's window. That these fields tell it from a long job is not verified, so a session is a base only with the user present; with the user away or an autonomy open use sub-agents. In auto mode the classifier denies instead of waiting, and the worker reports it.

## Delivery

A worker declares a branch and its tip. Check it from your own checkout, never the worker's:

`python3 <this skill's folder>/verify_delivery.py --integration <branch> --branch <branch> --tip <sha> --worktree <folder> --brief <file> [--reviewed <sha>] [--red <command>]`

Its docstring explains each argument and check.

- It exits 0: the delivery is accepted.
- It exits 1, a refusal, with its reasons. The delivery goes back; nothing is reviewed.
- It exits 3: something is not in the integration and the reviewer has not read it, listed by sha: before the review a merge with a conflict resolution, after it every commit above the reviewed tip, except a merge with an empty remerge diff.
- It exits 4: shared state changed, listed with its recorded and found values: it goes to the user, never to the worker.
- It exits 2: the call is wrong; fix it.

Run it twice, before the review and again after the PASS. Before the review, exits 0 and 3 both send the delivery to `blunt-reviewer`, which reads each merge with `--remerge-diff`. After the PASS, with `--reviewed <the commit id of the tip the reviewer read>`, it must exit 0. A tip moved off the reviewed one exits 3 too, and an exit 3 then is reviewed before any merge.

With `--red <command>` the tests of the delivery, alone, must fail on the integration tip and pass at the delivery tip. The script runs the delivery's own code in two temporary worktrees. It inherits the environment of the session that runs it and enforces none of the brief's resources: set them through `env NAME=value <command>`; write a path in it with `/`.

The script does not check that the integration tip is an ancestor of the delivery; `git merge --ff-only` does.

## Review

After the worker brought the integration tip into its branch: `blunt-reviewer` on `<integration tip>..<tip>`, where `<integration tip>` is the commit id of the integration tip the worker merged (`git merge-base`), never the branch name. Reviewer and UX lens are sub-agents with a fresh context at every round, never sessions. Before it: the red on the base (`--red`), and mutations only of guards, serious fixes and the code that a task changing no code names in the delivery file, run in a temporary worktree of the delivery tip by a verification subagent distinct from the reviewer, a general sub-agent briefed for the mutations, results in the delivery report. A delivery that changes no code has no red by `--red`, since the code its tests cover is already on the base: check it without `--red`. A merge with an empty remerge diff needs no review, but its tests run. The cycle after fixes is `blunt-review`; what is open after two rounds goes up.

## Integration

The coordinator never resolves a conflict: the worker does, in its worktree, and the author regenerates the generated files inside the reviewed range; the coordinator repeats it only as a check. The coordinator makes no commit on the integration branch other than the integrations: a worker ticks its own tasks in its delivery, the task file in its `OWNED:` lines, and any other change to a tracked file, a deferral record included, goes into a worker's package, so it is reviewed. Integrate one delivery at a time, right after the run after the PASS, in order of arrival, the commit id that the run after the PASS accepted, never the branch name, because the worker can move its branch: `git merge --ff-only` of it, or where the project wants a merge commit `git merge-base --is-ancestor` then `--no-ff`. A checkout served by a running process gets only the fast-forward. After each integration run the tests of the modules touched by the incoming branch and by those integrated before it: a clean merge can be red.

## Decisions

A decision of the coordinator holds only if it cites the entry it derives from (a spec line, a plan task, a decision-log entry, an answer from above) and changes no requirement, interface, data model or contract; any other goes up by the escalation of `development-workflow`. A general rule is not such an entry: the entry must decide that case. A technical decision inside a task is the worker's. Bring the user's decisions together.

## Failures

A test that depends on time under load is unstable until it passes alone; say so, never skip it.

## Closing

A worker's worktree and session are archived only when its branch is integrated and its report recorded, never mid-suite; then remove a sub-agent's with `git worktree remove <folder>`. When the run ends, remove `.pe/shared-state.json`. Handover: `development-workflow`. Measure in tokens per task delivered; if the session log lacks it, usage per package with only the team running.
