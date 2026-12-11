#!/usr/bin/env python3
"""H-03 and H-04: nothing moves main, and nothing is force-pushed (including --force-with-lease)."""
import os
import posixpath
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402
import pwsh  # noqa: E402

MAIN_MESSAGE = ("Blocked: nobody commits to, pushes to, or merges into main. Open a pull request from the task branch. "
                "Merging main into a feature branch is allowed.")
FORCE_MESSAGE = ("Blocked: force-push is not allowed, including --force-with-lease. Recover without rewriting a remote "
                 "branch, or ask the orchestrator.")
PUSH_VALUE_OPTS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec", "--signed"}
HYGIENE_FILE_NAMES = {"test_hygiene.py", "hygiene_hashes.json"}
HYGIENE_MESSAGE = ("Blocked: tests/test_hygiene.py and tests/hygiene_hashes.json may not be restored or replaced from git in a normal "
                   "task. Open a pull request, or ask the orchestrator.")
KNOWN_GIT = set("""add am annotate apply archive bisect blame branch bugreport bundle cat-file check-attr check-ignore check-mailmap
check-ref-format checkout checkout-index cherry cherry-pick clean clone column commit commit-graph commit-tree config count-objects
credential credential-cache credential-store describe diagnose diff diff-files diff-index diff-tree difftool fast-export fast-import
fetch fetch-pack filter-branch fmt-merge-msg for-each-ref for-each-repo format-patch fsck fsck-objects gc get-tar-commit-id grep
hash-object help hook http-fetch imap-send index-pack init init-db interpret-trailers log ls-files ls-remote ls-tree mailinfo
mailsplit maintenance merge merge-base merge-file merge-index merge-octopus merge-one-file merge-ours merge-recursive merge-resolve
merge-subtree merge-tree mergetool mktag mktree multi-pack-index mv name-rev notes pack-objects pack-redundant pack-refs patch-id
pickaxe prune prune-packed pull push range-diff read-tree rebase receive-pack reflog remote repack replace request-pull rerere reset
restore rev-list rev-parse revert rm send-pack shortlog show show-branch show-index show-ref sparse-checkout stage stash status
stripspace submodule switch symbolic-ref tag unpack-file unpack-objects update-index update-ref update-server-info upload-archive
upload-pack var verify-commit verify-pack verify-tag version whatchanged worktree write-tree http-push""".split())
PUSH_LIKE = {"push", "send-pack", "http-push"}
WRITES_HEAD = {"commit", "merge", "rebase", "cherry-pick", "revert", "pull", "am", "apply"}
MAIN_NAMES = {"main"}
ALIAS_KEY = re.compile(r"^alias\.", re.I)
PUSH_CONFIG_KEY = re.compile(r"^(?:remote\..*\.(?:push|mirror)|push\..*)$", re.I)
CONFIG_ENV = re.compile(r"^(?:GIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+|PARAMETERS|GLOBAL|SYSTEM)|GIT_DIR|HOME|XDG_CONFIG_HOME|GIT_ALLOW_PROTOCOL)$")
PROTOCOL_KEY = re.compile(r"^protocol\.(?:.*\.)?allow$", re.I)
INCLUDE_KEY = re.compile(r"^include(?:if)?\.", re.I)


def config_options(args: list) -> list:
    """Configuration given before the subcommand, as 'key=value' strings (a --config-env value is the variable name)."""
    return [f"{k}={v}" for k, v, _ in h.git_option_pairs(args)]


def uses_git_dir(args: list) -> bool:
    """True when git is given --git-dir before the subcommand: its configuration, aliases included, would come from elsewhere."""
    for a in args:
        if not a.startswith("-"):
            return False
        if a == "--git-dir" or a.startswith("--git-dir="):
            return True
    return False


