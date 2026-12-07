#!/usr/bin/env python3
"""Record what the worktrees of a repository share, and compare it later with what is there, for team-lead.

Usage, from the coordinator's checkout:
python3 <this skill's folder>/shared_state.py start --integration <branch> --team <branch>...
python3 <this skill's folder>/shared_state.py team <branch>...
python3 <this skill's folder>/shared_state.py merged <sha>
python3 <this skill's folder>/shared_state.py accept '<line>'...

The record is ``.pe/shared-state.json`` at the root of that checkout, outside the common folder of the repository
(``git rev-parse --git-common-dir``), where both scripts find it. ``start`` is the one full read of a run: it refuses
while a record is there, which only removing it ends, and lists the worktrees outside the team (branch, ``detached``,
``prunable``). Every later record is derived from
the one before and never read again, so nothing that changed since the last clean comparison is absorbed: ``team``
adds team names before a launch; ``merged <sha>`` moves the integration branch, and the HEAD of the worktrees on it, to
the commit just integrated (after ``--ff-only`` the accepted sha, after ``--no-ff`` ``git rev-parse HEAD`` right after
the merge); ``accept`` takes lines whole, each one argument, as an exit 4 of ``verify_delivery.py`` printed them, and
records the found value printed on each, without reading git, so a later change to the same item stays a difference.
``start`` and ``team`` refuse a name equal to ``--integration`` or whose branch is in the record, and ``start`` an
``--integration`` that is no branch. Exit 0, or 2 with the reason.

The closed list of what may change between the record and a comparison:

- Team refs, only while absent from the record: ``refs/heads/<team name>``; the same followed by ``-sync`` and zero or
  more digits; the branches whose name starts with ``worktree-agent-``, which the host makes for each sub-agent. A
  recorded one stays compared.
- Worktrees absent from the record, detached or on a team ref. Each entry of their ``config.worktree`` is
  ``core.untrackedcache``, ``core.longpaths`` or an entry that a recorded ``config.worktree`` held at ``start``,
  because ``git worktree add`` copies the ``config.worktree`` of the worktree it runs from; the rest of their folder
  under ``worktrees/`` is not compared. A worktree recorded as ``prunable`` may disappear, and the files of a recorded
  folder under ``worktrees/`` go with the folder, which only a worktree that disappears can lose.
- Volatile, measured: ``objects/`` except ``objects/info/alternates`` and ``objects/info/http-alternates``; ``refs/``,
  ``packed-refs``, ``reftable/``, ``logs/``, ``info/refs``; ``index``, ``HEAD``, ``ORIG_HEAD``, ``COMMIT_EDITMSG``;
  ``fsmonitor--daemon.ipc``, ``fsmonitor--daemon/``; in a recorded folder under ``worktrees/`` all but
  ``config.worktree``, ``commondir`` and ``gitdir``. Volatile, not measured, from gitrepository-layout and git-lfs:
  ``FETCH_HEAD``, ``AUTO_MERGE``, ``MERGE_HEAD``, ``MERGE_MSG``, ``MERGE_MODE``, ``MERGE_RR``, ``rr-cache/``, ``lfs/``,
  ``gc.pid``, ``gc.log``, ``*.lock``, ``sharedindex.*`` (split index). The git folder of each submodule of the main
  worktree, under ``modules/``, follows the same rules from its own root: its ``objects/``, ``refs/``, ``index`` and
  ``HEAD`` are volatile, its ``config`` and ``hooks/`` compared.
- By entries and by lines: ``config`` may gain only ``extensions.worktreeconfig=true``; ``info/exclude`` only lines
  that start with ``.claude/`` or ``**/.claude/``.

Everything else is compared, present or absent: each ref by name and symbolic target, its value from one ``git
cat-file --batch-check``, a lookup (where the disk ignores case, a loose ``refs/heads/Main`` is what ``refs/heads/main``
reads, while ``for-each-ref`` shows the packed value); each worktree's HEAD, branch and ``prunable``; every other file
of the common folder, by its SHA-256 and its permission bits as they are, which decide whether git can run a hook, a
symlink by its target and by the file it leads to, which git runs, anything else by its kind; the entries of ``config``
and of a new worktree's ``config.worktree`` by name and the SHA-256 of the value, so that no value is copied into the
record (in the coordinator's ``.pe/``) or a message, though a value with little entropy can be guessed from its digest;
the lines of ``info/exclude``; and, whole, each file git reads its configuration from, each target of ``include.path``,
``includeIf.*.path``, ``core.excludesFile`` and ``core.attributesFile``, ``~/.gitconfig``, ``config``, ``ignore`` and
``attributes`` in ``$XDG_CONFIG_HOME/git/`` (``~/.config/git/`` without it), the system configuration file that ``git
var GIT_CONFIG_SYSTEM`` names, and the hooks folder when it lies outside every worktree. No git call here starts a
program.

It sees what a worker changed in a hurry or by accident, after the fact; not a worker that rewrites the record, the
scripts, the plugin's hook or the coordinator's checkout. Outside it too: includes nested under a false ``includeIf``,
which ``--show-origin`` does not list; the system attributes file and ``%(prefix)/`` paths; the environment and the
``-c`` of a command; what a worktree's own files configure (a hooks folder, ``.gitattributes``), which the review
reads; a relative ``core.excludesFile`` or ``core.attributesFile``, read here from the coordinator's root but by the
worker's status from the worker's; a program that a compared hook calls in turn, which is compared only where it lies
in a compared place. The global files are compared even where a setting or ``GIT_CONFIG_GLOBAL`` puts others in
their place, so a change to one that git does not read is an exit 4 too; so is an integration that changes a file that
a hook of the common folder links to, to accept; and a record written by an earlier version of this script differs on
every compared file, which the closing step avoids by removing the record. A compared file that cannot be read stops
the run with exit 2, not 4. A printed line that holds a single quote, passed as ``accept '<line>'``, is split by the
shell, whose pieces ``accept`` refuses with exit 2, or joined into the line of another item (``a'b'c`` gives ``abc``),
which ``accept`` records and the next comparison lists as a difference; with each ``'`` written as ``'\\''`` it passes
whole.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
# the plugin's shared code, found from this file
from pe_git import HEADS, OBJECT_ID, GitError, git, output_lines, run_git  # noqa: E402

RECORD = Path(".pe") / "shared-state.json"
NO_RECORD = "no record at %s: `shared_state.py start` begins a new run; in a run, stop and go to the user"
RUN_OPEN = ("a record exists at %s: `start` again would absorb every change since the first; never run it again in a "
            "run, and remove the record only to begin a new one")
PRINTED = "verify_delivery: shared state changed: "  # how exit 4 prints a change, and what accept takes back
HOST_BRANCH = "worktree-agent-"
SYNC = "(?:-sync[0-9]*)?"
VOLATILE = ("objects/", "refs/", "packed-refs", "reftable/", "logs/", "info/refs", "index", "HEAD", "ORIG_HEAD",
            "COMMIT_EDITMSG", "fsmonitor--daemon.ipc", "fsmonitor--daemon/", "FETCH_HEAD", "AUTO_MERGE", "MERGE_HEAD",
            "MERGE_MSG", "MERGE_MODE", "MERGE_RR", "rr-cache/", "lfs/", "gc.pid", "gc.log")
NOT_VOLATILE = ("objects/info/alternates", "objects/info/http-alternates")
LOCK = ".lock"
SHARED_INDEX = "sharedindex."
READ_APART = ("config", "info/exclude", "worktrees/")  # by entries, by lines, folder by folder
ADMIN_COMPARED = ("config.worktree", "commondir", "gitdir")
CONFIG_MAY_GAIN = ("extensions.worktreeconfig=true",)
EXCLUDE_MAY_GAIN = (".claude/", "**/.claude/")
NEW_WORKTREE_ENTRIES = ("core.untrackedcache", "core.longpaths")
FILE_KINDS = {stat.S_IFSOCK: "socket", stat.S_IFIFO: "fifo", stat.S_IFDIR: "folder"}

Item = Tuple[Optional[str], ...]  # its kind, then its name: ("ref", "refs/heads/main")
Entry = Tuple[str, Optional[str]]  # a configuration entry: its name and the digest of its value, None for no value


class RecordError(Exception):
    """The call or the record is wrong: nothing was recorded or compared. A git command that fails raises GitError."""


@dataclass(frozen=True)
class Record:
    integration: str
    team: FrozenSet[str]
    items: Mapping[Item, Any]
    copied: FrozenSet[Entry]  # the entries of the recorded config.worktree files at start, which worktree add copies


@dataclass(frozen=True)
class Observation:
    items: Mapping[Item, Any]
    admin_folders: FrozenSet[str]  # the folders under worktrees/ that are there now


@dataclass(frozen=True)
class Difference:
    item: Item
    recorded: Any  # None: absent from the record
    found: Any  # None: absent now

    def line(self) -> str:
        """The one line that exit 4 prints and that ``accept`` takes back, whole."""
        return PRINTED + json.dumps({"item": list(self.item), "recorded": self.recorded, "found": self.found})


def digest(text: str) -> str:
    return "sha256 " + hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def listed_entry(text: str) -> Entry:
    """One entry of ``git config --list --null``: its name, then a newline and its value unless it has none."""
    name, newline, value = text.partition("\n")
    return name, digest(value) if newline else None


CONFIG_GAINS = frozenset(listed_entry(text.replace("=", "\n", 1)) for text in CONFIG_MAY_GAIN)


# --- the comparison and the derivations: no read of git ------------------------------------------------------------


def is_team_ref(record: Record, name: str) -> bool:
    if ("ref", name) in record.items or not name.startswith(HEADS):
        return False
    branch = name[len(HEADS):]
    return branch.startswith(HOST_BRANCH) or any(re.fullmatch(re.escape(team) + SYNC, branch) for team in record.team)


def admin_folder(path: str) -> Optional[str]:
    """The folder under ``worktrees/`` that a path of the common folder lies in, if any."""
    parts = path.split("/")
    return parts[1] if len(parts) == 3 and parts[0] == "worktrees" else None


def goes_with_its_folder(now: "Observation", item: Item, recorded: Any) -> bool:
    """A file of a recorded folder under ``worktrees/`` that is gone: the worktree list judges its worktree."""
    folder = admin_folder(item[1])
    return folder is not None and folder not in now.admin_folders


# What may appear while absent from the record, and what may disappear, kind by kind; any other change is a difference.
MAY_APPEAR: Dict[str, Callable[[Record, Item, Any], bool]] = {
    "ref": lambda record, item, found: is_team_ref(record, item[1]),
    "worktree": lambda record, item, found: found[1] is None or is_team_ref(record, found[1]),
    "config": lambda record, item, found: item[1:] in CONFIG_GAINS,
    "worktree-config": lambda record, item, found: item[2] in NEW_WORKTREE_ENTRIES or item[2:] in record.copied,
    "exclude": lambda record, item, found: item[1].startswith(EXCLUDE_MAY_GAIN),
}
MAY_DISAPPEAR: Dict[str, Callable[[Observation, Item, Any], bool]] = {
    "worktree": lambda now, item, recorded: recorded[2],
    "file": goes_with_its_folder,
}
ITEM_KINDS = frozenset(MAY_APPEAR) | frozenset(MAY_DISAPPEAR)  # every kind has a rule


def is_free(record: Record, now: Observation, change: Difference) -> bool:
    kind = change.item[0]
    if change.recorded is None:
        return kind in MAY_APPEAR and MAY_APPEAR[kind](record, change.item, change.found)
    return change.found is None and kind in MAY_DISAPPEAR and MAY_DISAPPEAR[kind](now, change.item, change.recorded)


def differences(record: Record, now: Observation) -> List[Difference]:
    """Every change since the record that the closed list does not allow, in a stable order."""
    items = sorted(set(record.items) | set(now.items), key=json.dumps)
    found = (Difference(item, record.items.get(item), now.items.get(item)) for item in items)
    return [change for change in found if change.recorded != change.found and not is_free(record, now, change)]


def with_team(record: Record, names: Sequence[str]) -> Record:
    """A team name must be a new branch: the integration, or a branch in the record, would be freed for the run."""
    taken = [name for name in names if name == record.integration or ("ref", HEADS + name) in record.items]
    if taken:
        raise RecordError("%s: a team name must be a branch that is neither the integration nor in the record"
                          % ", ".join(taken))
    return replace(record, team=record.team | frozenset(names))


def merged(record: Record, sha: str) -> Record:
    if not OBJECT_ID.fullmatch(sha):
        raise RecordError("%r is not a full commit id (40 or 64 hex digits)" % sha)
    branch = HEADS + record.integration
    items = {item: (sha, value[1], value[2]) if item[0] == "worktree" and value[1] == branch else value
             for item, value in record.items.items()}
    items[("ref", branch)] = sha
    return replace(record, items=MappingProxyType(items))


def frozen(value: Any) -> Any:
    """A JSON value with its lists made tuples, as the record holds them."""
    return tuple(frozen(part) for part in value) if isinstance(value, list) else value


def printed_change(line: str) -> Tuple[Item, Any]:
    """The item and the found value of one whole line that exit 4 printed."""
    if not line.startswith(PRINTED):
        raise RecordError("%r is not a line that exit 4 of verify_delivery.py printed: such a line starts with %r; "
                          "pass each whole line as one quoted argument" % (line, PRINTED))
    try:
        change = json.loads(line[len(PRINTED):])
        item, found = tuple(change["item"]), frozen(change["found"])
    except (ValueError, TypeError, KeyError) as error:
        raise RecordError("%r is not a line that exit 4 of verify_delivery.py printed: %s" % (line, error)) from error
    if not item or item[0] not in ITEM_KINDS or not all(part is None or isinstance(part, str) for part in item):
        raise RecordError("%r is not a line that exit 4 of verify_delivery.py printed" % line)
    return item, found


def accepted(record: Record, lines: Sequence[str]) -> Record:
    items = dict(record.items)
    for item, found in map(printed_change, lines):
        if found is None:
            items.pop(item, None)
        else:
            items[item] = found
    return replace(record, items=MappingProxyType(items))


def started(integration: str, team: Sequence[str], now: Observation, copied: FrozenSet[Entry]) -> Record:
    if ("ref", HEADS + integration) not in now.items:
        raise RecordError("--integration %r is not a branch of this repository" % integration)
    return with_team(Record(integration, frozenset(), now.items, copied), team)


# --- the reader: only reads, each git call through run_git ----------------------------------------------------------


def common_dir() -> str:
    """The common folder of the repository of the current folder, as an absolute path."""
    return git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()


def read_refs() -> Dict[Item, str]:
    """Names from ``for-each-ref``, values from one lookup each; a name gone in between is left out, as if absent."""
    listed = [line.split("\0") for line in output_lines(git("for-each-ref", "--format=%(refname)%00%(symref)"))]
    looked_up = git("cat-file", "--batch-check=%(objectname)", input="".join(name + "\n" for name, _ in listed))
    return {("ref", name): value + (" -> " + target if target else "")
            for (name, target), value in zip(listed, output_lines(looked_up)) if OBJECT_ID.fullmatch(value)}


def read_worktrees() -> Dict[Item, Tuple[Optional[str], Optional[str], bool]]:
    found = {}
    for block in git("worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(field.partition(" ")[::2] for field in block.split("\0") if field)
        if "worktree" in fields:
            found[("worktree", fields["worktree"])] = (fields.get("HEAD"), fields.get("branch"), "prunable" in fields)
    return found


def file_value(path: str) -> Optional[str]:
    """A regular file by the SHA-256 of its bytes and its permission bits, a symlink by its target and by the value of
    the regular file it leads to, anything else by its kind; None when absent."""
    try:
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode):
            return "symlink " + os.readlink(path) + behind_link(path)
        if stat.S_ISREG(mode):
            return regular_value(path, mode)
    except FileNotFoundError:
        return None
    return FILE_KINDS.get(stat.S_IFMT(mode), "other")


def regular_value(path: str, mode: int) -> str:
    """The bytes and the nine permission bits as they are: a script hook runs for a caller who may execute and read it,
    which for the owner are the owner's bits alone, so one flag would hide a ``chmod u+x`` and the execute bits alone a
    ``chmod g+r``; an owner who cannot read it stops the reader itself, with exit 2."""
    return "%s mode %03o" % (file_digest(path), mode & 0o777)


def behind_link(path: str) -> str:
    """What a symlink leads to, when that is a regular file: git runs that file, wherever it lies."""
    try:
        mode = os.stat(path).st_mode
    except OSError:  # a dangling link, a loop of links, or a folder on the way that cannot be searched
        return ""
    if not stat.S_ISREG(mode):
        return ""
    try:
        return " -> " + regular_value(path, mode)
    except FileNotFoundError:  # gone between the stat and the read: the link dangles now
        return ""


def file_digest(path: str) -> str:
    content = hashlib.sha256()
    with open(path, "rb") as opened:
        for block in iter(lambda: opened.read(1 << 16), b""):
            content.update(block)
    return "sha256 " + content.hexdigest()


def scanned(folder: str) -> List[os.DirEntry]:
    with os.scandir(folder) as entries:
        return sorted(entries, key=lambda entry: entry.name)


def walk(root: str, skipped: Callable[[str], bool], below: str = "") -> Iterator[Tuple[str, str]]:
    """Each path below ``root`` that is not a folder, relative with ``/`` and absolute; a symlink is never followed,
    and a folder, written with its ``/``, is entered unless ``skipped`` says so."""
    for entry in scanned(os.path.join(root, below)):
        path = below + entry.name + ("/" if entry.is_dir(follow_symlinks=False) else "")
        if skipped(path):
            continue
        if path.endswith("/"):
            yield from walk(root, skipped, path)
        else:
            yield path, entry.path


def is_skipped(path: str, read_apart: Sequence[str]) -> bool:
    """A path of a git folder, relative to it (a folder with its ``/``), that is not compared as a file: volatile, or
    read apart; a folder on the way to a compared file is entered."""
    if path in NOT_VOLATILE or (path.endswith("/") and any(kept.startswith(path) for kept in NOT_VOLATILE)):
        return False
    names = VOLATILE + tuple(read_apart)
    folders = tuple(name for name in names if name.endswith("/"))
    return path.endswith(LOCK) or path.startswith((SHARED_INDEX, *folders)) or path in names


def submodule_git_folders(common: str, below: str = "modules/") -> List[str]:
    """The git folders under ``modules/``, nested ones included, relative with their ``/``: a folder there that holds
    a ``HEAD`` is one, any other is a part of a submodule's name."""
    folder = os.path.join(common, below)
    found: List[str] = []
    for entry in scanned(folder) if os.path.isdir(folder) else []:
        if not entry.is_dir(follow_symlinks=False):
            continue
        path = below + entry.name + "/"
        if os.path.isfile(os.path.join(entry.path, "HEAD")):
            found += [path, *submodule_git_folders(common, path + "modules/")]
        else:
            found += submodule_git_folders(common, path)
    return found


