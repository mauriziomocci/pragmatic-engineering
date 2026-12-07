#!/usr/bin/env python3
"""Check a worker's delivery against git, from the coordinator's checkout, before and after its review.

Usage: python3 <this skill's folder>/verify_delivery.py --integration <branch> --branch <branch> --tip <sha>
--worktree <folder> --brief <file> [--reviewed <sha>] [--red <command>]

``--tip`` and ``--reviewed`` are a full object id of 40 or 64 hex digits that is a commit, and nothing else: a branch is
what the worker moves, so ``--reviewed w`` would read the new tip and find nothing unread. ``--integration`` and
``--branch`` are a branch name, read only as the exact ref ``refs/heads/<name>`` (the prefix is optional) with
``git show-ref --verify``, which also refuses a name that is no valid ref (``w~1``, ``..``, ``@{1}``); ``--integration``
may also be a full commit id. A tag, ``refs/<name>``, ``HEAD`` or ``w~1`` is never read in place of a branch: git's own
lookup tries a tag and ``refs/<name>`` before a branch, and the worker can create them. Every git call runs with
``--no-replace-objects``, so ``git replace`` cannot change what a commit contains.

``--tip`` is the tip the worker declared in its report, ``--worktree`` is the worker's worktree and ``--brief`` the
brief the worker was given: its ``OWNED: <glob>`` lines (one or more) name the files the worker may change, matched
with ``fnmatchcase`` on the repository paths, where ``*`` also crosses ``/``.

Every run reads the record of what the worktrees share, ``.pe/shared-state.json`` at the root of the checkout, which
``shared_state.py`` keeps, and compares it with what is there now before each git command that can start a program:
before the worker's status, before each temporary worktree of ``--red`` and the copy of its test files, and before the
merges are read; two comparisons without ``--red``, five with it. Exit 4, which wins over 1 and 3: the shared state
changed, each change with its recorded and its found value, on a line quoted for the shell; it goes to the user,
never to the worker, and ``shared_state.py accept``, given the lines as printed, records what the user accepts.

Exit 1, a refusal, with every reason on standard error: the branch does not point to the declared tip; the worktree's
``.git`` leads to a git folder that is neither this repository's common folder nor a folder directly under its
``worktrees/`` (``git rev-parse --git-common-dir`` and ``--absolute-git-dir``), whose settings nothing compares, refused
without reading its status; the worktree is not clean (``git --no-optional-locks -c core.fsmonitor=false status
--porcelain --untracked-files=all --ignore-submodules=dirty`` prints something; the options keep status from
refreshing and locking the worker's index, from starting the fsmonitor of the worker's configuration, and from running
a status inside each submodule, whose git folder lies in the worker's admin folder and whose configuration nothing
compares, so that uncommitted changes inside a submodule's checkout are not seen here); a file the delivery changed is
outside every ``OWNED:`` line. The files are those of ``git diff --no-renames --name-only <merge base> <tip>``, where
the merge base is that of the integration and the tip, so a delivery the integration has overtaken is judged on its
own changes (without ``--no-renames`` a rename names only its destination, and a file moved in from another worker's
area would pass).

With ``--red``, the command is the project's test command for the worker's tests, split with ``shlex.split`` and run
without a shell, from the root of two temporary worktrees; a path in it is written with ``/`` because a backslash is an
escape. The test files are the files of that diff (``--diff-filter=d``, so none that the delivery deleted) that match a
``TESTS: <glob>`` line of the brief. The command must exit 0 at the delivery tip and non-zero at the integration tip
once only those test files of the tip are copied to it: that is the red the worker saw. A refusal carries the last 20
lines of the command's output, and a refusal for tests that were never red says that a delivery that changes no code
cannot be red here and points to the rule of team-lead. This is the one place where the script writes: it adds the two
temporary worktrees and removes them, and runs ``git worktree prune``, which drops the records of every worktree of the
repository whose ``.git`` file is gone. The command runs the delivery's own code and inherits the environment of the session
that runs the script; the script enforces none of the resources of the brief, so the coordinator sets them in the
command (``env NAME=value <command>``) or in the environment.

Exit 3, a review is needed, only when nothing is refused. The commits above ``--reviewed`` and not in the integration
(``git rev-list <reviewed>..<tip> --not <integration>``, because the integration's own history was read when it was
merged) are the ones to read. Without ``--reviewed`` (it then equals ``--integration``) only a merge whose
``git show --remerge-diff`` is not empty counts, that is, a merge whose conflict resolution nobody has read. With
``--reviewed`` every commit counts, listed by sha, except a merge with an empty remerge diff; and the tip must descend
from the reviewed tip (``git merge-base --is-ancestor``), or the branch was moved below or away from what the reviewer
read, which is exit 3 with that reason.

Exit 2, a usage error: no record (``shared_state.py start`` begins a new run; in a run, stop and go to the user), a
missing or unknown argument, a brief with no ``OWNED:`` line, a value that is neither a
commit id nor a branch of the repository, a ``--red`` command that is empty, has an unbalanced quote or cannot start,
a folder or a file that is not there, a git command that fails. Exit 0: accepted.

What it does not do: read the numbers of the worker's suite, or check that the integration tip is an ancestor of
the delivery; the reviewer and ``git merge --ff-only`` do that. Every ``git show`` and ``git diff`` here carries the
fixed options the reviewer's own reads carry, so a driver or a conversion filter in the user's configuration cannot
hide a change.
"""
import argparse
import fnmatch
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
# Below, the imports come after the path to lib/: the plugin's shared code, found from this file, which shared_state,
# in this file's folder, imports too.
import shared_state  # noqa: E402
from pe_git import HEADS, OBJECT_ID, GitError, git, output_lines, run_git  # noqa: E402
from pe_worktree import WorktreeError, temporary_worktree  # noqa: E402
from shared_state import RecordError  # noqa: E402