def config_message(sub: str, args: list, options: list, env_names, raw_args: list = ()) -> str | None:
    """Deny aliases and configuration that can hide a push, a force or a merge: -c alias.*, GIT_CONFIG_* variables, a push
    refspec from -c remote.*.push, and writes of aliases or push settings with git config."""
    if any(CONFIG_ENV.match(name) for name in env_names):
        return MAIN_MESSAGE
    keys = [o.split("=", 1)[0] for o in options]
    if any(ALIAS_KEY.match(k) or INCLUDE_KEY.match(k) or PROTOCOL_KEY.match(k) for k in keys):
        return MAIN_MESSAGE
    if uses_git_dir(raw_args):
        return MAIN_MESSAGE
    if sub in PUSH_LIKE and any(PUSH_CONFIG_KEY.match(k) for k in keys):
        return MAIN_MESSAGE
    if sub == "config":
        words = [a for a in args if not a.startswith("-")]
        for idx, word in enumerate(words):
            value = " ".join(words[idx + 1:])
            if ALIAS_KEY.match(word) and value and (value.startswith("!") or re.search(r"push|merge|send-pack", value) or h.has_unresolved(value)):
                return MAIN_MESSAGE
            if INCLUDE_KEY.match(word) or PROTOCOL_KEY.match(word):
                return MAIN_MESSAGE
            if PUSH_CONFIG_KEY.match(word) and value:
                return MAIN_MESSAGE
    return None
GH_API_MAIN_WRITE = re.compile(r"git/refs|/merges?\b|/contents/|refs/heads/main|heads/main|branches/main|branch[=:]\s*main|ref=\S*\bmain\b|base=main")
GH_GRAPHQL_WRITE = re.compile(r"updateRefs?\b|mergeBranch|createCommitOnBranch|mergePullRequest|enablePullRequestAutoMerge|createRef|deleteRef|createBranch")
GH_MERGE_API = re.compile(r"pulls/\d+/merge|/merge\b|enablePullRequestAutoMerge|mergePullRequest")


def short_ref(ref: str) -> str:
    """The branch name a ref names: refs/heads/main and heads/main (git completes it to refs/heads/main) are both main."""
    ref = ref.lstrip("+")
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def dangerous_pathspec(p: str) -> bool:
    """A pathspec that is, covers or may expand to tests/test_hygiene.py or tests/hygiene_hashes.json."""
    if not p or p.startswith(":") or any(c in p for c in "*?[$`"):
        return True
    norm = posixpath.normpath(p)
    return norm in (".", "..", "tests") or norm.startswith("../") and norm.rstrip("/").endswith("tests") or \
        os.path.basename(norm) in HYGIENE_FILE_NAMES


def hygiene_restore(sub_name: str, args: list) -> bool:
    """True when git would restore, replace or extract the hygiene files from another revision: checkout, restore, reset, checkout-index
    and archive with a pathspec that is or may cover them. A plain checkout of a branch, or of other files, is fine."""
    flat = [a for a in args if not a.startswith("-")]
    if any(os.path.basename(a.split(":")[-1]) in HYGIENE_FILE_NAMES for a in flat):
        return sub_name in ("checkout", "restore", "checkout-index", "reset", "archive")
    if sub_name == "checkout-index":
        return any(a in ("-a", "--all") or (a.startswith("-") and not a.startswith("--") and "a" in a[1:]) for a in args)
    if any(a.startswith("--pathspec-from-file") for a in args) and sub_name in ("checkout", "restore", "reset"):
        return True
    if sub_name == "archive":
        return any(dangerous_pathspec(a) for a in flat[1:])
    if sub_name == "restore":
        has_source = any(a in ("-s", "--source") or a.startswith("--source=") or (a.startswith("-") and not a.startswith("--") and "s" in a[1:])
                         for a in args)
        paths, skip, after_dd = [], False, False
        for a in args:
            if skip:
                skip = False
                continue
            if a == "--":
                after_dd = True
                continue
            if not after_dd and (a in ("-s", "--source") or (a.startswith("-") and not a.startswith("--") and len(a) > 2 and a.endswith("s"))):
                skip = True
                continue
            if after_dd or not a.startswith("-"):
                paths.append(a)
        return has_source and any(dangerous_pathspec(p) for p in paths)
    if sub_name in ("checkout", "reset"):
        if "--" in args:
            before, after = args[:args.index("--")], args[args.index("--") + 1:]
            has_rev = any(not a.startswith("-") for a in before)
            return has_rev and any(dangerous_pathspec(p) for p in after)
        if len(flat) >= 2:
            return any(dangerous_pathspec(p) for p in flat[1:])
    return False


KNOWN_GH = {"agent-task", "alias", "api", "attestation", "auth", "browse", "cache", "codespace", "completion", "config", "copilot", "extension",
            "gist", "gpg-key", "help", "issue", "label", "licenses", "org", "pr", "preview", "project", "release", "repo", "ruleset", "run",
            "search", "secret", "ssh-key", "status", "variable", "workflow", "version"}