def skipped_in_common(git_folders: Sequence[str], path: str) -> bool:
    """A submodule's git folder follows the rules of a git folder from its own root; only the repository's own has the
    parts read apart."""
    base = max((folder for folder in git_folders if path.startswith(folder)), key=len, default="")
    return is_skipped(path[len(base):], () if base else READ_APART)


def file_items(paths: Iterable[Tuple[str, str]]) -> Dict[Item, str]:
    found = ((("file", key), file_value(path)) for key, path in paths)
    return {item: value for item, value in found if value is not None}


def config_entries(path: str) -> Counter:
    if not os.path.isfile(path):
        return Counter()
    listed = git("config", "--file", path, "--list", "--null").split("\0")
    return Counter(listed_entry(text) for text in listed if text)


def read_admin_folders(common: str, registered: Optional[FrozenSet[str]]) -> Observation:
    """The three compared files of each recorded folder under ``worktrees/``, and the entries of the
    ``config.worktree`` of each other one; at ``start`` (``registered`` None) every folder there is recorded."""
    folder = os.path.join(common, "worktrees")
    entries = scanned(folder) if os.path.isdir(folder) else []
    present = frozenset(entry.name for entry in entries if entry.is_dir(follow_symlinks=False))
    items: Dict[Item, Any] = {}
    for name in present:
        if registered is None or name in registered:
            items.update(file_items(("worktrees/%s/%s" % (name, file), os.path.join(folder, name, file))
                                for file in ADMIN_COMPARED))
        else:
            config = config_entries(os.path.join(folder, name, "config.worktree"))
            items.update({("worktree-config", name) + entry: count for entry, count in config.items()})
    return Observation(items, present)


