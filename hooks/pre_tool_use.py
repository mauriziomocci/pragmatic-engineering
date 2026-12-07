#!/usr/bin/env python3
"""PreToolUse hook of the pragmatic-engineering plugin: blunt-reviewer's closed interface and the worker's worktree.

1. It denies an Agent call to pragmatic-engineering:blunt-reviewer whose
   prompt is not exactly one line of the agent's closed grammar
   (agents/blunt-reviewer.md, "The prompt you accept"), so whoever launches
   the reviewer cannot steer it through the prompt; the reason quotes the
   grammar, so the main session can relaunch with the right line.
2. Inside that agent (agent_type), it denies every Bash command that is not
   one of the git read forms of "How you read", written exactly as there,
   and every Write outside <toplevel>/.pe/, both paths compared after
   os.path.realpath so that a committed .pe symlink cannot lead out.
   --remerge-diff redoes each merge, so a merge driver defined in a git
   configuration (merge.<name>.driver) runs during that read.
3. It denies a Write, Edit or NotebookEdit of pragmatic-engineering:worker
   (agent_type) whose path lies outside <toplevel> of the call's cwd, the
   worker's own worktree, both paths compared after os.path.realpath; with
   no <toplevel> it denies them all. It denies them too on a path with a .git
   among its names below <toplevel> (_has_git_entry), compared after
   os.path.realpath without an NTFS stream after a colon, trailing dots and
   spaces, and the letter case, because a .git tells git where the repository
   of its folder is: NTFS opens .git::$DATA as .git, Windows opens .git. as
   .git, and a case-insensitive filesystem opens .GIT as .git. The same file
   calls of any other session or agent are held the same way when that
   <toplevel> carries the signal .pe/worker, its .pe is a real folder and not
   a symlink, and git tracks nothing under .pe in any letter case: the
   coordinator writes the signal into the worktree of a worker session, so the
   agents such a session launches there are held too, while a repository that
   tracks any file under .pe, or a .pe symlink, never holds a session.
   The worker agent pays one git subprocess to find <toplevel>, and a call
   that finds .pe/worker in its cwd or a folder above it pays two, the root
   and whether git tracks anything under .pe; a lone cd, chdir or pushd of a
   worker, and a git command of a worker with -C, each pays one more, the root
   of the folder it names, and a git switch of a worker one more, the list of
   refs; neither cost is measured in the hook.
   Any other call of these tools looks only for .pe/worker, without git, so a
   setup whose <toplevel> is not one of those folders (core.worktree,
   GIT_WORK_TREE) is never held.
4. For the same calls it reads each statement of a Bash command with
   read_statements of lib/pe_guard/filters.py, which accepts only a small
   grammar that it reads for sure and raises UnreadableCommand on anything
   else; the hook then denies the command with the reader's advice, because
   a check by command word would let through whatever its reader misreads.
   Every path is read from the call's cwd, so it denies a cd, chdir, pushd or
   popd (_FOLDER_CHECKS) in a command with any other statement (one made only
   of redirections is none): it would move the shell away from cwd for the
   statements after it, while the shell keeps the new folder for the next call,
   which is read from there. Alone, it denies a cd, chdir or pushd to anything
   but one folder at or below <toplevel>, with no leading ~ or glob, not -, +N
   or -N, and whose own repository root is <toplevel>, because the hold of the
   next call is found from it; and a popd with any word. It denies rm, rmdir,
   unlink and find -delete, whose start paths include the word after each -f,
   on a path that is not below <toplevel>, that names a .git as the file calls
   above do, because a worktree nested in the main checkout without its .git
   has the main checkout as <toplevel>, or that the shell would still expand
   (a leading ~, a glob), and a find -delete with -files0-from; a git command
   with a glob in any word, which the shell could turn into another subcommand
   or option; a git command with any option before its subcommand but one -C
   followed by one folder that cd may name (_worktree_folder), whose own
   repository root is <toplevel>, because git gives some options
   the next word as their value (--shallow-file, --namespace), so a reader that
   does not know each one would read another subcommand than git runs, or with
   a variable that env NAME=value sets for it, which points git elsewhere as
   GIT_DIR does; and every git command outside the forms of _WORKER_GIT_FORMS,
   with a reason that lists them. A commit in those forms is a full commit id
   (OBJECT_ID of lib/pe_git.py), and a new branch is printable ASCII without a
   space or / and is not four or more hexadecimal digits. git switch is also
   denied when its branch, folded as a disk that ignores letter case and
   Unicode normalization folds it (_folded), is the name, or the first folder,
   of a branch or of a remote, or when a ref bears its commit as a name, both
   read with one git for-each-ref (_switch_is_ambiguous), and when git gives no
   list: on such a disk a new Main beside a packed main is what every checkout
   then reads as main, and git switch looks its start point up as a ref before
   it reads a commit, while git merge reads the object. The forms hold the
   words only: what a permitted form, or a way past them, changes in what the
   worktrees share is seen afterwards by the delivery check of
   skills/team-lead/shared_state.py, and only for what it compares. The
   operands are read as getopt reads them: the options end at -- or at the
   first word that is not one, and
   every word after is an operand. The reader refuses eval, trap, mapfile and
   readarray, which run their words as shell text, and reads the command after
   env's NAME=value words as any other. Any other command word gets no
   decision: the READMEs list under "Known limits" what stays open.
   lib/pe_guard is imported only for a worker's command, so a broken module
   fails no other call.

The reviewer's checks match closed shapes only: anything a pattern does not
describe is denied, so a gap in a pattern can only make the reviewer stricter.
Every other call, of the main session or of any other agent, gets no decision
and goes through the normal permission flow.

Exit 2 denies, with the reason on stderr, as tools/dev_guard.py does; exit 0
with no output is no decision. A malformed input is no decision. A failure
after the input is read denies when the call concerns the reviewer, comes
from the worker agent or finds the worker signal at or above its cwd, as a
worker session's call does, or when that search fails (_failure_denies); it
is no decision otherwise, so a bug here can never block another tool. A
crash under a tracked .pe/worker, which holds no session, is denied too.
Git's silence and a crash get different answers on purpose. When git gives
no answer on a call under the signal (no git, a hang past GIT_TIMEOUT, an
error of rev-parse or ls-files), the hook cannot tell a worker session from
a repository that commits .pe/worker, whose sessions it must not hold, so it
holds nothing; that worker session is then declared only. A crash ends a
check already running on a call that found the signal, and denying it costs
that call alone. The hook is registered with "onFailure": "continue": a hook
that cannot start or times out lets the call through, and the limits of the
reviewer and of the worker are then declared only.
"""
import importlib
import itertools
import json
import os
import posixpath
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