def tar_directory(args: list):
    """The -C / --directory value of a tar command, or None."""
    for i, a in enumerate(args):
        if a in ("-C", "--directory") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--directory="):
            return a.split("=", 1)[1]
        if a.startswith("-C") and len(a) > 2 and not a.startswith("--"):
            return a[2:]
        if a.startswith("-") and not a.startswith("--") and a.endswith("C") and i + 1 < len(args):
            return args[i + 1]
    return None


def gh_message(args: list) -> bool:
    """True when a gh command merges a pull request or writes main through the API. -R/--repo and other flags may stand between
    the words, so pr ... merge is judged on the whole argument list."""
    words, i = [], 0
    while i < len(args):
        if args[i] in ("-R", "--repo", "--hostname"):
            i += 2
            continue
        if not args[i].startswith("-"):
            words.append(args[i])
        i += 1
    if words and words[0] not in KNOWN_GH:
        return True  # an alias or an extension: the real command is hidden
    if words[:2] in (["alias", "set"], ["alias", "import"]):
        return True  # a gh alias could stand for pr merge
    if "pr" in args and "merge" in args and args.index("pr") < args.index("merge"):
        return True
    if "api" not in args:
        return False
    text = " ".join(args)
    if GH_MERGE_API.search(text):
        return True
    if "graphql" in args:
        return bool(GH_GRAPHQL_WRITE.search(text))
    method = ""
    for i, a in enumerate(args):
        if a in ("-X", "--method") and i + 1 < len(args):
            method = args[i + 1]
        elif a.startswith("--method="):
            method = a.split("=", 1)[1]
        elif a.startswith("-X") and len(a) > 2:
            method = a[2:]
    writes = (method and method.upper() != "GET") or any(a in ("-f", "-F", "--field", "--raw-field", "--input") for a in args)
    return bool(writes and GH_API_MAIN_WRITE.search(text))


def check_push(args: list, branch: str | None) -> str | None:
    """A deny message for a git push, or None. args are the arguments after 'push'."""
    if any(h.has_unresolved(a) for a in args):
        return MAIN_MESSAGE  # a substitution or variable among the arguments could be a refspec for main
    positional, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            positional += args[i + 1:]
            break
        if a in ("--force", "--force-if-includes") or a.startswith(("--force-with-lease", "--force-if-includes")):
            return FORCE_MESSAGE
        if a in ("--all", "--mirror", "--branches"):
            return MAIN_MESSAGE
        if a in PUSH_VALUE_OPTS:
            i += 1
        elif a.startswith("-") and not a.startswith("--") and "f" in a[1:] and not a.startswith("-o"):
            return FORCE_MESSAGE
        elif not a.startswith("-"):
            positional.append(a)
        i += 1
    refspecs = positional[1:]
    if any(h.has_unresolved(r) or h.has_glob(r) for r in refspecs):
        return MAIN_MESSAGE  # $VAR, backtick or xargs {}: the target could be main
    if any(r.startswith("+") for r in refspecs):
        return FORCE_MESSAGE
    if not refspecs:
        return MAIN_MESSAGE if branch in MAIN_NAMES else None
    for spec in refspecs:
        src, _, dst = spec.partition(":")
        target = short_ref(dst) if ":" in spec else short_ref(src)
        if target == "HEAD":
            target = branch or ""
        if target in MAIN_NAMES:
            return MAIN_MESSAGE
    return None


GIT_BINARY = re.compile(r"(?:^|[^\w.-])(?:/[\w.+-]+)*/(?:git|gh|git-[\w-]+)(?:\.exe)?(?=$|[^\w.-])|git-core/", re.I)
GIT_LOOKUP = re.compile(r"(?:\$\(|`)\s*(?:command\s+-[vV]|which|type\s+-[pP]|whereis|where|readlink\s+-f\s+\$\(which)\s+(?:git|gh)\b", re.I)
COPIERS = {"cp", "install", "rsync", "mv", "dd", "ditto", "ln", "link", "cat", "tee", "head", "tail", "base64", "xxd", "gzip", "gunzip",
           "zcat", "tar", "zip", "unzip", "busybox", "scp", "split", "csplit", "mklink", "objcopy", "strip"}