READ_FLAGS = ("--no-color", "--no-ext-diff", "--no-textconv", "--no-relative", "--ignore-submodules=none")
OUTPUT_LINES = 20
# Tests copied onto the integration tip pass there when the code they cover is already on it, so a delivery that
# changes no code is never red here. Every delivery also ticks its task file, which the script cannot tell from code:
# the pointer carries its condition and the coordinator, who knows the package, applies it.
NEVER_RED = (
    "the test command passes on the integration tip with the delivery's test files: they were never red; if the "
    "delivery changes no code, the code its tests cover is already there: check it without --red and prove its red "
    "by mutations, as team-lead says"
)


class UsageError(Exception):
    """The call is wrong: nothing was checked. A git command that fails raises ``GitError``, with the same exit."""


class SharedStateChanged(Exception):
    """What the worktrees share changed since the record: the run stops before git can start a program."""

    def __init__(self, changes: Sequence[shared_state.Difference]):
        super().__init__("%d change(s)" % len(changes))
        self.changes = changes


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # argparse would exit 2 itself, without the script's prefix
        raise UsageError(message)


@dataclass(frozen=True)
class Request:
    integration: str
    branch: str
    branch_tip: str
    tip: str
    worktree: str
    owned: Tuple[str, ...]
    tests: Tuple[str, ...]
    reviewed: str
    after_review: bool
    red: Optional[Tuple[str, ...]]
    record: shared_state.Record


def branch_head(option: str, value: str) -> str:
    """The commit that the branch ``value`` points to. A value is only ever read as ``refs/heads/<name>`` (the prefix is
    optional) and looked up as that exact ref with ``git show-ref --verify``, which refuses a name that is no valid ref
    (``w~1``, ``..``, ``@{1}``): git's own lookup of a bare name tries a tag, or ``refs/<name>``, before a branch, and
    a worker can create both."""
    ref = HEADS + (value[len(HEADS):] if value.startswith(HEADS) else value)
    found = run_git("show-ref", "--verify", "--hash", ref)
    if found.returncode != 0:
        raise UsageError("%s %r is not a branch of this repository" % (option, value))
    return found.stdout.strip()


def commit_id(option: str, value: str) -> str:
    """A full object id (40 or 64 hex digits) that is a commit of the repository; nothing else reaches git. The tip the
    worker declares and the tip the reviewer read are pinned this way: a branch is what the worker moves."""
    found = run_git("rev-parse", "--verify", "--quiet", value + "^{commit}") if OBJECT_ID.fullmatch(value) else None
    if found is None or found.returncode != 0:
        raise UsageError("%s %r is not a full commit id (40 or 64 hex digits) of a commit of this repository"
                         % (option, value))
    return found.stdout.strip()


def commit_of(option: str, value: str) -> str:
    """A full commit id, or else a branch name."""
    return commit_id(option, value) if OBJECT_ID.fullmatch(value) else branch_head(option, value)