if TYPE_CHECKING:  # the reader is imported only for a worker's command, see _shell_reader
    from pe_guard.filters import ShellStatement

REVIEWER = "pragmatic-engineering:blunt-reviewer"
WORKER = "pragmatic-engineering:worker"
PE_FOLDER = ".pe"
WORKER_SIGNAL = PE_FOLDER + "/worker"
GRAMMAR = "<base>..<tip> [round=1|2] [full=<path>,...]"
# A sha, HEAD, HEAD~n or a branch name: it starts with a letter or digit, so git never reads it as an option,
# and a dot is always followed by a name character, so ".." and "..." cannot hide inside it.
_REVISION = r"[A-Za-z0-9](?:\.?[A-Za-z0-9/_-])*(?:~[0-9]+)?"
# A repository-relative path: segments joined by "/", none empty, "." or "..", so it cannot be absolute or climb out.
_SEGMENT = r"(?!\.\.?(?![A-Za-z0-9._+-]))[A-Za-z0-9._+-]+"
_PATH = r"%s(?:/%s)*" % (_SEGMENT, _SEGMENT)
_RANGE = r"%s\.\.%s" % (_REVISION, _REVISION)
_PROMPT = re.compile(r"%s(?: round=[12])?(?: full=%s(?:,%s)*)?" % (_RANGE, _PATH, _PATH))
# The read-only git commands of agents/blunt-reviewer.md, one per call: no pipe, redirect or other shell syntax fits.
_PATCH_FLAGS = "--no-color --no-ext-diff --no-textconv --no-relative --ignore-submodules=none"
_READ_FORMS = re.compile("(?:%s)" % "|".join((
    r"git rev-parse --show-toplevel",
    r'git rev-parse --verify "%s\^\{commit\}"' % _REVISION,
    r"git merge-base --is-ancestor %s %s" % (_REVISION, _REVISION),
    r"git log --no-color --oneline(?: --merges)? %s" % _RANGE,
    r"git show %s(?: --stat --patch)? %s(?: -- %s)?" % (_PATCH_FLAGS, _REVISION, _PATH),
    r"git show %s --remerge-diff %s(?: -- %s)?" % (_PATCH_FLAGS, _REVISION, _PATH),
    r"git diff %s %s(?: -- %s)?" % (_PATCH_FLAGS, _RANGE, _PATH),
    r"git show %s %s:%s" % (_PATCH_FLAGS, _REVISION, _PATH),
)))
_PROMPT_REASON = (
    "blunt-reviewer accepts exactly one line in its closed grammar, `%s`, and nothing else: revisions are shas, HEAD, "
    "HEAD~n or branch names (letters, digits, / . _ -), and full= takes repository-relative paths separated by "
    "commas, without spaces; relaunch it with only that line" % GRAMMAR
)
_COMMAND_REASON = (
    "blunt-reviewer runs only the read-only git commands of its definition (agents/blunt-reviewer.md, \"How you "
    "read\"), written exactly as there, one per call, with no pipe, redirect or other shell syntax"
)
_WRITE_REASON = "blunt-reviewer writes only under .pe/ at the repository root (git rev-parse --show-toplevel)"
_WORKER_WRITE_REASON = (
    "a worker writes only paths that resolve below the root of its own worktree, the repository root of its working "
    "directory (git rev-parse --show-toplevel), with every symlink resolved; any other file is not the worker's: name "
    "it in the delivery file instead"
)
_WORKER_GIT_ENTRY_REASON = (
    "a worker never writes the .git file or folder of a repository, at the root of its worktree or below it, in any "
    "letter case, because it tells git where the repository is: rewritten, it can make a git commit move a branch of "
    "another checkout; name the need in the delivery file instead"
)
# Write and Edit name their file file_path, NotebookEdit notebook_path; every one of them present is checked.
_FILE_PATH_KEYS = ("file_path", "notebook_path")
GIT_TIMEOUT = 5.0  # seconds; the hook's own timeout in hooks/hooks.json is longer