def read_exclude(common: str) -> Dict[Item, int]:
    path = Path(common, "info", "exclude")
    lines = path.read_bytes().decode("utf-8", "surrogateescape").splitlines() if path.is_file() else []
    return {("exclude", line): count for line, count in Counter(lines).items()}


def configuration_files(top: str) -> Set[str]:
    """Each file git reads its configuration from here, and each file an include names, read now or not."""
    words = git("config", "--list", "--show-origin", "--null").split("\0")
    files = set()
    for origin, text in zip(words[0::2], words[1::2]):
        if origin.startswith("file:"):
            source = os.path.join(top, origin[len("file:"):])
            files.add(source)
            files.update(file_named(source, top, text))
    return files


def file_named(source: str, top: str, text: str) -> List[str]:
    """The file an entry names: an include, relative to the file that holds it; a global ignore or attributes file,
    relative to the root of the checkout, where git reads it from."""
    name, _, value = text.partition("\n")
    if name == "include.path" or (name.startswith("includeif.") and name.endswith(".path")):
        base = os.path.dirname(source)
    elif name in ("core.excludesfile", "core.attributesfile"):
        base = top
    else:
        return []
    return [os.path.normpath(os.path.join(base, os.path.expanduser(value)))] if value else []


def global_files() -> Set[str]:
    """The configuration files git reads outside the repository, compared present or absent. The system one is the
    file ``git var GIT_CONFIG_SYSTEM`` names, which fails where git reads no system file or cannot name it."""
    xdg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "git")
    system = run_git("var", "GIT_CONFIG_SYSTEM")
    files = {os.path.join(os.path.expanduser("~"), ".gitconfig")} | {os.path.join(xdg, name)
                                                                     for name in ("config", "ignore", "attributes")}
    return files | set(output_lines(system.stdout) if system.returncode == 0 else [])