INSPECTORS = {"ls", "stat", "file", "which", "type", "command", "readlink", "realpath", "sha256sum", "sha1sum", "md5sum", "test", "[",
              "du", "wc", "whereis", "where", "echo", "printf", "git", "gh", "dirname", "basename"}


def copies_git(cmd, here: str) -> bool:
    """A command that copies or links a git (or gh) binary to a new name: cp, cat or tee redirection, ln, an interpreter one-liner
    naming the binary, a source found with $(command -v git) / $(which git), a glob that can match git, or a copy whose source
    cannot be read (a substitution or variable)."""
    tokens = [t for t in cmd.tokens[1:]]
    if cmd.name in INSPECTORS:
        return False
    if any(GIT_LOOKUP.search(t) for t in tokens):
        return True
    names_binary = any(GIT_BINARY.search(t.replace("\\", "/")) for t in tokens)
    if names_binary and (cmd.name in COPIERS or h.interpreter_kind(cmd.name) or cmd.name in ("python", "node", "perl", "ruby", "php")):
        return True
    if cmd.name in COPIERS:
        sources = [t.split("=", 1)[-1] for t in cmd.args if not t.startswith("-") or t.startswith("if=")]
        for src in sources:
            if "$(" in src or "`" in src:
                return True  # cp "$(...)" x: the source is whatever the substitution prints (which git, command -v git ...)
            if h.has_glob(src) and re.search(r"(?:^|/)[^/]*$", src):
                import fnmatch
                base = src.replace("\\", "/").rsplit("/", 1)[-1]
                if any(fnmatch.fnmatchcase(name, base) for name in ("git", "gh", "git.exe", "gh.exe")) and \
                        re.search(r"(?:^|/)(?:s?bin|git-core|cmd)(?:/|$)|^[^/]*$", src.replace("\\", "/")):
                    return True  # cp /usr/bin/gi? x
    return False


def written_files(cmd) -> list:
    """Files a command writes as far as the line shows: redirection targets, and the destination of cp / mv / install / ln / tee."""
    out, toks = [], cmd.tokens
    for i, t in enumerate(toks[:-1]):
        if re.fullmatch(r"\d*>>?\|?|&>>?|>&", t):
            out.append(toks[i + 1])
    plain = [a for a in cmd.args if not a.startswith("-")]
    if cmd.name in ("cp", "mv", "install", "ln", "link", "rsync", "ditto") and plain:
        out.append(plain[-1])
    elif cmd.name in ("tee", "dd"):
        out += [a.split("=", 1)[-1] for a in cmd.args if not a.startswith("-") or a.startswith("of=")]
    return out


