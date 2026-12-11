"""RR-58: read a PowerShell tool command as the bash-style line the guards already judge (plain Python 3 standard library only).

Claude Code's PowerShell tool hands the hooks PowerShell, not bash. Instead of a second set of rules, this module rewrites the
PowerShell line into an equivalent bash-style line and the guards judge that with their existing rules. The rewrite is
deliberately conservative: whatever it cannot read for certain becomes a word with "$PSX" in it (a value the hook cannot
resolve, which the guards already treat as possibly main / possibly port 4300), and a line whose commands cannot be read at
all (Invoke-Expression of a variable, a .NET process start, an encoded command that does not decode ...) is reported as
unreadable, which every guard denies.

What is read:
- quoting: '...' ('' is a quote), "..." (backtick escapes, "" is a quote, $var and $(...) are unresolved), here-strings,
  typographic quotes and dashes, backtick escapes and line continuations in bare words, # and <# #> comments, --%.
- separators: ; newline && || | and & (background); script blocks { }, ( ), $( ) and @( ) are read as commands of their own.
- assignments: $env:NAME = value (an exported variable), $name = value, Set-Item / New-Item / Remove-Item env:NAME,
  [Environment]::SetEnvironmentVariable with literal arguments.
- the call operator & and dot-sourcing, Set-Alias / New-Alias, Set-Location / Push-Location / Pop-Location (and cd, sl, chdir).
- Start-Process (FilePath, ArgumentList, WorkingDirectory, Environment, UseNewEnvironment), Invoke-Expression / iex of a literal,
  Invoke-Item, Stop-Process (Id, Name, pipeline input), taskkill, .Kill(), cmd /c and /k (with ^ escapes, %VAR%, set, start,
  call), powershell / pwsh -Command / -EncodedCommand / -File, and py -3 (as python).
- command names: case-insensitive, any directory (forward or back slashes), .exe / .cmd / .bat / .com dropped.
"""
from __future__ import annotations

import base64
import os
import re
import shlex

SHELL_TOOLS = ("Bash", "Monitor", "PowerShell")
UNKNOWN = "$PSX"  # a value the hook cannot read; every guard treats a word holding "$" as unresolved


class Unreadable(Exception):
    """The line holds a command the hook cannot read."""


def command_line(data: dict):
    """The command a Bash, Monitor or PowerShell tool call runs, as a bash-style line. None when a PowerShell line cannot be read
    (the guards deny it). "" for any other tool."""
    return command_line_and_children(data)[0]


def command_line_and_children(data: dict):
    """(bash-style line or None, every PowerShell or cmd line the call would run, including iex strings and child lines)."""
    tool = data.get("tool_name")
    raw_command = (data.get("tool_input") or {}).get("command")
    if raw_command is not None and not isinstance(raw_command, str) and tool in SHELL_TOOLS:
        return None, []  # a command that is not a string cannot be judged (RR-58 IL-04)
    command = str(raw_command or "")
    cwd = str(data.get("cwd") or os.getcwd())
    try:
        if tool in ("Bash", "Monitor"):
            return bash_line(command, cwd)
        if tool != "PowerShell":
            return "", []
        t = Translator(cwd)
        t.run(command)
        return " ; ".join(x for x in t.out if x), t.texts
    except (Unreadable, RecursionError, ValueError):
        return None, []


SHELL_PROGRAMS = ("pwsh", "powershell", "powershell_ise", "cmd")


def bash_line(command: str, cwd: str):
    """A Bash or Monitor line, plus what any pwsh, powershell or cmd it starts would run: -EncodedCommand decoded, & { } bodies and
    cmd /c lines read, and one that reads its commands from stdin is unreadable (RR-58 L2)."""
    import hooklib as h
    extra, texts = [], []
    for cmd, here in h.walk(command, cwd):
        if program_name(cmd.name) not in (*SHELL_PROGRAMS, "taskkill", "tskill", "wmic"):
            continue
        t = Translator(here)
        t.from_bash = True  # bash hands pwsh its argv directly: Windows PowerShell 5.1 argument quoting does not apply
        words = [Word(a, h.has_unresolved(a), quoted=bool(re.search(r"\s", a))) for a in cmd.args]
        res = t.command([Word(program_name(cmd.name)), *words], False)
        extra += [x for x in [*t.out, res] if x]
        texts += t.texts
    return " ; ".join([command, *extra]) if extra else command, texts


# ------------------------------------------------------------------------------------------------ lexing