def _launches_reviewer(payload: Any) -> bool:
    if not isinstance(payload, dict) or payload.get("tool_name") != "Agent":
        return False
    tool_input = payload.get("tool_input")
    return isinstance(tool_input, dict) and tool_input.get("subagent_type") == REVIEWER


def _prompt_problem(prompt: Any) -> Optional[str]:
    if isinstance(prompt, str) and _PROMPT.fullmatch(prompt):
        return None
    return _PROMPT_REASON


def _runs_in_reviewer(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("agent_type") == REVIEWER


def _runs_in_worker(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("agent_type") == WORKER


def _command_problem(tool_input: Dict[str, Any], cwd: Any) -> Optional[str]:
    command = tool_input.get("command")
    if isinstance(command, str) and _READ_FORMS.fullmatch(command):
        return None
    return _COMMAND_REASON


def _git(cwd: str, *args: str) -> Optional[subprocess.CompletedProcess]:
    """Run git in ``cwd`` and return what it did, or None when git cannot start or hangs.

    The output is read as UTF-8 with surrogateescape, as Python reads file names on POSIX, so decoding never raises:
    git prints a path as it is stored, which the locale's code page can fail to read, and that failure left a worker
    session's call with no decision.
    """
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, encoding="utf-8",
                              errors="surrogateescape", timeout=GIT_TIMEOUT)
    except (OSError, ValueError, subprocess.SubprocessError):  # no git, an argument with a NUL byte, or git hangs
        return None


def _toplevel(cwd: Any) -> Optional[str]:
    """The repository root of ``cwd`` with every symlink resolved, or None when git finds none."""
    proc = _git(cwd, "rev-parse", "--show-toplevel") if isinstance(cwd, str) and cwd else None
    top = proc.stdout.strip() if proc and proc.returncode == 0 else ""
    return os.path.realpath(top) if top else None


def _parts_below(root: str, cwd: str, path: str) -> Optional[Tuple[str, ...]]:
    """The names of ``path`` below ``root``, read from ``cwd`` with every symlink resolved, or None when it does not
    lie below ``root``, taken as it is: the one way the hook finds what a path of a call names, resolved once.

    ``root`` is not resolved here: the reviewer's ``.pe`` must stay unresolved, or a committed ``.pe`` symlink
    would carry the allowed folder out of the repository together with the path.

    A path that cannot be resolved gives None too, so every caller denies it with its own reason: ntpath.realpath
    raises on .git::$INDEX_ALLOCATION/config (WinError 3 and 267), and posixpath.realpath on a NUL byte on the CPython
    versions measured, 3.12, 3.13 and 3.14 (3.9 returns the path). The lexical path is no fallback, because it skips
    the symlinks that can carry a write out of the worktree.
    """
    try:
        resolved = Path(os.path.realpath(os.path.join(cwd, path)))
    except (OSError, ValueError):
        return None
    return resolved.relative_to(root).parts if Path(root) in resolved.parents else None


def _write_problem(tool_input: Dict[str, Any], cwd: Any) -> Optional[str]:
    path = tool_input.get("file_path")
    top = _toplevel(cwd)
    if isinstance(path, str) and path and top and _parts_below(os.path.join(top, PE_FOLDER), cwd, path) is not None:
        return None
    return _WRITE_REASON


# The reviewer's tools that the hook is registered for; its others (Read, Grep, Glob) only read.
_REVIEWER_TOOL_CHECKS: Dict[str, Callable[[Dict[str, Any], Any], Optional[str]]] = {
    "Bash": _command_problem,
    "Write": _write_problem,
}


def _signal_above(cwd: Any) -> bool:
    """Whether ``cwd`` or a folder above it, symlinks resolved, holds the worker signal; found without git."""
    if not (isinstance(cwd, str) and cwd):
        return False
    folder = Path(os.path.realpath(cwd))
    return any((parent / WORKER_SIGNAL).exists() for parent in (folder, *folder.parents))


def _signalled_root(cwd: Any) -> Optional[str]:
    """The root of a worker session: the repository root of ``cwd`` when it holds a signal no commit can make.

    Git is asked only after the signal is found at or above ``cwd``, so a session without workers starts none.
    Committed content must hold nothing, or it would hold every session opened in that repository, and the
    filesystem can find .pe/worker where the index has no such path: through a .pe symlink, or as .pe/Worker on a
    filesystem that ignores case. So a .pe symlink holds nothing, and git is asked about .pe itself, in any letter
    case. When git gives no clear "nothing tracked" (exit 1 of --error-unmatch), the session is not held, as one
    without a signal.
    """
    top = _toplevel(cwd) if _signal_above(cwd) else None
    folder = os.path.join(top, PE_FOLDER) if top else ""
    if not folder or os.path.islink(folder) or not os.path.exists(os.path.join(top, WORKER_SIGNAL)):
        return None
    proc = _git(top, "ls-files", "--error-unmatch", "--", ":(icase)" + PE_FOLDER)
    return top if proc and proc.returncode == 1 else None


def _has_git_entry(names: Tuple[str, ...]) -> bool:
    """Whether one of ``names`` is a .git, the file or folder that tells git where the repository of its folder is.

    Each name is compared after dropping what NTFS, the Windows path rules and a case-insensitive filesystem drop
    before they open it: a stream after a colon (NTFS: .git::$DATA is the content of .git, .git::$INDEX_ALLOCATION the
    folder itself), trailing dots and spaces (Windows: .git. opens .git) and the letter case (.GIT). The 8.3 short name
    (GIT~1) and the characters that HFS+ ignores (U+200C), which git's is_hfs_dotgit skips, are not compared.
    """
    return any(name.partition(":")[0].rstrip(". ").casefold() == ".git" for name in names)


def _worker_file_problem(tool_input: Dict[str, Any], cwd: Any, root: Optional[str]) -> Optional[str]:
    paths = [tool_input[key] for key in _FILE_PATH_KEYS if key in tool_input]
    below = [_parts_below(root, cwd, path) if root and isinstance(path, str) and path else None for path in paths]
    if not below or None in below:
        return _WORKER_WRITE_REASON
    return _WORKER_GIT_ENTRY_REASON if any(map(_has_git_entry, below)) else None


# The glob characters, which the shell may expand into other words (bash before 5.2 counts .. among the matches of
# .?), and what the shell still changes in a word of the worker grammar before using it as a path: a leading ~ or a
# glob. A path with either is not the path the text spells; the grammar keeps out $, backticks, braces, backslashes
# and a leading =.
_GLOB = re.compile(r"[*?\[]")
_UNSPELLED = re.compile(r"^~|" + _GLOB.pattern)


def _shell_reader() -> ModuleType:
    """lib/pe_guard/filters.py, imported only for a worker's command: a broken module stops no other call."""
    lib = str(Path(__file__).resolve().parent.parent / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    return importlib.import_module("pe_guard.filters")


def _operands(arguments: List[str]) -> List[str]:
    """The words after the options, as getopt reads them: the options end at -- or at the first word that is not one,
    and a lone - is not one; every word after is an operand. BSD rm, macOS's, deletes a -d/.. written after a path;
    GNU rm reads it as an option, so reading it as a path only denies more."""
    position = 0
    while position < len(arguments) and arguments[position].startswith("-") and arguments[position] != "-":
        if arguments[position] == "--":
            return arguments[position + 1:]
        position += 1
    return arguments[position:]


def _spelled_parts(root: Optional[str], cwd: Any, path: str) -> Optional[Tuple[str, ...]]:
    """The names of ``path`` below ``root``, or None when it is not the path the shell uses or not below ``root``."""
    return _parts_below(root, cwd, path) if root and not _UNSPELLED.search(path) else None


def _deletable(root: Optional[str], cwd: Any, path: str) -> bool:
    """Whether a worker may delete ``path``: spelled out, below ``root`` and naming no .git, because a worktree nested
    in the main checkout that loses its .git has the main checkout as the root git finds, and the hook holds it there."""
    names = _spelled_parts(root, cwd, path)
    return names is not None and not _has_git_entry(names)


def _worktree_folder(root: Optional[str], cwd: Any, folder: str) -> bool:
    """Whether ``folder`` is ``root`` or lies below it, spelled out as _spelled_parts asks, and has ``root`` as its
    repository root: a folder that cd or git -C may name, and not one of a submodule, a nested worktree or a folder
    with a .git of its own, where git finds another repository.

    A folder is within the worktree when a name inside it lies below the root, which also holds for the root itself;
    posixpath joins with /, which _UNSPELLED accepts, where os.path on Windows would join with a backslash. The root
    of the folder costs one git subprocess, paid only by a folder that passes the rest.
    """
    within = _spelled_parts(root, cwd, posixpath.join(folder, "x")) is not None
    return within and _toplevel(os.path.join(cwd, folder)) == root


_WORKER_DELETE_REASON = (
    "a worker deletes only below the root of its own worktree, never the root itself nor a .git file or folder, which "
    "tells git where a repository is, and only paths that the command spells out: none that starts with ~ or holds a "
    "glob (*, ?, [); name each path in full"
)
_WORKER_CD_REASON = (
    "a worker's shell stays in its own worktree: cd, chdir and pushd take one folder inside it, spelled out in full "
    "(not -, +N or -N) and not inside another repository, such as a submodule or a nested worktree, popd takes no "
    "word, and each runs alone, in a call of its own, because the hook reads every path of a call from the folder "
    "where the call starts, and the shell keeps the new folder for the next call, whose worktree the hook finds from "
    "it; run the cd in its own call, or use git -C <folder> and paths from the current folder"
)
_WORKER_GIT_PLACE_REASON = (
    "a worker writes no option before the git subcommand except -C with one folder of its own worktree, not of another "
    "repository inside it, and no variable that env sets for git: an option can take the next word as its value, so "
    "the hook would read another subcommand than git runs, and an option or a variable can point git at another "
    "repository or configuration (--git-dir, -c, GIT_DIR); write the subcommand right after git, or after -C <folder>"
)
_WORKER_GIT_FORM_REASON = (
    "a worker runs git only in these forms: git status, rev-parse, add, rm and commit, in any form; git log, diff and "
    "show without --output; git branch --show-current; git switch -c <branch> <commit>; git merge --no-autostash "
    "<commit>, with -m <message> after it or not; and git checkout -- <path>...; a <commit> is a full commit id, which "
    "git rev-parse <name> prints, and for git switch no ref may bear it as its name; a <branch> is a new name in "
    "printable ASCII without a space or /, not four or more hexadecimal digits, and not the name, or the first folder, "
    "of a branch or remote in any letter case; resolve a conflict by editing the file, then git add and git commit; "
    "name any other need in the delivery file"
)
_WORKER_GIT_GLOB_REASON = (
    "a worker writes every word of a git command without a glob (*, ?, [), quoted or not, because the shell may "
    "expand one into another subcommand, option or path; write each word in full, and list files with the Glob or "
    "Grep tool"
)
_WORKER_COMMAND_REASON = "a worker's Bash call carries its command as one string, which the hook reads"
_WORKER_UNREADABLE_REASON = "the hook cannot read this worker command for sure, so it denies it: %s"


def _deletion_problem(statement: "ShellStatement", cwd: Any, root: Optional[str]) -> Optional[str]:
    targets = _operands(statement.arguments)
    return None if all(_deletable(root, cwd, target) for target in targets) else _WORKER_DELETE_REASON


def _find_problem(statement: "ShellStatement", cwd: Any, root: Optional[str]) -> Optional[str]:
    """find -delete deletes what it finds below its start paths: the word after each -f, BSD find's (macOS's) way to
    name one that starts with -, and the words between its leading options and its expression; without any, the start
    is the working directory. GNU find's -files0-from reads them from a file instead, which the command does not spell
    out, so it is denied."""
    arguments = statement.arguments
    if "-delete" not in arguments:
        return None
    after_options = itertools.dropwhile(lambda word: word.startswith("-"), arguments)
    starts = [path for option, path in zip(arguments, arguments[1:]) if option == "-f"]
    starts += itertools.takewhile(lambda word: not word.startswith(("-", "(", "!")), after_options)
    spelled = "-files0-from" not in arguments
    inside = all(_deletable(root, cwd, start) for start in starts or ["."])
    return None if spelled and inside else _WORKER_DELETE_REASON


# The folders that cd, chdir and pushd name by a shorthand: - is $OLDPWD, even after --, and +N or -N an entry of
# zsh's directory stack.
_CD_SHORTHAND = re.compile(r"[+-][0-9]*")


def _cd_problem(statement: "ShellStatement", cwd: Any, root: Optional[str]) -> Optional[str]:
    """cd, chdir and pushd without a folder go home or swap folders, and zsh reads two folders as a substitution in the
    path, so only one folder, spelled out, passes; and only one of the same repository, because from the root of a
    submodule or a nested worktree the next call would find no signal."""
    folders = _operands(statement.arguments)
    if len(folders) != 1 or _CD_SHORTHAND.fullmatch(folders[0]) or not _worktree_folder(root, cwd, folders[0]):
        return _WORKER_CD_REASON
    return None


def _popd_problem(statement: "ShellStatement", cwd: Any, root: Optional[str]) -> Optional[str]:
    """popd goes back to the folder that the last pushd left; a word names another entry of the directory stack or an
    option the check does not read, so only a bare popd passes."""
    return _WORKER_CD_REASON if statement.arguments else None


def _git_subcommand_words(arguments: List[str], cwd: Any, root: Optional[str]) -> Optional[List[str]]:
    """The words of a git command from its subcommand on, or None when an option comes before the subcommand other
    than one -C followed by a folder of the worktree's own repository.

    The list is closed because git gives some options the next word as their value (--shallow-file, --namespace): a
    reader that does not know one of them takes that value for the subcommand, while git runs the word after it. -C
    always takes the next word, and git reads a second -C from the folder of the first, where a check from cwd does
    not look, so only one passes.
    """
    if arguments[:1] == ["-C"]:
        if len(arguments) < 2 or not _worktree_folder(root, cwd, arguments[1]):
            return None
        arguments = arguments[2:]
    return None if arguments and arguments[0].startswith("-") else arguments


# A new branch of a worker: printable ASCII without a space, so that its letter case folds the same in every table;
# no / (a folder under refs/heads/ may hold another branch's name in another letter case, which a disk that ignores case
# then opens), so the class is ! to . and 0 to ~; and not four or more hexadecimal digits, which git reads as an
# abbreviated commit. git itself refuses a name with a leading -.
_NEW_BRANCH = re.compile(r"(?![0-9a-fA-F]{4,}$)[!-.0-~]+")


def _full_id(word: str) -> bool:
    """A full commit id in lowercase, as git rev-parse prints it: git merge reads it as the object, while git switch
    looks it up as a ref first, which _switch_is_ambiguous checks."""
    from pe_git import OBJECT_ID  # lib is on sys.path once the reader is loaded, see _shell_reader
    return bool(OBJECT_ID.fullmatch(word))


def _any_words(words: List[str], root: Optional[str]) -> bool:
    """status, rev-parse, add, rm and commit write, whatever their words, only the worktree, its index, its current
    branch and the object store that all worktrees share; what they start, such as git hooks and git maintenance run
    --auto, is a known limit in the READMEs."""
    return True


def _writes_no_file(words: List[str], root: Optional[str]) -> bool:
    """git log, diff and show write a file with --output; git 2.54 takes no abbreviation of it."""
    return not any(word == "--output" or word.startswith("--output=") for word in words)


def _switch_form(words: List[str], root: Optional[str]) -> bool:
    """git switch -c <new branch> <full commit id>, when no ref could be written or read in place of those it names."""
    return (
        len(words) == 3 and words[0] == "-c" and bool(_NEW_BRANCH.fullmatch(words[1])) and _full_id(words[2])
        and not _switch_is_ambiguous(words[1], words[2], root)
    )


# The git subcommands a worker runs, each with the test of the words after it and of the worktree's root; any other is
# denied.
_WORKER_GIT_FORMS: Dict[str, Callable[[List[str], Optional[str]], bool]] = {
    "status": _any_words,
    "rev-parse": _any_words,
    "add": _any_words,
    "rm": _any_words,
    "commit": _any_words,
    "log": _writes_no_file,
    "diff": _writes_no_file,
    "show": _writes_no_file,
    "branch": lambda words, root: words == ["--show-current"],
    "switch": _switch_form,
    "merge": lambda words, root: len(words) in (2, 4) and words[0] == "--no-autostash" and _full_id(words[1])
    and words[2:3] in ([], ["-m"]),
    "checkout": lambda words, root: len(words) >= 2 and words[0] == "--",
}


def _folded(text: str) -> str:
    """Text as a disk that ignores letter case and Unicode normalization compares it: the canonical caseless match of
    the Unicode standard, NFD of the casefold of NFD."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", text).casefold())


def _switch_is_ambiguous(branch: str, commit: str, root: Optional[str]) -> bool:
    """Whether git switch -c <branch> <commit> could write or read another ref than it names, or git cannot say.

    On a disk that ignores letter case and Unicode normalization a new refs/heads/Main is the file that a lookup of a
    packed main opens, a new a;b the file of a packed a;b with U+037E, and a new refs/heads/Origin answers a lookup of
    origin before refs/remotes/origin/HEAD, in every worktree. git switch also looks its start point up as a ref before
    it reads it as a commit, tags included, so a ref named after the commit would be read in its place.
    """
    from pe_git import output_lines  # lib is on sys.path once the reader is loaded, see _shell_reader
    found = _git(root, "for-each-ref", "--format=%(refname)") if root else None
    if not found or found.returncode != 0:
        return True
    refs = [_folded(ref).split("/") for ref in output_lines(found.stdout)]
    # a new branch has no /, so the first part of a branch or remote is what it may meet: the whole name of main or
    # origin, and the folder of feature/x, which a new Feature would take on such a disk; with no remote, git lets
    # refs/remotes itself be a ref, which has no such part
    taken = {ref[2] for ref in refs if len(ref) > 2 and ref[1] in ("heads", "remotes")}
    return _folded(branch) in taken or any(commit in ref for ref in refs)


def _git_problem(statement: "ShellStatement", cwd: Any, root: Optional[str]) -> Optional[str]:
    if any(_GLOB.search(word) for word in statement.arguments):
        return _WORKER_GIT_GLOB_REASON
    words = _git_subcommand_words(statement.arguments, cwd, root)
    # git takes from a variable what it takes from an option (GIT_DIR, GIT_WORK_TREE); one written before git never
    # gets past the grammar, so only those that env sets reach this check
    if words is None or statement.variables:
        return _WORKER_GIT_PLACE_REASON
    if not words:
        return None  # a bare git prints its usage and reads nothing
    allowed = _WORKER_GIT_FORMS.get(words[0])
    return None if allowed and allowed(words[1:], root) else _WORKER_GIT_FORM_REASON


_StatementCheck = Callable[["ShellStatement", Any, Optional[str]], Optional[str]]
# The builtins of bash and zsh that move the shell to another folder (zsh's chdir is cd); and the commands whose words
# the check reads, by the name of the command word.
_FOLDER_CHECKS: Dict[str, _StatementCheck] = {
    "cd": _cd_problem,
    "chdir": _cd_problem,
    "pushd": _cd_problem,
    "popd": _popd_problem,
}
_COMMAND_CHECKS: Dict[str, _StatementCheck] = {
    "rm": _deletion_problem,
    "rmdir": _deletion_problem,
    "unlink": _deletion_problem,
    "find": _find_problem,
    **_FOLDER_CHECKS,
    "git": _git_problem,
}


def _worker_command_problem(tool_input: Dict[str, Any], cwd: Any, root: Optional[str]) -> Optional[str]:
    """Why a statement of a worker's command reaches outside its worktree, or None; see the module docstring."""
    command = tool_input.get("command")
    if not isinstance(command, str):
        return _WORKER_COMMAND_REASON
    filters = _shell_reader()
    try:
        statements = filters.read_statements(command)
    except filters.UnreadableCommand as unreadable:
        return _WORKER_UNREADABLE_REASON % unreadable
    if len(statements) > 1 and any(s.name in _FOLDER_CHECKS for s in statements):
        return _WORKER_CD_REASON  # after a cd the shell runs the rest elsewhere than the cwd it is read from
    reasons = (_COMMAND_CHECKS[s.name](s, cwd, root) for s in statements if s.name in _COMMAND_CHECKS)
    return next((reason for reason in reasons if reason), None)


# The tools a worker changes files with, its shell included.
_WORKER_TOOL_CHECKS: Dict[str, Callable[[Dict[str, Any], Any, Optional[str]], Optional[str]]] = {
    "Write": _worker_file_problem,
    "Edit": _worker_file_problem,
    "NotebookEdit": _worker_file_problem,
    "Bash": _worker_command_problem,
}


def decide(payload: Any) -> Optional[str]:
    """Return why the tool call must be denied, or None for no decision."""
    if not isinstance(payload, dict):
        return None
    if _launches_reviewer(payload):
        return _prompt_problem(payload["tool_input"].get("prompt"))
    tool_input = payload.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    cwd = payload.get("cwd")
    if _runs_in_reviewer(payload):
        check = _REVIEWER_TOOL_CHECKS.get(payload.get("tool_name"))
        return check(tool_input, cwd) if check else None
    worker_check = _WORKER_TOOL_CHECKS.get(payload.get("tool_name"))
    if worker_check is None:
        return None
    if _runs_in_worker(payload):  # held even when git finds no root, so a lost root fails closed
        return worker_check(tool_input, cwd, _toplevel(cwd))
    root = _signalled_root(cwd)
    return worker_check(tool_input, cwd, root) if root else None


def _failure_denies(payload: Any) -> bool:
    """Whether a failure of the checks must deny this call rather than give no decision: a call of the reviewer or of
    the worker agent, and a call that finds the worker signal at or above its cwd, as every call of a worker session
    does, which nothing but that signal holds. The signal is looked for without git, as for the hold itself; a search
    that fails shows nothing, so it denies too."""
    if _launches_reviewer(payload) or _runs_in_reviewer(payload) or _runs_in_worker(payload):
        return True
    try:
        return isinstance(payload, dict) and _signal_above(payload.get("cwd"))
    except (OSError, ValueError):  # a cwd that realpath or Path.exists cannot read
        return True


def main() -> int:
    try:
        # Bytes, so json decodes the UTF-8 that Claude Code sends; text would use the locale's code page (cp1252 on
        # Windows), which turns some valid input into a decode error.
        payload = json.loads(sys.stdin.buffer.read())
    except (OSError, ValueError, RecursionError):  # not JSON, not UTF-8, or nested too deeply to parse
        return 0
    try:
        reason = decide(payload)
    except Exception as exc:  # taste-exempt: a crash denies the calls the hook may hold, under a tracked signal too
        reason = "check failed (%s: %s)" % (exc.__class__.__name__, exc) if _failure_denies(payload) else None
    if reason:
        print("pragmatic-engineering: " + reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