def is_below(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def outside_hooks(inside: Sequence[str]) -> List[str]:
    """The files of the hooks folder, when it lies outside the common folder and every worktree."""
    hooks = os.path.realpath(git("rev-parse", "--path-format=absolute", "--git-path", "hooks").strip())
    if not os.path.isdir(hooks) or any(is_below(hooks, folder) for folder in inside):
        return []
    return [path for _, path in walk(hooks, lambda path: False)]


def read_outside(common: str, worktrees: Iterable[str]) -> Dict[Item, str]:
    inside = [os.path.realpath(folder) for folder in [common, *worktrees]]
    top = git("rev-parse", "--show-toplevel").strip()
    paths = configuration_files(top) | global_files() | set(outside_hooks(inside))
    return file_items((path, path) for path in sorted(paths) if not is_below(os.path.realpath(path), inside[0]))


def observe(record: Optional[Record] = None) -> Observation:
    """Everything a record holds, read now. ``record`` says which folders under ``worktrees/`` are recorded; without
    one, at ``start``, every folder there is."""
    common = common_dir()
    registered = None if record is None else frozenset(
        admin_folder(item[1]) for item in record.items if item[0] == "file") - {None}
    try:
        worktrees = read_worktrees()
        admin = read_admin_folders(common, registered)
        git_folders = submodule_git_folders(common)
        files = file_items(walk(common, lambda path: skipped_in_common(git_folders, path)))
        config = config_entries(os.path.join(common, "config"))
        items = {**read_refs(), **worktrees, **files, **admin.items, **read_exclude(common),
                 **{("config",) + entry: count for entry, count in config.items()},
                 **read_outside(common, (item[1] for item in worktrees))}
    except OSError as error:
        raise RecordError("the shared state cannot be read: %s" % error) from error
    return Observation(MappingProxyType(items), admin.admin_folders)


def copied_entries(common: str, folders: Iterable[str]) -> FrozenSet[Entry]:
    paths = [os.path.join(common, "config.worktree")] + [os.path.join(common, "worktrees", name, "config.worktree")
                                                         for name in folders]
    return frozenset(entry for path in paths for entry in config_entries(path))


# --- the record on disk ---------------------------------------------------------------------------------------------


def record_path() -> Path:
    return Path(git("rev-parse", "--show-toplevel").strip()) / RECORD


def load(path: Path) -> Record:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Record(data["integration"], frozenset(data["team"]),
                      MappingProxyType({tuple(item): frozen(value) for item, value in data["items"]}),
                      frozenset(tuple(entry) for entry in data["copied"]))
    except FileNotFoundError as error:
        raise RecordError(NO_RECORD % path) from error
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise RecordError("the record %s cannot be read: %s" % (path, error)) from error


def save(record: Record, path: Path) -> None:
    """Whole or not at all; with the ``.gitignore`` holding ``*`` that keeps ``.pe/`` out of git."""
    data = {"integration": record.integration, "team": sorted(record.team),
            "copied": sorted(record.copied, key=json.dumps),
            "items": sorted(([list(item), value] for item, value in record.items.items()), key=json.dumps)}
    try:
        path.parent.mkdir(exist_ok=True)
        ignore = path.parent / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        partial = path.with_name(path.name + ".partial")
        partial.write_text(json.dumps(data), encoding="utf-8")
        os.replace(str(partial), str(path))
    except OSError as error:
        raise RecordError("the record %s cannot be written: %s" % (path, error)) from error


# --- the commands ---------------------------------------------------------------------------------------------------


def start(args: argparse.Namespace) -> None:
    path = record_path()
    if path.exists():
        raise RecordError(RUN_OPEN % path)
    now = observe()
    record = started(args.integration, args.team, now, copied_entries(common_dir(), now.admin_folders))
    save(record, path)
    worktrees = sorted((item[1], value) for item, value in record.items.items() if item[0] == "worktree")
    for folder, (_, branch, prunable) in worktrees:
        print("%s %s%s" % (folder, branch[len(HEADS):] if branch else "detached", " prunable" if prunable else ""))


DERIVED: Dict[str, Callable[[Record, argparse.Namespace], Record]] = {
    "team": lambda record, args: with_team(record, args.names),
    "merged": lambda record, args: merged(record, args.sha),
    "accept": lambda record, args: accepted(record, args.lines),
}


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="shared_state")
    command = commands.add_subparsers(dest="command", required=True)
    first = command.add_parser("start")
    first.add_argument("--integration", required=True)
    first.add_argument("--team", nargs="+", required=True)
    command.add_parser("team").add_argument("names", nargs="+")
    command.add_parser("merged").add_argument("sha")
    command.add_parser("accept").add_argument("lines", nargs="+")
    return commands


def main(argv: Sequence[str]) -> int:
    args = parser().parse_args(argv)  # a wrong call: argparse prints why and exits 2
    try:
        if args.command == "start":
            start(args)
        else:
            path = record_path()
            save(DERIVED[args.command](load(path), args), path)
    except (RecordError, GitError) as error:
        print("shared_state: %s" % error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