def brief_globs(lines: Sequence[str], key: str) -> Tuple[str, ...]:
    globs = (line[len(key):].strip() for line in lines if line.startswith(key))
    return tuple(glob for glob in globs if glob)


def read_brief(brief: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """The ``OWNED:`` and the ``TESTS:`` globs of the brief."""
    try:
        lines = Path(brief).read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise UsageError("the brief cannot be read: %s" % error) from error
    owned = brief_globs(lines, "OWNED:")
    if not owned:
        raise UsageError("the brief has no `OWNED:` line")
    return owned, brief_globs(lines, "TESTS:")


def split_command(command: str) -> Tuple[str, ...]:
    """The test command as the argument list that runs, without a shell: quotes group words, a backslash escapes."""
    try:
        words = tuple(shlex.split(command))
    except ValueError as error:
        raise UsageError("--red %r cannot be read as a command: %s" % (command, error)) from error
    if not words:
        raise UsageError("--red is empty")
    return words


def parse(argv: Sequence[str]) -> Request:
    parser = _Parser(prog="verify_delivery", add_help=False)
    for option in ("integration", "branch", "tip", "worktree", "brief"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--reviewed")
    parser.add_argument("--red")
    args = parser.parse_args(argv)
    if not Path(args.worktree).is_dir():
        raise UsageError("--worktree %r is not a folder" % args.worktree)
    integration = commit_of("--integration", args.integration)
    reviewed = commit_id("--reviewed", args.reviewed) if args.reviewed is not None else integration
    owned, tests = read_brief(args.brief)
    if args.red is not None and not tests:
        raise UsageError("--red needs a `TESTS:` line in the brief")
    return Request(integration, args.branch, branch_head("--branch", args.branch), commit_id("--tip", args.tip),
                   args.worktree, owned, tests, reviewed,
                   args.reviewed is not None, None if args.red is None else split_command(args.red),
                   shared_state.load(shared_state.record_path()))


def own_changes(request: Request, *options: str) -> List[str]:
    """The files the delivery changed since it left the integration: the diff from their merge base to the tip, so a
    delivery that the integration has overtaken is not blamed for another worker's files. ``-z`` keeps a path with a
    space or a non-ASCII letter as it is, instead of git's quoted form."""
    base = git("merge-base", request.integration, request.tip).strip()
    out = git("diff", *READ_FLAGS, "--no-renames", "--name-only", "-z", *options, base, request.tip)
    return [path for path in out.split("\0") if path]


def matches(path: str, globs: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, glob) for glob in globs)


def branch_problems(request: Request) -> List[str]:
    if request.branch_tip == request.tip:
        return []
    return ["branch %s points to %s, not to the declared tip %s" % (request.branch, request.branch_tip, request.tip)]


def check_shared_state(request: Request) -> None:
    """Before a git command that can start a program: one that a worker set up would otherwise run here."""
    changes = shared_state.differences(request.record, shared_state.observe(request.record))
    if changes:
        raise SharedStateChanged(changes)


def foreign_git_folder(worktree: str) -> Optional[str]:
    """The git folder that the worktree's ``.git`` leads to, unless it is this repository's common folder or one
    directly under its ``worktrees/``: the status would read, and run, that folder's settings, which nothing
    compares. A path that git prints over more lines than one, a newline in a folder name, is never ours."""
    own = os.path.realpath(shared_state.common_dir())
    found = git("-C", worktree, "rev-parse", "--path-format=absolute", "--git-common-dir", "--absolute-git-dir")
    paths = [os.path.realpath(path) for path in output_lines(found)]
    if len(paths) != 2:
        return found.strip()
    common, folder = paths
    ours = common == own and (folder == own or os.path.dirname(folder) == os.path.join(own, "worktrees"))
    return None if ours else folder


def worktree_problems(request: Request) -> List[str]:
    check_shared_state(request)
    elsewhere = foreign_git_folder(request.worktree)
    if elsewhere:
        return ["the worktree's .git leads to %r, which is neither this repository's git folder nor one under its "
                "worktrees/" % elsewhere]
    dirty = git("--no-optional-locks", "-c", "core.fsmonitor=false", "-C", request.worktree, "status", "--porcelain",
                "--untracked-files=all", "--ignore-submodules=dirty")
    return ["the worktree is not clean:\n%s" % dirty.rstrip()] if dirty.strip() else []


def area_problems(request: Request) -> List[str]:
    outside = [path for path in own_changes(request) if not matches(path, request.owned)]
    return ["%d file(s) outside the OWNED lines of the brief: %s" % (len(outside), ", ".join(outside))] if outside else []


def run_test_command(request: Request, revision: str, test_files: Sequence[str]) -> subprocess.CompletedProcess:
    """The test command in a temporary worktree of ``revision``, after the delivery's own ``test_files`` are copied
    into it; its output is kept, standard error merged into standard output."""
    try:
        check_shared_state(request)  # worktree add runs post-checkout
        with temporary_worktree(revision, "verify-delivery-") as folder:
            if test_files:
                check_shared_state(request)  # checkout runs post-checkout, which a worker at work may have written
                git("-C", folder, "checkout", request.tip, "--", *test_files)
            return subprocess.run(request.red, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace")
    except WorktreeError as error:
        raise UsageError(str(error)) from error
    except OSError as error:  # a program that is not there
        raise UsageError("the test command cannot start: %s" % error) from error


def with_output_tail(reason: str, proc: subprocess.CompletedProcess) -> str:
    """The reason goes to the worker, and a reason without the test that failed names nothing to fix."""
    tail = "\n".join(proc.stdout.splitlines()[-OUTPUT_LINES:])
    return "%s; the last %d lines of its output:\n%s" % (reason, OUTPUT_LINES, tail) if tail else reason


def red_problems(request: Request) -> List[str]:
    if request.red is None:
        return []
    test_files = [path for path in own_changes(request, "--diff-filter=d") if matches(path, request.tests)]
    if not test_files:
        return ["no changed test file matches a `TESTS:` line of the brief"]
    problems = []
    on_base = run_test_command(request, request.integration, test_files)
    if on_base.returncode == 0:
        problems.append(with_output_tail(NEVER_RED, on_base))
    at_tip = run_test_command(request, request.tip, ())
    if at_tip.returncode != 0:
        problems.append(with_output_tail("the test command fails at the delivery tip", at_tip))
    return problems


def refusals(request: Request) -> List[str]:
    return branch_problems(request) + worktree_problems(request) + area_problems(request) + red_problems(request)


def unread_commits(request: Request) -> List[str]:
    """What the reviewer has not read: above the reviewed tip and not in the integration (the integration's own history
    was read when it was merged), every commit after a review, and before one only a merge whose resolution kept or
    dropped something, that is, whose remerge diff is not empty."""
    above = ("%s..%s" % (request.reviewed, request.tip), "--not", request.integration)
    merges = set(git("rev-list", "--merges", *above).split())

    def unread(sha: str) -> bool:
        if sha not in merges:
            return request.after_review
        return bool(git("show", "--format=", *READ_FLAGS, "--remerge-diff", sha).strip())

    return [sha for sha in git("rev-list", *above).split() if unread(sha)]


def review_reasons(request: Request) -> List[str]:
    """After a review the tip must descend from the tip the reviewer read: a branch moved below it, or away from it,
    would otherwise show nothing above the reviewed tip."""
    descends = run_git("merge-base", "--is-ancestor", request.reviewed, request.tip).returncode == 0
    if request.after_review and not descends:
        return ["the tip %s does not descend from the reviewed tip %s" % (request.tip, request.reviewed)]
    return ["%s is not read by the reviewer" % sha for sha in unread_commits(request)]


def main(argv: Sequence[str]) -> int:
    try:
        request = parse(argv)
        problems = refusals(request)
        check_shared_state(request)  # before a refusal too, for what the test ran; and --remerge-diff runs drivers
        if problems:
            for problem in problems:
                print("verify_delivery: refused: %s" % problem, file=sys.stderr)
            return 1
        reasons = review_reasons(request)
    except SharedStateChanged as changed:
        for change in changed.changes:  # quoted for the shell: names come from whoever wrote the shared state
            print(shlex.quote(change.line()), file=sys.stderr)
        print("verify_delivery: each change above, with its recorded and its found value: it goes to the user, "
              "never to the worker; `shared_state.py accept` records what the user accepts", file=sys.stderr)
        return 4
    except (UsageError, RecordError, GitError) as error:
        print("verify_delivery: %s" % error, file=sys.stderr)
        return 2
    if reasons:
        for reason in reasons:
            print("verify_delivery: review needed: %s" % reason, file=sys.stderr)
        return 3
    print("verify_delivery: accepted %s" % request.tip)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