DASHES = {"\u2013": "-", "\u2014": "-", "\u2015": "-"}
QUOTES = {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"'}
WORD_END = set(" \t\r\n;|&(){},<>")
# PowerShell's whitespace besides space and tab: VT, FF, NBSP, NEL and the Unicode space, line and paragraph separators
PS_SPACE = re.compile("[\x0b\x0c\x85\xa0\u1680\u180e\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]")
# .NET and engine entry points that run a command or code the line does not spell out
HIDDEN_EXECUTION = re.compile(r"Diagnostics\.Process\b|ProcessStartInfo|\[\s*(?:System\.Management\.Automation\.)?scriptblock\s*\]|"
                              r"\bNewScriptBlock\b|\bInvokeScript\b|\bInvokeCommand\b|\.Invoke(?:Async)?\s*\(|\bAddScript\b|\bAddCommand\b|"
                              r"\[\s*(?:System\.Management\.Automation\.)?powershell\s*\]|\$ExecutionContext\b|\bAdd-Type\b(?!\s+-AssemblyName\s+[\w.]+\s*(?:[;|\n]|$))|"
                              r"\bRunspace(?:Factory)?\b|Microsoft\.PowerShell\.Commands|\bWScript\.Shell\b|\bShell\.Application\b|"
                              r"Win32_Process\b[^|;]*\bCreate\b|\bInvoke-(?:CimMethod|WmiMethod)\b", re.I)
SAFE_TYPES = {"math", "io.path", "environment", "environmentvariabletarget", "datetime", "datetimeoffset", "timespan", "string", "char", "convert", "guid", "int",
              "int16", "int32", "int64", "long", "uint32", "uint64", "double", "float", "single", "decimal", "bool", "boolean", "byte",
              "text.encoding", "regex", "text.regularexpressions.regex", "uri", "version", "bitconverter", "array", "enum", "object",
              "globalization.cultureinfo", "stringcomparison", "consolecolor", "management.automation.wildcardpattern",
              "net.ipaddress", "io.searchoption", "stringsplitoptions", "console", "diagnostics.stopwatch", "net.webutility",
              "web.httputility", "net.servicepointmanager", "net.securityprotocoltype", "runtime.interopservices.runtimeinformation",
              "text.utf8encoding"}
SAFE_NEW = re.compile(r"^(?:system\.)?(?:collections\.[\w.`\[\],]+|text\.stringbuilder|psobject|pscustomobject|object|datetime|timespan|"
                      r"uri|version|guid|random)$", re.I)
STATIC_CALL = re.compile(r"\[\s*([\w.]+)\s*(?:\[[^\]]*\])?\s*\]\s*::", re.I)
TYPE_TRICKS = re.compile(r"^\s*using\s+(?:namespace|assembly|module)\b|\$[\w:]+\s*::|\.GetType\s*\(|\bInvokeReturnAsIs\b|"
                         r"\bInvokeWithContext\b|\[\s*(?:System\.)?type\s*\]|Microsoft\.VisualBasic|-as\s+\[?\s*type\b|"
                         r"\bGetMethod\s*\(|\bGetMember\s*\(|\bCreateInstance\s*\(|"
                         r"\[\s*(?:wmi|wmiclass|wmisearcher|adsi|adsisearcher|ciminstance|cimclass|cimsession|cimtype)\s*\]", re.I | re.M)
NEW_OBJECT = re.compile(r"\bNew-Object\s+(?:-TypeName\s+|-T\w*\s+)?(-ComObject\b|-C\w*\b|['\"]?([\w.`\[\],]+))", re.I)


def check_types(text: str) -> None:
    """Fail closed on .NET the hook cannot follow: a static call on a type outside SAFE_TYPES, using namespace / assembly,
    a type built from a value or taken from GetType(), reflection, and New-Object of a type outside SAFE_NEW."""
    plain = text.replace("`", "")
    if TYPE_TRICKS.search(plain):
        raise Unreadable("type the hook cannot follow")
    for m in STATIC_CALL.finditer(plain):
        name = m.group(1).lower()
        name = name[len("system."):] if name.startswith("system.") else name
        if name not in SAFE_TYPES:
            raise Unreadable("static .NET call")
    for m in NEW_OBJECT.finditer(plain):
        if m.group(1).startswith("-") or not SAFE_NEW.match(m.group(2) or ""):
            raise Unreadable("New-Object of a type the hook cannot follow")


PROVIDER_WORD = re.compile(r"^(?:-\w+:)?(?:Microsoft\.PowerShell\.Core\\)?(?:alias|function|filter|variable)(?::|::)\S*$", re.I)
ENV_WORD = re.compile(r"^(?:-\w+:)?(?:env:|(?:Microsoft\.PowerShell\.Core\\)?Environment::)\S*$", re.I)
MEMBER_WRITE = re.compile(r"\.\s*['\"]?(?:Delete|MoveTo|CopyTo|InvokeMethod|Create|CreateText|AppendText|OpenWrite|Encrypt|Decrypt|"
                          r"Put|Replace(?=\s*\(\s*['\"][^'\"]*['\"]\s*,\s*['\"][^'\"]*['\"]\s*,))['\"]?\s*\(|"
                          r"(?:%|\bforeach(?:-object)?)\s+(?:-m\w*\s+)?['\"]?(?:Delete|MoveTo|CopyTo|InvokeMethod|Create|Put|Encrypt)\b", re.I)
KILL_METHOD = re.compile(r"\.\s*['\"]?(?:Kill|CloseMainWindow|Terminate)['\"]?\s*\(|\.\s*[$(]|"
                         r"(?:%|\bforeach(?:-object)?)\s+(?:-m\w*\s+)?['\"]?(?:Kill|CloseMainWindow|Terminate|[\w]*[*?\[][\w*?\[\]]*)(?=[\s'\";|)}]|$)",
                         re.I)  # $p.Kill(), $p.'Kill'(), $p.$m(), ... | % Kill, % Kil*, ForEach-Object -MemberName Kill
SET_ENV = re.compile(r"SetEnvironmentVariable\s*\(\s*(['\"])(\w+)\1\s*,\s*(?:(['\"])([^'\"$`]*)\3|(\d+))\s*"
                     r"(?:\)|,\s*(?:\[\w.]+\]::)?['\"]?(\w+)['\"]?\s*\))", re.I)
# common parameters every cmdlet takes: (valued, switches)
COMMON_VALUED = {"erroraction": "_ea", "ea": "_ea", "warningaction": "_wa", "wa": "_wa", "informationaction": "_ia", "infa": "_ia",
                 "progressaction": "_pa", "proga": "_pa", "outbuffer": "_ob", "ob": "_ob", "errorvariable": "_var", "ev": "_var",
                 "warningvariable": "_var", "wv": "_var", "informationvariable": "_var", "iv": "_var", "outvariable": "_var", "ov": "_var",
                 "pipelinevariable": "_var", "pv": "_var"}
COMMON_SWITCHES = {"verbose": "_vb", "vb": "_vb", "debug": "_db", "db": "_db"}
VARIABLE_PARAMS = {"errorvariable", "ev", "warningvariable", "wv", "informationvariable", "iv", "outvariable", "ov", "pipelinevariable", "pv"}
VARIABLE_CMDLETS = {"set-variable", "sv", "new-variable", "nv", "clear-variable", "clv", "remove-variable", "rv"}
ENV_OK = {"get-item", "gi", "get-childitem", "gci", "dir", "ls", "get-content", "gc", "cat", "type", "test-path", "write-output", "echo",
          "select-string", "sls", "set-item", "si", "new-item", "ni", "remove-item", "ri", "rm", "del", "erase", "rd", "rmdir"}
# file writers, read as the bash program guard_files knows: (bash name, parameters that name the file, parameters that take a value)
FILE_WRITERS = {
    "set-content": "tee", "sc": "tee", "add-content": "tee", "ac": "tee", "clear-content": "tee", "clc": "tee", "out-file": "tee",
    "tee-object": "tee", "tee": "tee", "new-item": "tee", "ni": "tee", "set-item": "tee", "si": "tee", "copy-item": "cp", "cpi": "cp",
    "copy": "cp", "cp": "cp", "move-item": "mv", "mi": "mv", "move": "mv", "mv": "mv", "remove-item": "rm", "ri": "rm", "rm": "rm",
    "del": "rm", "erase": "rm", "rd": "rm", "rmdir": "rm", "rename-item": "mv", "rni": "mv", "ren": "mv", "export-csv": "tee",
    "export-clixml": "tee", "set-itemproperty": "tee", "sp": "tee", "start-transcript": "tee", "export-alias": "tee", "epal": "tee",
    "export-console": "tee", "export-formatdata": "tee", "export-pssession": "tee", "out-printer": "tee", "clear-item": "tee",
    "cli": "tee", "invoke-webrequest": "tee", "iwr": "tee", "invoke-restmethod": "tee", "irm": "tee", "compress-archive": "tee",
    "expand-archive": "tee", "new-modulemanifest": "tee"}
PATH_PARAMS = ("path", "literalpath", "lp", "pspath", "filepath", "destination", "newname", "name", "outfile", "destinationpath")
NAMED_PATH_ONLY = {"invoke-webrequest", "iwr", "invoke-restmethod", "irm", "compress-archive", "expand-archive", "new-modulemanifest"}
VALUE_PARAMS = ("value", "inputobject", "encoding", "itemtype", "type", "stream", "filter", "include", "exclude", "credential", "width",
                "delimiter", "depth", "variable", "usequotes", "quotefields", "header", "as", "description", "scope", "target",
                "uri", "method", "body", "headers", "contenttype", "compressionlevel", "rootmodule", "moduleversion")
ASSIGN_OP = re.compile(r"(?:\?\?|[+\-*/%])?=(?!=)")


class Word:
    """One argument: its text, whether part of it cannot be read ($var, $(...)), whether it started with a quote, and the
    variable it names when the word is a bare $name / $env:NAME."""

    def __init__(self, text="", dynamic=False, quoted=False, var=None, items=None, group=None):
        self.text, self.dynamic, self.quoted, self.var = text, dynamic, quoted, var
        self.raw = text  # the source text, set by the lexer
        self.splat = False
        self.items = items  # a comma list: the words in it
        self.group = group  # a bare (..), $(..), @(..), {..} or @{..}: (kind, statements)

    def values(self) -> list:
        return [w for item in self.items for w in item.values()] if self.items else [self]

    def __repr__(self):  # pragma: no cover - debugging aid
        return f"Word({self.text!r}, dynamic={self.dynamic})"


class Lexer:
    def __init__(self, text: str):
        for k, v in {**DASHES, **QUOTES}.items():
            text = text.replace(k, v)
        text = PS_SPACE.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))  # a lone CR ends a line too
        self.s, self.i = text, 0
        self.pending: list = []  # groups from $(...), method calls and indexing inside words: read as commands of their own
        self.redirects: list = []  # words that output is redirected to (judged as written files)

    def peek(self, n=0) -> str:
        j = self.i + n
        return self.s[j] if j < len(self.s) else ""

    def statements(self, closer: str = ""):
        """A list of statements up to closer (or the end). A statement is a list of pipeline elements; an element is a dict with
        its words and its raw source text."""
        stmts, pipeline, words, start = [], [], [], self.i

        def end_element():
            nonlocal words, start
            if words:
                # groups read inside these words ($(...), method arguments, indexes, redirection targets) run with this element
                pipeline.append({"words": words, "raw": " ".join(w.raw for w in words), "side": list(self.pending)})
                self.pending.clear()
            words, start = [], self.i

        def end_statement():
            nonlocal pipeline
            end_element()
            if pipeline:
                stmts.append(pipeline)
            pipeline = []

        while True:
            c = self.peek()
            if c == "":
                if closer:
                    raise Unreadable("unclosed group")
                end_statement()
                return stmts
            if c == closer:
                self.i += 1
                end_statement()
                return stmts
            if c in " \t\r":
                self.i += 1
                if not words:
                    start = self.i
                continue
            if c == "`" and self.peek(1) in ("\n", "\r"):
                self.i += 2  # line continuation
                continue
            if c == "\n" or c == ";":
                self.i += 1
                end_statement()
                start = self.i
                continue
            if c == "#":
                self._skip_line()
                continue
            if c == "<" and self.peek(1) == "#":
                j = self.s.find("#>", self.i + 2)
                if j < 0:
                    raise Unreadable("unclosed comment")
                self.i = j + 2
                continue
            if c == "|" and self.peek(1) == "|" or c == "&" and self.peek(1) == "&":
                self.i += 2
                end_statement()
                start = self.i
                continue
            if c == "|":
                self.i += 1
                end_element()
                start = self.i
                continue
            if c == "&":
                self.i += 1
                if not words:
                    words.append(Word("&", quoted=False))  # the call operator
                else:
                    end_statement()  # a trailing & runs the pipeline as a background job
                    start = self.i
                continue
            if c in ")}" and c != closer:
                raise Unreadable("unbalanced")
            if c == "," and words:
                self.i += 1
                self._skip_blanks()
                nxt = self.word()
                prev = words.pop()
                items = (prev.items or [prev]) + [nxt]
                words.append(Word(" ".join(w.text for w in items), any(w.dynamic for w in items), items=items))
                continue
            if c == "-" and self.peek(1) == "-" and self.peek(2) == "%" and (self.peek(3) in ("", " ", "\t", "\n")):
                self.i += 3
                rest = []
                while self.peek() not in ("", "\n", "|"):
                    rest.append(self.peek())
                    self.i += 1
                words.extend(cmd_words("".join(rest)))  # --%: the rest of the line is passed on as it is written
                continue
            op = ASSIGN_OP.match(self.s, self.i)
            if op and len(words) == 1 and words[0].var:
                self.i = op.end()
                words.append(Word(op.group(0)))  # $x=1 with no blanks: the assignment operator
                continue
            redirect = re.compile(r"(?:\d|\*)?>>?(?:&\d)?|<").match(self.s, self.i)
            if redirect:
                self.i = redirect.end()
                if "&" not in redirect.group(0):
                    self._skip_blanks()
                    target = self.word()  # the redirection target
                    if target.group:
                        self.pending.append(target.group[1])
                    if redirect.group(0) != "<":
                        self.redirects.append(target)
                continue
            start_word = self.i
            word = self.word()
            word.raw = self.s[start_word:self.i]
            words.append(word)

    def _skip_line(self):
        while self.peek() not in ("", "\n"):
            self.i += 1

    def _skip_blanks(self):
        while self.peek() in (" ", "\t"):
            self.i += 1

    def group(self, opener: str):
        return self.statements({"(": ")", "{": "}"}[opener])

    def side_group(self, opener: str) -> None:
        """A group whose value the hook does not use (method arguments, an index, $(...)): its commands are still judged."""
        self.pending.append(self.group(opener))

    def word(self) -> Word:
        """One word: bare text, quoted strings, variables and groups glued together."""
        c = self.peek()
        if c in ("(", "{"):
            self.i += 1
            body = self.group(c)
            return self._tail(Word(UNKNOWN, True, group=(c, body)))
        if c == "@" and self.peek(1) in ("(", "{"):
            opener = self.peek(1)
            self.i += 2
            body = self.group(opener)
            return self._tail(Word(UNKNOWN, True, group=("@" + opener, body)))
        if c == "@" and self.peek(1) in ("'", '"') and re.compile(r"[ \t]*\n").match(self.s, self.i + 2):
            return self._tail(self.here_string())
        if c == "@" and re.match(r"[A-Za-z_?]", self.peek(1)):
            m = re.compile(r"@[\w?:]+").match(self.s, self.i)
            self.i = m.end()
            word = Word(UNKNOWN, True)
            word.splat = True  # @args: the arguments are a value the hook cannot read
            return word
        if c == "[":
            depth, j = 0, self.i
            while j < len(self.s):
                depth += {"[": 1, "]": -1}.get(self.s[j], 0)
                j += 1
                if depth == 0:
                    break
            text = self.s[self.i:j]
            self.i = j
            return self._tail(Word(text, True, quoted=True))
        parts, dynamic, quoted, var, first, after_quote = [], False, c in ("'", '"'), None, True, False
        while True:
            c = self.peek()
            if c == "":
                break
            if c in "({" and not first and not dynamic and re.fullmatch(r"[\w-]+", "".join(parts)):
                break  # param(...), if(...), foo(x): a keyword or command, then a group of its own
            if c in "({" and not first:
                # $x.Method(args), a.b(args): a call whose result the hook cannot read; its commands are still judged
                self.i += 1
                self.side_group(c)
                dynamic, var = True, None
                parts.append(UNKNOWN)
                continue
            if c in WORD_END:
                break
            if c == "`":
                nxt = self.peek(1)
                if nxt in ("\n", "\r"):
                    self.i += 2
                    break
                parts.append(self.escape())
            elif c == "'":
                parts.append(self.single_quoted())
            elif c == '"':
                text, dyn = self.double_quoted()
                parts.append(text)
                dynamic = dynamic or dyn
            elif c == "$":
                text, name = self.variable()
                if text is None:
                    parts.append("$")
                    self.i += 1
                else:
                    parts.append(text)
                    dynamic = True
                    if first and ASSIGN_OP.match(self.s, self.i):
                        return Word(text, True, False, name)  # $x=value: statements() reads the operator
                    var = name if first and self.peek() in WORD_END | {""} else None
            else:
                if c in "+-*/%" and (after_quote or self.peek(1) in ("'", '"')):
                    dynamic = True  # 'a'+'b', 'x'*2, "a"-replace...: an expression, not one literal
                parts.append(c)
                self.i += 1
            after_quote = c in ("'", '"')
            first = False
        return Word("".join(parts), dynamic, quoted, var)

    def _tail(self, word: Word) -> Word:
        """Member access or indexing glued to a group or a type: (..).Name, [x]::Method(..)."""
        while self.peek() and self.peek() not in WORD_END:
            c = self.peek()
            if c == "'":
                self.single_quoted()
            elif c == '"':
                self.double_quoted()
            elif c == "[":
                self.word()
            else:
                self.i += 1
            word.dynamic, word.text = True, UNKNOWN
        if self.peek() == "(":
            self.i += 1
            self.side_group("(")
            word.dynamic, word.text = True, UNKNOWN
        return word

    def escape(self) -> str:
        """At a backtick: `u{XXXX} is that character; `0 `a `b `e `f `n `r `t `v are those characters (`r is read as a line end,
        like `n); any other `x is x."""
        m = re.compile(r"`u\{([0-9A-Fa-f]{1,6})\}").match(self.s, self.i)
        if m:
            self.i = m.end()
            code = int(m.group(1), 16)
            if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF or code == 0:
                raise Unreadable("escape")
            return chr(code)
        nxt = self.peek(1)
        self.i += 2
        # `0 is NUL (a native argument ends there: quote() cuts it); `n `r `t ... are those characters, so a string that iex or
        # -Command reads again is split where PowerShell splits it; any other `x is x
        return {"0": "\0", "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "n": "\n", "r": "\n", "t": "\t", "v": "\v"}.get(nxt, nxt)

    def single_quoted(self) -> str:
        self.i += 1
        out = []
        while True:
            c = self.peek()
            if c == "":
                raise Unreadable("unclosed quote")
            self.i += 1
            if c == "'":
                if self.peek() == "'":
                    out.append("'")
                    self.i += 1
                    continue
                return "".join(out)
            out.append(c)

    def double_quoted(self):
        self.i += 1
        out, dynamic = [], False
        while True:
            c = self.peek()
            if c == "":
                raise Unreadable("unclosed quote")
            if c == "`":
                out.append(self.escape())
                continue
            if c == '"':
                self.i += 1
                if self.peek() == '"':
                    out.append('"')
                    self.i += 1
                    continue
                return "".join(out), dynamic
            if c == "$":
                text, _ = self.variable()
                if text is None:
                    out.append("$")
                    self.i += 1
                else:
                    out.append(text)
                    dynamic = True
                continue
            out.append(c)
            self.i += 1

    def here_string(self) -> Word:
        quote = self.peek(1)
        end = "\n" + quote + "@"
        j = self.s.find(end, self.i)
        if j < 0:
            raise Unreadable("unclosed here-string")
        body = self.s[self.s.index("\n", self.i + 2) + 1:j] if j > self.s.index("\n", self.i + 2) else ""
        self.i = j + len(end)
        if quote == "'":
            return Word(body, False, quoted=True)
        inner = Lexer('"' + body.replace('"', '""') + '"')
        inner.pending = self.pending
        text, dynamic = inner.double_quoted()
        return Word(text, dynamic, quoted=True)

    def variable(self):
        """At a $: (bash text for it, (scope, name)) or (None, None) when the $ is plain text. A $(...) subexpression is read as
        commands of its own and stands for an unknown value."""
        nxt = self.peek(1)
        if nxt == "(":
            self.i += 2
            self.side_group("(")
            return UNKNOWN, None
        if nxt == "{":
            j = self.s.find("}", self.i)
            if j < 0:
                raise Unreadable("unclosed variable")
            name = self.s[self.i + 2:j]
            self.i = j + 1
        else:
            m = re.match(r"[A-Za-z_][\w]*(?::[\w]+)?|[?^$_]", self.s[self.i + 1:])
            if not m:
                return None, None
            name = m.group(0)
            self.i += 1 + len(name)
        scope, _, rest = name.rpartition(":")
        if nxt == "{" and (re.search(r"[\\/]", name) or re.fullmatch(r"[A-Za-z]", scope or "-")):
            raise Unreadable("file content through a variable")  # ${C:\dir\file} is the file's content
        if scope.lower() in ("alias", "function", "filter", "variable"):
            raise Unreadable("provider variable")
        if scope.lower() == "env":
            if rest != rest.upper():
                return UNKNOWN, ("env~", rest.upper())  # PORT on Windows, another name elsewhere: fail closed
            return "$" + rest.upper(), ("env", rest.upper())
        if scope.lower() in ("global", "script", "local", "private", "using"):
            name = rest
        elif scope:
            return UNKNOWN, None  # $function:x, $variable:x, a drive path
        clean = re.sub(r"\W", "_", name.lower())
        return "$psv_" + clean, ("var", "psv_" + clean)


def cmd_words(text: str) -> list:
    """Words of a cmd.exe-style line (also what follows --%): double quotes group, ^ escapes, %NAME% and !NAME! are variables."""
    out, cur, quoted, dynamic, i, any_char = [], [], False, False, 0, False
    while i < len(text):
        c = text[i]
        if c == "\\":
            j = i
            while j < len(text) and text[j] == "\\":
                j += 1
            count = j - i
            if j < len(text) and text[j] == '"':
                cur.append("\\" * (count // 2))  # 2n backslashes then a quote: n backslashes and a quote toggle
                if count % 2:
                    cur.append('"')  # 2n+1: n backslashes and a literal quote
                    j += 1
                i, any_char = j, True
                continue
            cur.append("\\" * count)
            i, any_char = j, True
            continue
        if c == '"':
            quoted, any_char = not quoted, True
        elif c == "^" and not quoted and i + 1 < len(text):
            i += 1
            cur.append(text[i])
            any_char = True
        elif c in " \t" and not quoted:
            if cur or any_char:
                out.append(Word("".join(cur), dynamic))
            cur, dynamic, any_char = [], False, False
        else:
            cur.append(c)
            any_char = True
        i += 1
    if cur or any_char:
        out.append(Word("".join(cur), dynamic))
    for w in out:
        new = re.sub(r"%(\w+)%|!(\w+)!", lambda m: "$" + (m.group(1) or m.group(2)).upper(), w.text)
        new = re.sub(r"%[^%\s]+%|![^!\s]+!|%~?\d|%%?~?[A-Za-z]\b", UNKNOWN, new)  # %VAR:~1%, %VAR:a=b%, !VAR:~1!, %1: values the hook cannot read
        if new != w.text:
            w.text, w.dynamic = new, True
    return out


# ------------------------------------------------------------------------------------------------ translation

KEYWORDS_DROP = {"if", "elseif", "else", "while", "for", "foreach", "do", "until", "switch", "try", "catch", "finally", "function",
                 "filter", "workflow", "param", "begin", "process", "end", "dynamicparam", "trap", "class", "enum", "using", "data",
                 "break", "continue"}
KEYWORDS_PASS = {"return", "throw", "exit"}
ALIASES = {"iex": "invoke-expression", "saps": "start-process", "start": "start-process", "spps": "stop-process",
           "kill": "stop-process", "sl": "set-location", "cd": "set-location", "chdir": "set-location", "pushd": "push-location",
           "popd": "pop-location", "icm": "invoke-command", "sal": "set-alias", "nal": "new-alias", "gps": "get-process",
           "ps": "get-process", "si": "set-item", "ni": "new-item", "ri": "remove-item", "rm": "remove-item", "del": "remove-item",
           "erase": "remove-item", "rd": "remove-item", "rmdir": "remove-item", "ii": "invoke-item", "sajb": "start-job",
           "gci": "get-childitem", "dir": "get-childitem", "ls": "get-childitem",
           "powershell_ise": "powershell"}
PRINTERS = {"write-output", "write-host", "write-verbose", "write-warning", "write-error", "write-information", "write-debug",
            "out-host", "out-null", "out-string", "out-default", "format-table", "format-list", "select-object", "sort-object",
            "measure-object", "convertto-json", "convertfrom-json", "write", "echo"}  # print or reshape their input: run nothing
SEARCHERS = {"select-string", "sls", "findstr"}  # search text, like grep
PROCESS_FINDERS = {"get-process", "get-nettcpconnection", "get-netudpendpoint", "get-ciminstance", "get-wmiobject", "gwmi", "gcim",
                   "tasklist", "netstat", "get-counter"}
EXTENSIONS = (".exe", ".cmd", ".bat", ".com")


def program_name(text: str) -> str:
    """The name a command word runs: any directory dropped, lower case, without .exe / .cmd / .bat / .com."""
    base = text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    for ext in EXTENSIONS:
        if base.endswith(ext):
            return base[: -len(ext)]
    return base


def quote(word: Word) -> str:
    text = word.text.split("\0", 1)[0].replace("\\", "/")
    return shlex.quote(text) if text else "''"


def param_name(word: Word):
    """The parameter a -Name or -Name:value word gives (lower case, without the dash), its glued value, or (None, None)."""
    if word.quoted or word.dynamic and not re.match(r"^-[A-Za-z]", word.text) or not re.match(r"^-[A-Za-z][\w-]*(?::|$)", word.text):
        return None, None
    name, sep, value = word.text[1:].partition(":")
    return name.lower(), (Word(value, word.dynamic) if sep else None)


def match_param(name: str, known: dict):
    """The canonical parameter a (possibly abbreviated) name stands for, as PowerShell resolves unique prefixes; None if unknown or
    ambiguous."""
    if name in known:
        return known[name]
    hits = {v for k, v in known.items() if k.startswith(name)}
    return hits.pop() if len(hits) == 1 else None


def bind(args: list, valued: dict, switches: dict, positional: list):
    """Bind cmdlet arguments: {canonical: [Word]} plus switches as {canonical: True}. Unknown parameters make the line unreadable."""
    valued, switches = {**COMMON_VALUED, **valued}, {**COMMON_SWITCHES, **switches}
    known = {**valued, **switches}
    bound, pos, i = {}, 0, 0
    while i < len(args):
        name, glued = param_name(args[i])
        if name is not None:
            canon = match_param(name, known)
            if canon is None:
                raise Unreadable("unknown parameter")
            if canon in switches.values() and canon not in valued.values():
                bound[canon] = True
            elif glued is not None:
                bound[canon] = glued.values() if glued.items else [glued]
            elif i + 1 < len(args):
                bound[canon] = args[i + 1].values()
                i += 1
            else:
                raise Unreadable("missing value")
        else:
            if pos >= len(positional):
                bound.setdefault("_rest", []).extend(args[i].values())
            else:
                bound[positional[pos]] = args[i].values()
                pos += 1
        i += 1
    return bound


def blind(stmts) -> None:
    """Every variable inside a script block becomes a value the hook cannot read: the block may run as a function, a loop body or
    a remote command, where param(...), $_ , $args and $input hold whatever it is given."""
    for pipeline in stmts:
        for element in pipeline:
            for w in element["words"]:
                for item in (w.items or [w]):
                    if "$psv_" in item.text or "$" in item.text and item.dynamic:
                        item.text = re.sub(r"\$psv_\w+", lambda m: UNKNOWN, item.text)
                    if item.group:
                        blind(item.group[1])


def link_target(args: list):
    """The -Target / -Value of New-Item -ItemType SymbolicLink / HardLink / Junction, or None for any other New-Item."""
    flat = [v for a in args for v in a.values()]
    kind, target = None, None
    for i, w in enumerate(flat):
        name, glued = param_name(w)
        value = glued or (flat[i + 1] if i + 1 < len(flat) else None)
        if name and ("itemtype".startswith(name) or name == "type") and value is not None:
            kind = value.text.lower()
        elif name and (("target".startswith(name) and len(name) >= 2) or "value".startswith(name)) and value is not None:
            target = value
    if kind in ("symboliclink", "hardlink", "junction") or kind and kind.startswith(("sym", "hard", "junc")):
        return target if target is not None else Word(UNKNOWN, True)
    return None


def literal_join_path(word: Word):
    """The path a group word (Join-Path A B ...) stands for when every part is a literal, else None."""
    if not word.group or word.group[0] != "(" or len(word.group[1]) != 1 or len(word.group[1][0]) != 1:
        return None
    words = word.group[1][0][0]["words"]
    if not words or words[0].text.lower() != "join-path" or len(words) < 3:
        return None
    parts, i, rest = [], 0, words[1:]
    while i < len(rest):
        name, glued = param_name(rest[i])
        if name is not None:
            if not any(p.startswith(name) for p in ("path", "childpath", "additionalchildpath", "literalpath")):
                return None
            value = glued or (rest[i + 1] if i + 1 < len(rest) else None)
            if value is None:
                return None
            parts.append(value)
            i += 1 if glued else 2
            continue
        parts.append(rest[i])
        i += 1
    if not parts or any(w.group or w.items or (w.dynamic and re.search(r"\$(?!(?:[A-Z_][A-Z0-9_]*))", w.text)) for w in parts):
        return None  # only literals and $ENV values
    return "/".join(p.text.replace("\\", "/").rstrip("/") for p in parts)


def glob_regex(name: str) -> str:
    body = re.escape(program_name(name)).replace(r"\*", ".*").replace(r"\?", ".")
    return "^" + body + r"\b"  # no "$" anchor: the guards read a "$" as a value they cannot resolve


def hash_pairs(body) -> list:
    """(KEY, value Word or None when it cannot be read) for each entry of a @{ ... } literal: KEY = value, KEY='value', KEY= value."""
    pairs = []
    for pipeline in body:
        for element in pipeline:
            words = element["words"]
            texts = [w.text for w in words]
            at = next((i for i, t in enumerate(texts) if "=" in t), None)
            if at is None or any(w.dynamic for w in words[:at]):
                raise Unreadable("hashtable entry")
            head, _, tail = texts[at].partition("=")
            key = (" ".join(texts[:at]) + head).strip().strip("'\"")
            rest = words[at + 1:]
            if tail:
                value = None if words[at].dynamic or rest else Word(tail)
            else:
                value = rest[0] if len(rest) == 1 and not rest[0].dynamic else None
            pairs.append((key, value))
    return pairs


class Translator:
    def __init__(self, cwd: str):
        self.cwd = cwd
        self.from_bash = False
        self.counts: dict = {}  # variable -> how many assignments the lines name (RR-58 class rule 1)
        self.stack: list = []
        self.aliases: dict = {}
        self.out: list = []
        self.depth = 0
        self.block = 0  # > 0 while reading a script block or group: what it sets may not run, or may end with its scope
        self.assigned: set = set()
        self.values: dict = {}  # variable -> the literal it holds, or None when unknown
        self.texts: list = []  # every PowerShell or cmd line read (the line itself, iex strings, child lines)

    def child(self, read, text: str) -> None:
        """Read the line a child process (cmd /c, powershell -Command) runs. Its environment variables, directory and aliases end
        with it: names it sets are unset afterwards (a launcher after it is then judged on the default port, fail closed), and
        the directory is set back."""
        before, cwd, stack, aliases = len(self.out), self.cwd, list(self.stack), dict(self.aliases)
        read(text)
        names = set(re.findall(r"(?:^|; )export '?([A-Za-z_]\w*)=", " ; ".join(self.out[before:])))
        self.out += ["unset " + shlex.quote(n) for n in sorted(names)]
        if self.cwd != cwd:
            self.out.append("cd " + shlex.quote(cwd))
        self.cwd, self.stack, self.aliases = cwd, stack, aliases

    # -------------------------------------------------------------------------------------------- statements

    def run(self, text: str) -> None:
        self.depth += 1
        if self.depth > 8:
            raise Unreadable("too deep")
        self.texts.append(text)
        for m in re.finditer(r"\$(?:\{)?(?:(\w+):)?(\w+)\}?\s*(?:\?\?|[+\-*/%])?=(?!=)", text):
            scope = (m.group(1) or "").lower()
            key = ("env", m.group(2).upper()) if scope == "env" else ("var", "psv_" + m.group(2).lower())
            self.counts[key] = self.counts.get(key, 0) + (2 if scope in ("global", "script", "local", "private", "using") else 1)
        if MEMBER_WRITE.search(text):
            raise Unreadable("member call that deletes, moves or starts something")
        if HIDDEN_EXECUTION.search(text):
            raise Unreadable("hidden execution")
        check_types(text)
        lexer = Lexer(text)
        stmts = lexer.statements()
        self.block += 1
        for pending in lexer.pending:
            self.statements(pending)
        self.block -= 1
        self.statements(stmts)
        for target in lexer.redirects:
            if not target.dynamic or target.text != "$psv_null":
                self.out.append("tee " + quote(target))  # > FILE writes FILE
        self.depth -= 1

    def statements(self, stmts) -> None:
        for pipeline in stmts:
            segments = []
            for k, element in enumerate(pipeline):
                for side in element.get("side", ()):
                    self.block += 1
                    self.statements(side)
                    self.block -= 1
                words = element["words"]
                if k == 0 and len(words) > 1 and words[1].text in ("=", "+=", "-=", "*=", "/=", "??=") and words[0].items:
                    for item in words[0].items:  # $a, $b = ...: every target becomes a value the hook cannot read
                        if item.var:
                            self.forget(item.var)
                if k == 0 and len(element["words"]) > 1 and element["words"][1].text in ("=", "+=", "-=", "*=", "/=", "??=") \
                        and not element["words"][1].quoted and element["words"][0].var:
                    self.assignment(element, pipeline[1:])
                    segments = None
                    break
                piped = k > 0
                segments.append(self.element(element, piped, feeds=k < len(pipeline) - 1))
            if segments:
                parts = [s for s in segments if s]
                if parts:
                    self.out.append(" | ".join(parts))

    def nested(self, words) -> None:
        """Read the groups inside these words ((..), $(..), {..}, @(..), @{..}) as commands of their own."""
        for w in words:
            for item in w.values() if w.items else [w]:
                if item.group:
                    kind, body = item.group
                    if kind == "{":
                        blind(body)  # a script block runs later, with its own parameters, $_ and $args
                    self.block += 1
                    if kind == "@{":
                        self.hashtable(body)
                    else:
                        self.statements(body)
                    self.block -= 1

    def hashtable(self, body) -> None:
        """A @{ ... } literal: the groups in its values are read as commands; a value that is a bare word is a command too."""
        for pipeline in body:
            for element in pipeline:
                words = element["words"]
                self.nested(words)
                at = next((i for i, w in enumerate(words) if "=" in w.text and not w.quoted), None)
                value = words[at + 1:] if at is not None else words
                if value and not value[0].quoted and not value[0].dynamic and not value[0].group \
                        and not re.fullmatch(r"[+-]?[\d.]+", value[0].text):
                    self.statements([[{"words": value, "raw": " ".join(w.raw for w in value)}]])

    def assignment(self, element, rest_pipeline) -> None:
        words = element["words"]
        target, op, value = words[0], words[1].text, words[2:]
        for k, w in enumerate(value[:-1]):
            if w.var and value[k + 1].text in ("=", "+=", "-=", "*=", "/=", "??="):
                self.forget(w.var)  # $x = $y = value sets $y too
        self.nested(value)
        scope, name = target.var
        text = UNKNOWN
        if self.block:
            pass  # set inside a block, loop or child scope: it may not run, or may not outlive the block
        elif scope == "var" and self.counts.get((scope, name), 0) > 1:
            pass  # assigned more than once, or with a scope modifier: the value at any point is not one literal
        elif op == "=" and len(value) == 1 and not value[0].dynamic and not rest_pipeline and not value[0].items and not value[0].group \
                and (re.fullmatch(r"'[^']*'|\"[^\"$`]*\"", value[0].raw) or re.fullmatch(r"[+-]?[\d_]+", value[0].text)):
            text = value[0].text
        elif value and not value[0].quoted and not value[0].dynamic and not value[0].group and not re.fullmatch(r"[+-]?[\d.]+", value[0].text) \
                and value[0].text not in ("-not", "!"):
            # $x = git push ...: the command runs
            self.statements([[{"words": value, "raw": element["raw"]}, *rest_pipeline]])
        elif rest_pipeline:
            self.statements([rest_pipeline])
        prefix = "export " if scope.startswith("env") else ""
        if scope == "env~":
            text = UNKNOWN
        self.assigned.add((scope, name))
        self.values[(scope, name)] = None if text == UNKNOWN else text
        self.out.append(prefix + shlex.quote(f"{name}={text}"))

    def forget(self, var) -> None:
        """A variable set in a way the hook does not follow: from here on its value cannot be read."""
        scope, name = var
        self.assigned.add(var)
        self.values[var] = None
        self.out.append(("export " if scope.startswith("env") else "") + shlex.quote(f"{name}={UNKNOWN}"))

    def forget_all(self) -> None:
        for var in sorted(self.assigned):
            self.forget(var)

    def element(self, element, piped: bool, feeds: bool = False) -> str:
        words = list(element["words"])
        raw = element["raw"]
        if words and words[0].text.lower() == "foreach" and len(words) > 1 and words[1].group and words[1].group[1]:
            loop = words[1].group[1][0][0]["words"]
            if loop and loop[0].var:
                self.forget(loop[0].var)  # foreach ($x in ...): the loop sets $x, before its body runs
        self.nested(words)
        extra = ""
        if KILL_METHOD.search(raw):
            extra = "xargs kill"
        m = SET_ENV.search(raw)
        if m and m.group(6) and m.group(6).lower() in ("user", "machine"):
            pass  # User or Machine writes the stored environment, not this process's
        elif m and m.group(6) and m.group(6).lower() != "process":
            raise Unreadable("environment target")
        elif m:
            self.out.append("export " + shlex.quote(f"{m.group(2).upper()}={m.group(4) if m.group(4) is not None else m.group(5)}"))
        elif re.search(r"SetEnvironmentVariable", raw, re.I):
            raise Unreadable("environment write")
        if not words:
            return extra
        first = words[0]
        if first.text in ("&", ".") and not first.quoted and not first.dynamic:
            words = words[1:]
            if not words:
                raise Unreadable("call of nothing")
            if words[0].group and words[0].group[0] == "{":
                return extra  # & { ... }: the block was read above
            return self.command(words, piped) or extra
        if re.search(r"\[ref\]|\.\s*(?:set_)?Value\b|\bPSVariable\b|\$ExecutionContext\.SessionState", raw, re.I):
            self.forget_all()  # [ref], $v.Value = ..., .set_Value(...): a variable changed in a way the hook does not follow
        if first.quoted or first.dynamic or first.group or re.fullmatch(r"[+-]?[\d.,_]+(?:[kmgtp]b)?", first.text, re.I) \
                or first.text.startswith(("-", "!", "[", "@")):
            if feeds:
                # 'path' | Get-Content: the value goes down the pipeline; echo it so the rules see the path (or $PSX)
                shown = " ".join(quote(x) if not (x.dynamic or x.group) else "'$PSX'" for w in words for x in w.values())
                return f"echo {shown}" + (f" | {extra}" if extra else "")
            return extra  # an expression, not a command
        low = first.text.lower()
        if low in KEYWORDS_DROP:
            # the keyword, a function or class name, and its ( ) and { } groups were read above; a command after them is judged:
            # param($b) git push origin $b
            rest = words[1:]
            if low in ("function", "filter", "workflow", "class", "enum", "configuration") and rest and not rest[0].group:
                rest = rest[1:]
            while rest and rest[0].group:
                rest = rest[1:]
            if rest:
                return self.element({"words": rest, "raw": " ".join(w.raw for w in rest)}, piped) or extra
            return extra
        if low in KEYWORDS_PASS:
            return self.element({"words": words[1:], "raw": raw}, piped) if len(words) > 1 else extra
        result = self.command(words, piped)
        return f"{result} | {extra}" if result and extra else (result or extra)

    # -------------------------------------------------------------------------------------------- commands

    def command(self, words, piped: bool) -> str:
        if words[0].dynamic or words[0].quoted and "$" in words[0].text:
            return " ".join(quote(w) for w in words)  # the program is a value the hook cannot read: the guards treat it as unsure
        name = program_name(words[0].text)
        for _ in range(10):
            if name in self.aliases:
                target = self.aliases[name]
                name = program_name(target)
                continue
            break
        canon = ALIASES.get(name, name)
        args = words[1:]
        if any(a.text == "--" and not a.quoted and not a.items for a in args):
            at = next(i for i, a in enumerate(args) if a.text == "--" and not a.quoted and not a.items)
            for a in args[at + 1:]:
                for v in a.values():
                    v.quoted = True  # after --, every word is a positional value, never a parameter (R9-01)
            args = args[:at] + args[at + 1:]
        flat = [v for a in args for v in a.values()]
        if any(w.splat for w in flat):
            raise Unreadable("splatted arguments")
        for w in flat:
            joined = literal_join_path(w)
            if joined is not None:
                w.text, w.dynamic = joined, False  # (Join-Path app main.py): a literal path
            if "$psv_" in w.text:  # $f = 'README.md'; Get-Content $f: judge the literal
                w.text = re.sub(r"\$psv_\w+", lambda m: self.values.get(("var", m.group(0)[1:])) or m.group(0), w.text)
                w.dynamic = "$" in w.text or bool(w.group)
            if w.dynamic and re.search(r"(?<![$\w{:])env:", w.raw, re.I):
                raise Unreadable("environment name built from a value")  # gci ("Env:ANTH" + "ROPIC..."), "Env:A$('_')B"
        if canon in ("get-variable", "gv") or canon in ("tee-object", "tee") and any(
                (param_name(a)[0] or "x").startswith("va") for a in flat):
            self.forget_all()  # Get-Variable hands out the variable itself; Tee-Object -Variable sets one
        from_bash, self.from_bash = self.from_bash, False
        if canon in SHELL_PROGRAMS and not from_bash and any('"' in w.text for w in flat):
            raise Unreadable("quote inside a child shell's argument")  # Windows PowerShell 5.1 passes it on unescaped
        for i, a in enumerate(flat):
            pname, glued = param_name(a)
            if pname in VARIABLE_PARAMS:  # -OutVariable x and the like set $x
                target = glued or (flat[i + 1] if i + 1 < len(flat) else None)
                if target is None or target.dynamic:
                    self.forget_all()
                else:
                    self.forget(("var", "psv_" + re.sub(r"\W", "_", target.text.lstrip("+").lower())))
        if canon in VARIABLE_CMDLETS:
            names = [a for a in flat if param_name(a)[0] is None]
            if not names or names[0].dynamic:
                self.forget_all()
            else:
                for n in names[0].values():
                    self.forget(("var", "psv_" + re.sub(r"\W", "_", n.text.lower())))
            return ""
        if any(PROVIDER_WORD.match(a.text) for a in [words[0], *flat]):
            raise Unreadable("provider drive")  # New-Item alias:g, Set-Item function:f ...
        if any(ENV_WORD.match(a.text) for a in flat) and canon not in ENV_OK:
            raise Unreadable("environment drive write")  # Set-Content env:X, Rename-Item env:X, Copy-Item env:A env:B ...
        handler = getattr(self, "do_" + canon.replace("-", "_"), None)
        if handler is not None:
            return handler(args, piped)
        if canon in FILE_WRITERS:
            return self.file_writer(canon, args, piped)
        if canon in PROCESS_FINDERS:
            return " ".join(["pgrep", *map(quote, flat)])
        if canon in PRINTERS:
            return " ".join(["echo", *map(quote, flat)])
        if canon in SEARCHERS:
            return " ".join(["grep", *map(quote, flat)])
        word0 = words[0].text.replace("\\", "/")
        directory = word0.rsplit("/", 1)[0] + "/" if "/" in word0 else ""
        return " ".join([shlex.quote(directory + name), *map(quote, flat)])

    def do_new_object(self, args, piped):
        """New-Object binds -TypeName wherever it stands (-ArgumentList first, -TypeName:T, abbreviations, positional)."""
        bound = bind(args, {"typename": "type", "argumentlist": "args", "args": "args", "comobject": "com", "property": "prop"},
                     {"strict": "strict"}, ["type", "args"])
        if bound.get("com"):
            raise Unreadable("COM object")
        kind = (bound.get("type") or [None])[0]
        if kind is None or kind.dynamic or not SAFE_NEW.match(kind.text.replace("`", "")):
            raise Unreadable("New-Object of a type the hook cannot follow")  # R9-03
        return ""

    def do_invoke_expression(self, args, piped):
        bound = bind(args, {"command": "command"}, {}, ["command"])
        values = bound.get("command") or []
        if not values or any(v.dynamic for v in values) or bound.get("_rest"):
            raise Unreadable("invoke-expression of an unknown string")
        self.run(" ".join(v.text for v in values))
        return ""

    def do_invoke_command(self, args, piped):
        return self._job(args)

    def do_start_job(self, args, piped):
        return self._job(args)

    def do_start_threadjob(self, args, piped):
        return self._job(args)

    def _job(self, args):
        flat = [v for a in args for v in a.values()]
        for i, a in enumerate(flat):
            name, glued = param_name(a)
            if name and "filepath".startswith(name) and len(name) >= 2:
                target = glued or (flat[i + 1] if i + 1 < len(flat) else None)
                if target is None:
                    raise Unreadable("missing file")
                return "pwsh " + quote(target)
        if any(a.dynamic and not a.group for a in flat):
            raise Unreadable("script block from a variable")
        return ""

    def do_invoke_item(self, args, piped):
        bound = bind(args, {"path": "path", "literalpath": "path", "lp": "path", "pspath": "path"}, {"whatif": "whatif", "confirm": "confirm"},
                     ["path"])
        if bound.get("whatif"):
            return ""
        return " ; ".join(quote(p) for p in bound.get("path") or []) or ""

    def do_start_process(self, args, piped):
        valued = {"filepath": "filepath", "pspath": "filepath", "path": "filepath", "argumentlist": "args", "args": "args",
                  "workingdirectory": "wd", "verb": "verb", "windowstyle": "ws", "redirectstandardoutput": "rso", "rso": "rso",
                  "redirectstandarderror": "rse", "rse": "rse", "redirectstandardinput": "rsi", "rsi": "rsi", "credential": "cred",
                  "environment": "env"}
        switches = {"nonewwindow": "nnw", "nnw": "nnw", "wait": "wait", "passthru": "passthru", "usenewenvironment": "une",
                    "loaduserprofile": "lup", "lup": "lup", "whatif": "whatif", "confirm": "confirm"}
        bound = bind(args, valued, switches, ["filepath", "args"])
        if bound.get("whatif"):
            return ""
        program = (bound.get("filepath") or [None])[0]
        if program is None:
            raise Unreadable("start-process without a program")
        argv = []
        for value in bound.get("args", []) + bound.get("_rest", []):
            argv += cmd_words(value.text) if not value.dynamic else [value]
        prefix = []
        if bound.get("une"):
            prefix.append("env -i")
        for env_word in bound.get("env", []):
            if not env_word.group or env_word.group[0] != "@{":
                raise Unreadable("environment from a variable")
            for key, value in hash_pairs(env_word.group[1]):
                prefix.append(shlex.quote(f"{key.upper()}={value.text if value is not None else UNKNOWN}"))
        line = " ".join([*prefix, self.command([program, *argv], False)])
        for target in bound.get("rsi", []):
            line = f"cat {quote(target)} ; {line}"  # -RedirectStandardInput FILE is read
        for target in bound.get("rso", []) + bound.get("rse", []):
            line = f"{line} ; tee {quote(target)}"  # -RedirectStandardOutput / -Error FILE is written
        wd = bound.get("wd")
        if wd:
            back = shlex.quote(self.cwd)
            return f"cd {quote(wd[0])} ; {line} ; cd {back}"
        return line

    def do_stop_process(self, args, piped):
        valued = {"id": "id", "processname": "name", "name": "name", "inputobject": "input"}
        switches = {"force": "force", "passthru": "passthru", "whatif": "whatif", "confirm": "confirm"}
        try:
            bound = bind(args, valued, switches, ["id"])
        except Unreadable:
            return "killall5"
        if bound.get("whatif"):
            return ""
        parts = []
        ids = bound.get("id", []) + bound.get("_rest", [])
        if ids:
            parts.append("kill " + " ".join(quote(i) for i in ids))
        for name in bound.get("name", []):
            parts.append("pkill -i " + (quote(name) if name.dynamic else shlex.quote(glob_regex(name.text))))
        if bound.get("input"):
            parts.append("kill " + " ".join(quote(i) for i in bound["input"]))
        if not parts:
            return "xargs kill"  # the processes come down the pipeline
        return " ; ".join(parts)

    def do_taskkill(self, args, piped):
        flat = [v for a in args for v in a.values()]
        parts, i = [], 0
        while i < len(flat):
            opt = re.sub(r"^//", "/", flat[i].text.lower())  # Git Bash spells /F as //F
            value = flat[i + 1] if i + 1 < len(flat) else None
            if opt in ("/pid", "-pid") and value is not None:
                parts.append("kill " + quote(value))
                i += 1
            elif opt in ("/im", "-im") and value is not None:
                parts.append("pkill -i " + (quote(value) if value.dynamic else shlex.quote(glob_regex(value.text))))
                i += 1
            elif opt in ("/fi", "-fi", "/s", "/u", "/p"):
                return "killall5"  # a filter or another machine: the hook cannot tell which processes
            i += 1
        return " ; ".join(parts) or "killall5"

    def do_tskill(self, args, piped):
        flat = [v for a in args for v in a.values() if not v.text.startswith("/")]
        if not flat:
            return "killall5"
        target = flat[0]
        if target.dynamic:
            return "pkill " + quote(target)
        return ("kill " + shlex.quote(target.text)) if target.text.isdigit() else "pkill -i " + shlex.quote(glob_regex(target.text))

    def do_wmic(self, args, piped):
        text = " ".join(v.text for a in args for v in a.values()).lower()
        return "killall5" if re.search(r"\b(?:delete|terminate)\b", text) else ""

    def do_remove_ciminstance(self, args, piped):
        return "killall5"  # removing a Win32_Process instance ends that process

    def do_remove_wmiobject(self, args, piped):
        return "killall5"

    def do_rcim(self, args, piped):
        return "killall5"

    def do_set_location(self, args, piped):
        bound = bind(args, {"path": "path", "literalpath": "path", "lp": "path", "pspath": "path", "stackname": "stack"},
                     {"passthru": "passthru"}, ["path"])
        target = (bound.get("path") or [None])[0]
        if bound.get("stack"):
            raise Unreadable("location stack the hook does not follow")
        if target is None:
            return ""
        if self.block or target.dynamic:
            raise Unreadable("directory change the hook cannot follow")
        plain = re.sub(r"^(?:Microsoft\.PowerShell\.Core\\)?FileSystem::", "", target.text, flags=re.I)
        if "::" in plain:
            raise Unreadable("provider location")
        target = Word(plain, target.dynamic, target.quoted)
        if not target.dynamic:
            self.cwd = os.path.normpath(os.path.join(self.cwd, target.text.replace("\\", "/")))
        return "cd " + quote(target)

    def do_push_location(self, args, piped):
        if any((param_name(v)[0] or "").startswith("st") for a in args for v in a.values()):
            raise Unreadable("location stack the hook does not follow")
        self.stack.append(self.cwd)
        return self.do_set_location(args, piped)

    def do_pop_location(self, args, piped):
        if args:
            raise Unreadable("location stack the hook does not follow")
        if self.block:
            raise Unreadable("directory change the hook cannot follow")
        if not self.stack:
            return ""
        self.cwd = self.stack.pop()
        return "cd " + shlex.quote(self.cwd)

    def do_set_alias(self, args, piped):
        bound = bind(args, {"name": "name", "value": "value", "description": "d", "option": "o", "scope": "s"},
                     {"force": "f", "passthru": "p", "whatif": "w", "confirm": "c"}, ["name", "value"])
        name, value = (bound.get("name") or [None])[0], (bound.get("value") or [None])[0]
        if name is None or value is None or name.dynamic or value.dynamic:
            raise Unreadable("alias from a variable")
        self.aliases[program_name(name.text)] = value.text
        return ""

    def do_new_alias(self, args, piped):
        return self.do_set_alias(args, piped)

    def _env_item(self, args, remove: bool, canon: str = "set-item", piped: bool = False):
        flat = [v for a in args for v in a.values()]
        path = next((a for a in flat if re.match(r"^env:", a.text, re.I)), None)
        if path is None and any(a.dynamic for a in flat if param_name(a)[0] is None or a.group):
            # Remove-Item ('env:RENEWALS_' + 'PORT'): the path may be any variable
            for var in sorted(v for v in self.assigned if v[0].startswith("env")):
                self.forget(var)
            rest = self.file_writer("remove-item" if remove else canon, args, piped)
            return "unset PORT RENEWALS_PORT" + (f" ; {rest}" if rest else "")
        if path is None:
            return self.file_writer("remove-item" if remove else canon, args, piped)
        name = path.text.split(":", 1)[1].strip("/\\").upper()
        if path.dynamic or not re.fullmatch(r"\w+", name):
            raise Unreadable("environment name the hook cannot read")  # env:P*, env:$x
        params = [param_name(a)[0] for a in flat if param_name(a)[0] is not None]
        plain_form = all(pn in ("path", "value", "force") for pn in params) and canon != "new-item" or \
            canon == "new-item" and all(pn in ("path", "value", "force") for pn in params) and "force" in params
        if self.block or (not remove and not plain_form) or remove and any(pn not in ("path", "literalpath", "force") for pn in params):
            self.forget(("env", name))  # -WhatIf, an ambiguous -v, New-Item of a name that exists, a block: it may not change
            return ""
        if remove:
            return "unset " + shlex.quote(name)
        others = [a for a in flat if a is not path]
        value = UNKNOWN
        for i, a in enumerate(others):
            pname, glued = param_name(a)
            if pname and "value".startswith(pname):
                v = glued or (others[i + 1] if i + 1 < len(others) else None)
                value = v.text if v is not None and not v.dynamic else UNKNOWN
                break
        else:
            positional = [a for a in others if param_name(a)[0] is None]
            if positional:
                value = positional[0].text if not positional[0].dynamic else UNKNOWN
        return "export " + shlex.quote(f"{name}={value}")

    def file_writer(self, canon: str, args: list, piped: bool = False) -> str:
        out = self._file_writer(canon, args, piped)
        return " ; ".join(out)

    def expand(self, word: Word) -> list:
        """A path word and, when it holds a wildcard (PowerShell -Path expands * ? [ ]), every existing file it matches; on Windows
        the lower-case spelling too (its file names ignore case)."""
        out = [word]
        if not word.dynamic and re.search(r"[*?\[]", word.text):
            import glob
            base = os.path.join(self.cwd, word.text.replace("\\", "/"))
            out += [Word(m) for m in glob.glob(base)]
        if os.name == "nt" and word.text != word.text.lower():
            out.append(Word(word.text.lower(), word.dynamic))
        return out

    def _file_writer(self, canon: str, args: list, piped: bool = False) -> list:
        """Set-Content, Out-File, Copy-Item, Move-Item, Remove-Item ... as tee / cp / mv / rm of the files they name, for guard_files.
        A comma list of paths keeps every path; for cp the destination comes last (the one file cp writes)."""
        named: dict = {}
        positional: list = []
        i = 0
        while i < len(args):
            name, glued = param_name(args[i])
            if name is not None:
                hit = next((p for p in PATH_PARAMS if p == name or len(name) >= 2 and p.startswith(name)), None)
                skip = any(v == name or len(name) >= 2 and v.startswith(name) for v in VALUE_PARAMS) or name in COMMON_VALUED
                value = (glued.values() if glued is not None else (args[i + 1].values() if i + 1 < len(args) else None))
                if hit and value is not None:
                    key = {"literalpath": "path", "lp": "path", "pspath": "path", "filepath": "path", "outfile": "path",
                           "destinationpath": "path"}.get(hit, hit)
                    named.setdefault(key, []).extend(value)
                if (hit or skip) and glued is None:
                    i += 1
            else:
                positional.append(args[i].values())
            i += 1
        program = FILE_WRITERS[canon]
        if canon in NAMED_PATH_ONLY:
            positional = []  # Invoke-WebRequest URI, Expand-Archive source: only -OutFile / -DestinationPath name a written file
        first = named.get("path") or (positional[0] if positional else [])
        if canon in ("new-item", "ni") and link_target(args) is not None:
            target, place = link_target(args), (first or [Word(UNKNOWN, True)])
            return [f"ln -s {quote(target)} {quote(p)}" for p in place]  # a link to git counts as a copy of git (BP-03)
        if any("$PSX" in w.text or "$psv_" in w.text for w in [*first, *named.get("destination", []), *named.get("newname", [])]):
            raise Unreadable("written path the hook cannot read")  # Set-Content $p, Remove-Item $_ ... (class rule 1 and 6)
        if piped and not first:
            # Get-Item tests/x | Remove-Item, | Rename-Item -NewName y, | Set-Item -Value v: the file comes down the pipeline
            raise Unreadable("file writer fed by the pipeline")
        second = named.get("destination") or named.get("newname") or (positional[1] if len(positional) > 1 and "path" not in named
                                                                         else positional[0] if "path" in named and positional else [])
        if program == "cp":
            paths = [*first, *second]
        elif program == "mv":
            if canon in ("rename-item", "rni", "ren") and first and second:
                folder = first[0].text.replace("\\", "/").rsplit("/", 1)[0] + "/" if "/" in first[0].text.replace("\\", "/") else ""
                second = [Word(folder + w.text, w.dynamic or first[0].dynamic) for w in second]
            paths = [*first, *second]
        else:
            paths = list(first)
            name_part = named.get("name")
            if canon in ("new-item", "ni") and name_part:
                base = first[0] if first else Word(".")
                paths += [Word(base.text.rstrip("/\\") + "/" + n.text, base.dynamic or n.dynamic) for n in name_part]
        if program == "cp":
            # sources, then the destination last: guard_files judges the last cp operand (the one written), guard_key every one
            sources = " ".join(quote(x) for x in first)
            return [f"cp {sources} {quote(d)}".replace("  ", " ") for p in second for d in self.expand(p)] or (["cp " + sources] if first else [])
        paths = [x for p in paths for x in self.expand(p)]
        return [" ".join([program, *map(quote, paths)])] if paths else []

    def do_get_content(self, args, piped):
        """Get-Content: with no path and input from the pipeline it reads the files it is handed, like xargs cat."""
        flat = [v for a in args for v in a.values()]
        valued = ("encoding", "totalcount", "head", "first", "tail", "last", "readcount", "delimiter", "stream", "filter", "include",
                  "exclude", "credential") + tuple(COMMON_VALUED)
        operands, i = [], 0
        while i < len(flat):
            name, glued = param_name(flat[i])
            if name is None:
                operands.append(flat[i])
            elif glued is None and any(v == name or len(name) >= 2 and v.startswith(name) for v in valued):
                i += 1
            elif glued is None and name in ("path", "literalpath", "lp", "pspath") and i + 1 < len(flat):
                operands.append(flat[i + 1])
                i += 1
            i += 1
        if piped and not operands:
            return "xargs cat"
        return " ".join(["cat", *map(quote, operands)])

    def do_get_childitem(self, args, piped):
        """Get-ChildItem as ls, or as find with -Recurse / -Depth, over the paths it names (so the key rules see a listing that a
        pipe could hand to a reader)."""
        flat = [v for a in args for v in a.values()]
        valued = ("path", "literalpath", "lp", "pspath", "filter", "include", "exclude", "depth", "attributes") + tuple(COMMON_VALUED)
        operands, recurse, i = [], False, 0
        while i < len(flat):
            name, glued = param_name(flat[i])
            if name is None:
                operands.append(flat[i])
            else:
                recurse = recurse or name.startswith("r") or name.startswith("dep")
                if glued is None and any(v == name or len(name) >= 2 and v.startswith(name) for v in valued):
                    if name in ("path", "literalpath", "lp", "pspath") or len(name) >= 2 and "literalpath".startswith(name):
                        operands.append(flat[i + 1]) if i + 1 < len(flat) else None
                    i += 1
                elif glued is not None and name in ("path", "literalpath", "lp", "pspath"):
                    operands.append(glued)
            i += 1
        return " ".join(["find" if recurse else "ls", *map(quote, operands)])

    def _stat(self, args, piped):
        """Test-Path, Get-Item, Resolve-Path, Get-FileHash, Get-ItemProperty: they look at the paths they name, like ls."""
        flat = [v for a in args for v in a.values()]
        operands = [w for i, w in enumerate(flat) if param_name(w)[0] is None and not (i and (param_name(flat[i - 1])[0] or "") in
                    ("algorithm", "a", "pathtype", "type", "name", "filter", "include", "exclude", "relativebasepath", "credential",
                     "erroraction", "ea"))]
        if piped and not operands:
            return "xargs ls"
        return " ".join(["ls", *map(quote, operands)])

    def do_test_path(self, args, piped):
        return self._stat(args, piped)

    def do_get_item(self, args, piped):
        return self._stat(args, piped)

    def do_gi(self, args, piped):
        return self._stat(args, piped)

    def do_resolve_path(self, args, piped):
        return self._stat(args, piped)

    def do_rvpa(self, args, piped):
        return self._stat(args, piped)

    def do_format_hex(self, args, piped):
        return self._stat(args, piped)

    def do_fhx(self, args, piped):
        return self._stat(args, piped)

    def do_split_path(self, args, piped):
        return self._stat(args, piped)

    def do_get_filehash(self, args, piped):
        return self._stat(args, piped)

    def do_get_itemproperty(self, args, piped):
        return self._stat(args, piped)

    def do_gp(self, args, piped):
        return self._stat(args, piped)

    def do_gc(self, args, piped):
        return self.do_get_content(args, piped)

    def do_type(self, args, piped):
        return self.do_get_content(args, piped)

    def do_set_item(self, args, piped):
        return self._env_item(args, False, "set-item", piped)

    def do_new_item(self, args, piped):
        return self._env_item(args, False, "new-item", piped)

    def do_remove_item(self, args, piped):
        return self._env_item(args, True, "remove-item", piped)

    def do_cmd(self, args, piped):
        flat = [v for a in args for v in a.values()]
        for i, a in enumerate(flat):
            low = a.text.lower()
            if low in ("/c", "/k", "/r") or re.match(r"^/[ckr]\S", low):
                rest = ([Word(a.text[2:], a.dynamic)] if len(a.text) > 2 else []) + flat[i + 1:]
                if any(w.dynamic for w in rest):
                    raise Unreadable("cmd line from a variable")
                self.child(self.cmd_line, " ".join(w.text for w in rest))
                return ""
            if not low.startswith("/"):
                break
        raise Unreadable("cmd reads its commands from stdin")

    def cmd_line(self, text: str) -> None:
        """A cmd.exe line: & && || | separate commands; set NAME=value, cd /d, start, call and nested programs are read."""
        if re.search(r"(?:^|[\s&|(@])for\s", text, re.I) and re.search(r"\bin\s*\(", text, re.I):
            m = re.match(r"\s*@?\s*for\s+(.*?)\s*(%%?~?\w)\s+in\s*\((.*)\)\s*do\s+(.*)$", text, re.I | re.S)
            if not m:
                raise Unreadable("cmd for loop the hook cannot read")  # R9-06: fail closed for any other for shape
            options, _, items, body = m.groups()
            items, usebackq = items.strip(), "usebackq" in options.lower()
            if "/f" in options.lower():
                if items[:1] == "'" and items[-1:] == "'" and not usebackq or items[:1] == "`" and items[-1:] == "`" and usebackq:
                    self.cmd_line(items[1:-1].replace("^", ""))  # for /f ... in ('command'): it runs
                elif items[:1] == '"' and items[-1:] == '"' and not usebackq:
                    pass  # a literal string
                elif items[:1] in ("'", "`", '"'):
                    raise Unreadable("cmd for /f set the hook cannot read")
                else:
                    self.out.append("cat " + " ".join(shlex.quote(x.strip('"')) for x in items.split()))  # for /f ... in (files)
            self.cmd_line(body)  # the do body runs, with %a a value the hook cannot read
            return
        parts, cur, quoted, i = [], [], False, 0
        while i < len(text):
            c = text[i]
            if c == '"':
                quoted = not quoted
            elif c == "^" and not quoted and i + 1 < len(text):
                cur.append(text[i:i + 2])
                i += 2
                continue
            elif c in "&|" and not quoted:
                parts.append("".join(cur))
                cur = []
                i += 2 if text[i + 1:i + 2] == c else 1
                continue
            elif c in "()" and not quoted:
                c = " "  # ( ... ) groups commands
            cur.append(c)
            i += 1
        parts.append("".join(cur))
        for part in parts:
            part = re.sub(r"^\s*@", "", part)  # @command: the same command, not echoed
            for target in re.findall(r'\d?>>?\s*("[^"]*"|[^\s"&|<>]+)', part):
                self.out.append("tee " + shlex.quote(target.strip('"').replace("\\", "/")))  # >FILE, 2>FILE: written
            part = re.sub(r'\d?>>?\s*("[^"]*"|[^\s"&|<>]+)', " ", part)
            loop = re.match(r"\s*for\b(.*?)\bdo\b(.*)$", part, re.I | re.S)
            if loop:
                inner = re.search(r"\(\s*'([^']*)'\s*\)|\(\s*`([^`]*)`\s*\)", loop.group(1))
                if inner:
                    self.cmd_line((inner.group(1) or inner.group(2)).replace("^", ""))  # for /f ... in ('command'): it runs
                self.cmd_line(loop.group(2))  # the do body runs, with %p a value the hook cannot read
                continue
            words = cmd_words(part.strip())
            if not words:
                continue
            low = words[0].text.lower()
            if low == "set" and len(words) > 1:
                body = " ".join(w.text for w in words[1:])
                if body.lower().startswith(("/a", "/p")):
                    name = re.split(r"[\s=]", body[2:].strip(), maxsplit=1)[0]
                    self.out.append("export " + shlex.quote(f"{name.upper()}={UNKNOWN}"))
                elif "=" not in body:
                    self.out.append("set")  # set PREFIX prints every variable that starts with PREFIX, values included
                elif "=" in body:
                    name, value = part.strip()[3:].lstrip().strip('"').split("=", 1)
                    if re.fullmatch(r"[A-Za-z_]\w*", name):  # "set PORT =1" names the variable "PORT ", not PORT
                        value = value.rstrip().rstrip('"') if "$" not in value and "%" not in value else UNKNOWN
                        self.out.append("export " + shlex.quote(f"{name.upper()}={value}"))
                continue
            if low == "mklink":
                plain = [w for w in words[1:] if not w.text.startswith("/")]
                if len(plain) == 2:
                    self.out.append(f"ln -s {quote(plain[1])} {quote(plain[0])}")  # mklink LINK TARGET
                else:
                    raise Unreadable("mklink the hook cannot read")
                continue
            if low == "cd" or low == "chdir" or low == "pushd":
                target = [w for w in words[1:] if w.text.lower() != "/d"]
                if target:
                    self.out.append(self.do_set_location(target[:1], False))
                continue
            if low == "start":
                rest, start_dir = words[1:], None
                if rest and rest[0].text == "":
                    rest = rest[1:]
                while rest and rest[0].text.startswith("/"):
                    opt = rest[0].text.lower()
                    if opt in ("/d", "/affinity", "/node") and len(rest) > 1:
                        start_dir = rest[1] if opt == "/d" else start_dir
                        rest = rest[2:]
                        continue
                    if opt.startswith("/d") and len(opt) > 2:
                        start_dir = Word(rest[0].text[2:], rest[0].dynamic)
                    rest = rest[1:]
                if start_dir is not None and rest:
                    if start_dir.dynamic:
                        raise Unreadable("start directory the hook cannot read")
                    self.out += ["cd " + quote(start_dir), self.command(rest, False), "cd " + shlex.quote(self.cwd)]
                    continue
                words = rest
            elif low == "call":
                words = words[1:]
            if words:
                self.out.append(self.command(words, False))

    def do_powershell(self, args, piped):
        return self._pwsh(args)

    def do_pwsh(self, args, piped):
        return self._pwsh(args)

    def _pwsh(self, args):
        flat = [v for a in args for v in a.values()]
        for w in flat:
            # pwsh takes --command and /command like -command: only words in parameter position, never a path such as /repo/x
            if not w.quoted and re.fullmatch(r"(?:--|/)[A-Za-z][\w-]*(?::\S*)?", w.text) and "/" not in w.text[1:]:
                w.text = "-" + w.text.lstrip("-/")
            if param_name(w)[0] is None and not w.text.startswith("-"):
                break  # the command text or the script starts here
        wd = None
        for i, w in enumerate(flat):
            pname, glued = param_name(w)
            if pname is None and i and param_name(flat[i - 1])[0] is None:
                break
            if pname in ("workingdirectory", "wd") or (pname and len(pname) >= 2 and pname.startswith("wo") and "workingdirectory".startswith(pname)):
                wd = glued or (flat[i + 1] if i + 1 < len(flat) else None)
                if wd is None or wd.dynamic:
                    raise Unreadable("working directory the hook cannot read")
                break

        def in_dir(read):
            def go(text):
                if wd is not None:
                    self.out.append(self.do_set_location([wd], False))
                read(text)
            return go
        valued = ("executionpolicy", "ex", "ep", "windowstyle", "w", "inputformat", "if", "outputformat", "of", "o",
                  "workingdirectory", "wd", "version", "v", "configurationname", "config", "settingsfile", "psconsolefile",
                  "custompipename")
        i = 0
        while i < len(flat):
            a = flat[i]
            name, glued = param_name(a)
            if name is None:
                if a.text.lower().endswith(".ps1"):
                    return " ".join(["pwsh", *map(quote, flat[i:])])
                rest = flat[i:]
                break
            if name in ("command", "c") or ("command".startswith(name) and len(name) >= 2) or name in ("commandwithargs", "cwa"):
                rest = ([glued] if glued else []) + flat[i + 1:]
                break
            if name in ("e", "ec", "en") or (len(name) >= 3 and "encodedcommand".startswith(name)):
                value = glued or (flat[i + 1] if i + 1 < len(flat) else None)
                if value is None or value.dynamic:
                    raise Unreadable("encoded command")
                try:
                    decoded = base64.b64decode(value.text, validate=True).decode("utf-16-le")
                except (ValueError, UnicodeDecodeError) as exc:
                    raise Unreadable("encoded command") from exc
                self.child(in_dir(self.run), decoded)
                return ""
            if name in ("file", "f") or (len(name) >= 2 and "file".startswith(name)):
                target = glued or (flat[i + 1] if i + 1 < len(flat) else None)
                if target is None or target.text == "-":
                    raise Unreadable("script from stdin")
                return " ".join(["pwsh", quote(target), *map(quote, flat[i + 2:])])
            if any(name == v or (len(name) >= 2 and v.startswith(name) and len(v) > 3) for v in valued) and glued is None:
                i += 2
                continue
            i += 1
        else:
            raise Unreadable("powershell reads its commands from stdin")
        if not rest or rest[0].text == "-":
            raise Unreadable("powershell reads its commands from stdin")
        if any(w.dynamic for w in rest):
            raise Unreadable("command from a variable")
        self.child(in_dir(self.run), " ".join(w.text for w in rest))
        return ""

    def do_py(self, args, piped):
        flat = [v for a in args for v in a.values()]
        if flat and flat[0].text in ("-0", "-0p", "--list", "--list-paths", "-h", "--help"):
            return "true"  # py -0p lists the installed Pythons
        while flat and re.fullmatch(r"-[23](?:\.\d+)?(?:t)?(?:-(?:32|64|arm64))?|-V:\S+|--list|-0p?", flat[0].text):
            flat = flat[1:]
        return " ".join(["python", *map(quote, flat)])


def translate(command: str, cwd: str) -> str:
    """The bash-style line for a PowerShell command line. Raises Unreadable when part of it cannot be read."""
    t = Translator(cwd)
    t.run(command)
    return " ; ".join(s for s in t.out if s)