def check_git(sub: str, args: list, branch: str | None) -> str | None:
    if sub in PUSH_LIKE:
        return check_push(args, branch)
    on_main = branch in MAIN_NAMES
    flags = [a for a in args if a.startswith("-")]
    names = [a for a in args if not a.startswith("-")]
    if any(h.has_unresolved(n) or h.has_glob(n) for n in names) and (
            (sub in ("checkout", "switch") and any(f in ("-B", "-C", "--force-create") for f in flags))
            or (sub == "branch" and any(f in ("-f", "--force", "-M", "-m", "-D", "-d") for f in flags)) or sub == "update-ref"):
        return MAIN_MESSAGE
    if sub in ("checkout", "switch") and any(f in ("-B", "-C", "--force-create") for f in flags) and any(n in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if sub == "branch" and any(f in ("-f", "--force", "-M", "-m", "-D", "-d") for f in flags) and any(n in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if sub == "update-ref" and any(short_ref(n) in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if not on_main:
        return None
    if sub in ("commit", "merge", "rebase", "cherry-pick", "revert", "pull", "am") and not any(
            f in ("--dry-run", "--abort", "--quit", "-h", "--help") for f in flags):
        return MAIN_MESSAGE
    if sub == "reset" and "--hard" in flags:
        return MAIN_MESSAGE
    return None


def main(data: dict) -> None:
    root = h.session_root(data)
    if root is None:
        return
    if data.get("tool_name") not in pwsh.SHELL_TOOLS:
        return
    command = pwsh.command_line(data)  # a PowerShell line is read as the bash-style line it stands for
    if command is None:
        h.deny(MAIN_MESSAGE)  # a PowerShell line the hook cannot read
    cwd = data.get("cwd") or str(root)
    if GIT_LOOKUP.search(command) and re.search(r"(?:^|[;&|(`]\s*|\$\(\s*)(?:sudo\s+)?(?:cp|install|cat|tee|ln|link|dd|rsync|mv|ditto|"
                                                 r"base64|xxd|gzip|tar|zip|python\d*|perl|ruby|node)\b", command):
        h.deny(MAIN_MESSAGE)  # cp $(which git) x: hooklib cannot read an unquoted substitution as one word, so judge the line
    simulated: dict = {}
    variables: dict = {}
    archive_seen = False
    written: set = set()
    for cmd0, here in h.walk(command, cwd):
        h.track_assignments(cmd0, variables)
        # walk() already expanded plain assignments
        for gh in [c for c in (cmd0, *h.embedded(cmd0, lambda word, prev, nxt: word == "gh", skip=("git",))) if c.name == "gh"]:
            if gh_message(gh.args):
                h.deny(MAIN_MESSAGE)
        if cmd0.name == "gh":
            continue
        if cmd0.name in ("tar", "bsdtar", "unzip") and archive_seen:
            if any(a == "--extract" or (a.startswith("-") and not a.startswith("--") and "x" in a[1:]) for a in cmd0.args) or (
                    cmd0.args[:1] and cmd0.args[0].startswith("x")):
                target = tar_directory(cmd0.args)
                if target is None or h.find_root(h.resolve(target, here)) is not None:
                    h.deny(HYGIENE_MESSAGE)  # git archive piped into tar -x over a checkout would overwrite the working tree
        if cmd0.unsure:
            h.deny(MAIN_MESSAGE)
        if copies_git(cmd0, here):
            h.deny(MAIN_MESSAGE)  # a copy or link of git (or gh) under another name would run unjudged (RR-58 L10, R9-09, BP-03, BP-06)
        if cmd0.command_token and written and h.resolve(cmd0.command_token, here) in written:
            h.deny(MAIN_MESSAGE)  # a program made earlier on this line (cat git > x; ./x push ...): what it is cannot be read
        written |= {h.resolve(t, here) for t in written_files(cmd0) if t and not h.has_unresolved(t)}
        if cmd0.name not in ("git", "gh") and cmd0.name not in h.NON_RUNNERS and "push" in cmd0.args:
            # git's push arguments are judged whatever the program word is (a renamed or wrapped git): RR-58 rule 5
            idx = cmd0.args.index("push")
            message = check_push(cmd0.args[idx + 1:], h.current_branch(h.find_root(here) or root))
            if message:
                h.deny(message)
        # the command itself, then any git that an unlisted runner (parallel, fakeroot, chroot ...) would run
        for cmd in [cmd0, *h.embedded(cmd0, lambda word, prev, nxt: word == "git", skip=("git",))]:
            parsed = h.parse_git(cmd)
            if parsed is None:
                continue
            cdir, sub, args = parsed
            message = config_message(sub, args, config_options(cmd.args), [*variables, *cmd.assigns, *cmd0.assigns], cmd.args)
            if message:
                h.deny(message)
            if hygiene_restore(sub, args):
                h.deny(HYGIENE_MESSAGE)  # git can bring back an older, weaker hygiene test
            if sub == "archive":
                archive_seen = True
            if any(t.startswith("ext::") for t in cmd.args):
                h.deny(MAIN_MESSAGE)  # the ext:: transport runs a shell command
            if sub not in KNOWN_GIT:
                h.deny(MAIN_MESSAGE)  # an alias (from any config file) or an external command: the real action is hidden
            if cmd.stdin_args and sub in PUSH_LIKE:
                h.deny(MAIN_MESSAGE)  # xargs supplies the refspec from stdin: it could be main
            where = h.resolve(cdir, here) if cdir else here
            repo = h.find_root(where)
            key = str(repo) if repo else None
            branch = simulated.get(key, h.current_branch(repo)) if repo else h.current_branch(root)
            message = check_git(sub, args, branch)
            if message:
                h.deny(message)
            if sub in ("checkout", "switch") and repo:
                names = [a for a in args if not a.startswith("-")]
                create = [a for a in args if a in ("-b", "-B", "-c", "-C")]
                if create:
                    idx = max(args.index(c) for c in create)
                    if idx + 1 < len(args):
                        simulated[key] = args[idx + 1]
                elif names and "--" not in args:
                    simulated[key] = names[0]


if __name__ == "__main__":
    h.run_guard(main)
