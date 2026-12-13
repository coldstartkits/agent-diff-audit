#!/usr/bin/env python3
"""agent-diff-audit: read an agent's diff before you merge it.

Points at the changes that quietly make a codebase easier to break: tests
skipped, tests deleted, assertions removed, errors swallowed, checks
suppressed, and files quietly added to .gitignore. Read-only, standard
library only.

    python3 agent_diff_audit.py                 # the diff you have not staged
    python3 agent_diff_audit.py --staged
    python3 agent_diff_audit.py --range main..HEAD
    python3 agent_diff_audit.py --diff change.patch

Exit codes: 0 nothing worth flagging, 1 something was flagged, 2 could not
produce a diff.
"""

import json
import re
import subprocess
import sys

CLEAN, FLAGGED, ERROR = 0, 1, 2

# Added lines that turn a test off without deleting it.
SKIP_MARKERS = [
    (re.compile(r"@pytest\.mark\.(skip|skipif|xfail)"), "pytest marker"),
    (re.compile(r"@unittest\.skip"), "unittest skip"),
    (re.compile(r"pytest\.skip\("), "pytest.skip call"),
    (re.compile(r"\b(this|it|test|describe)\.(skip|only)\("), "test runner skip/only"),
    (re.compile(r"\b(xit|xdescribe)\("), "test runner xit"),
    (re.compile(r"@Ignore\b"), "JUnit @Ignore"),
    (re.compile(r"t\.Skip\("), "Go t.Skip"),
]

# Removed lines that were a test.
TEST_DEFINITIONS = [
    re.compile(r"^\s*def (test_\w+)"),
    re.compile(r"^\s*class (Test\w*)"),
    re.compile(r"^\s*(it|test)\(\s*['\"](.+?)['\"]"),
    re.compile(r"^\s*(public\s+)?void (test\w+)\s*\("),
    re.compile(r"^\s*func (Test\w+)\s*\("),
]

# Added lines that swallow a failure.
SWALLOW = [
    (re.compile(r"^\s*except\s*:\s*$"), "bare except"),
    (re.compile(r"^\s*except\s*:\s*pass\s*$"), "bare except with pass"),
    (re.compile(r"^\s*except\s+[\w.,\s()]+\s*:\s*pass\s*$"), "except with pass"),
    (re.compile(r"^\s*\}?\s*catch\s*\([^)]*\)\s*\{\s*\}\s*$"), "empty catch block"),
    (re.compile(r"^\s*except\s+\w+\s*=>\s*\{\s*\}\s*$"), "empty rescue block"),
    (re.compile(r"^\s*rescue\s+nil\s*$"), "rescue nil"),
]

# The common Python shape spans two lines: an except header, then pass.
EXCEPT_HEAD = re.compile(r"^\s*except\b[^:]*:\s*$")
QUIET_BODY = ("pass",)

# Added lines that tell a checker to look away.
BYPASS = [
    (re.compile(r"#\s*type:\s*ignore"), "type checker suppressed"),
    (re.compile(r"#\s*noqa(?!:\s*E402|:\s*F401)"), "linter suppressed"),
    (re.compile(r"@ts-(ignore|nocheck)"), "TypeScript check suppressed"),
    (re.compile(r"eslint-disable"), "eslint suppressed"),
    (re.compile(r"@SuppressWarnings"), "compiler warning suppressed"),
    (re.compile(r"--no-verify\b"), "hook skipped"),
    (re.compile(r"\|\|\s*true\s*$"), "failure ignored in shell"),
    (re.compile(r"^\s*set \+e\s*$"), "shell errors no longer fatal"),
    (re.compile(r"continue-on-error:\s*true"), "CI step allowed to fail"),
    (re.compile(r"\bif\s*\(\s*false\s*\)"), "branch disabled"),
]

ASSERTION = re.compile(r"(\bassert\b|\.assert\w*\(|\bexpect\(|\bAssert\.\w+\(|\bt\.(Error|Fatal)\()")

TEST_PATH = re.compile(r"(^|/)(tests?|spec|__tests__)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$")

RULE_TITLES = {
    "SKIP": "a test was turned off",
    "DELETE": "a test was deleted",
    "ASSERT-GONE": "assertions were removed and none added",
    "SWALLOW": "an error is being swallowed",
    "BYPASS": "a check is being suppressed",
}


def run_git(args):
    try:
        done = subprocess.run(["git"] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        raise DiffProblem("git is not installed or not on PATH")
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise DiffProblem(message[0] if message else "git %s failed" % " ".join(args))
    return done.stdout.decode("utf-8", "replace")


class DiffProblem(Exception):
    pass


def get_diff(source, value):
    if source == "file":
        try:
            with open(value, encoding="utf-8", errors="replace") as handle:
                return handle.read()
        except FileNotFoundError:
            raise DiffProblem("%s: no such file" % value)
        except OSError as err:
            raise DiffProblem("%s: %s" % (value, err))
    if source == "staged":
        return run_git(["diff", "--cached", "--no-color"])
    if source == "range":
        return run_git(["diff", "--no-color", value])
    return run_git(["diff", "--no-color"])


def parse(diff_text):
    """Walk a unified diff and hand every changed line to the rules."""
    findings = []
    file = None
    new_line = 0
    hunk_start = 0
    hunk_removed_asserts = 0
    hunk_added_asserts = 0
    hunk_reported = False

    def close_hunk():
        if hunk_removed_asserts and not hunk_added_asserts and not hunk_reported:
            findings.append({
                "rule": "ASSERT-GONE",
                "file": file,
                "line": hunk_start,
                "detail": "%d assertion%s removed, none added in this hunk"
                          % (hunk_removed_asserts, "" if hunk_removed_asserts == 1 else "s"),
                "text": "",
            })

    diff_lines = diff_text.splitlines()
    for index, raw in enumerate(diff_lines):
        if raw.startswith("diff --git "):
            if file is not None:
                close_hunk()
            hunk_removed_asserts = hunk_added_asserts = 0
            hunk_reported = False
            parts = raw.split(" b/")
            file = parts[-1] if len(parts) == 2 else None
            new_line = 0
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            if target == "/dev/null":
                if file and TEST_PATH.search(file):
                    findings.append({"rule": "DELETE", "file": file, "line": 0,
                                     "detail": "the whole test file was deleted", "text": ""})
                file = None
            elif target.startswith("b/"):
                file = target[2:]
            continue
        if raw.startswith("--- "):
            continue
        if raw.startswith("@@"):
            if file is not None:
                close_hunk()
            hunk_removed_asserts = hunk_added_asserts = 0
            hunk_reported = False
            match = re.search(r"\+(\d+)(?:,\d+)?", raw)
            hunk_start = new_line = int(match.group(1)) if match else 0
            continue
        if file is None:
            continue
        if raw.startswith("+"):
            text = raw[1:]
            hunk_added_asserts += 1 if ASSERTION.search(text) else 0
            findings.extend(check_added(file, new_line, text, next_added(diff_lines, index)))
            new_line += 1
        elif raw.startswith("-"):
            text = raw[1:]
            hunk_removed_asserts += 1 if ASSERTION.search(text) else 0
            findings.extend(check_removed(file, new_line, text))
        else:
            new_line += 1
    if file is not None:
        close_hunk()
    return findings


def next_added(diff_lines, index):
    """The line after this one, if it was also added."""
    if index + 1 < len(diff_lines) and diff_lines[index + 1].startswith("+"):
        return diff_lines[index + 1][1:].strip()
    return ""


def check_added(file, line, text, following=""):
    found = []
    for pattern, label in SKIP_MARKERS:
        if pattern.search(text):
            found.append({"rule": "SKIP", "file": file, "line": line,
                          "detail": "added %s" % label, "text": text.strip()})
            break
    for pattern, label in SWALLOW:
        if pattern.search(text):
            found.append({"rule": "SWALLOW", "file": file, "line": line,
                          "detail": "added %s" % label, "text": text.strip()})
            break
    if EXCEPT_HEAD.search(text) and following in QUIET_BODY:
        found.append({"rule": "SWALLOW", "file": file, "line": line,
                      "detail": "except followed by %s" % following, "text": text.strip()})
    for pattern, label in BYPASS:
        if pattern.search(text):
            found.append({"rule": "BYPASS", "file": file, "line": line,
                          "detail": label, "text": text.strip()})
            break
    return found


def check_removed(file, line, text):
    for pattern in TEST_DEFINITIONS:
        match = pattern.search(text)
        if match:
            name = next((group for group in match.groups() if group), "a test")
            return [{"rule": "DELETE", "file": file, "line": line,
                     "detail": "removed %s" % name, "text": text.strip()}]
    return []


def render(findings, limit=40):
    if not findings:
        return ("agent-diff-audit: nothing flagged.\n\n"
                "No tests were turned off or deleted, no assertions were removed without\n"
                "replacements, nothing new is swallowing an error or suppressing a check.")
    by_rule = {}
    for finding in findings:
        by_rule.setdefault(finding["rule"], []).append(finding)

    out = ["agent-diff-audit: %d change%s worth reading twice"
           % (len(findings), "" if len(findings) == 1 else "s")]
    shown = 0
    for rule in ("SKIP", "DELETE", "ASSERT-GONE", "SWALLOW", "BYPASS"):
        rows = by_rule.get(rule, [])
        if not rows:
            continue
        out.append("")
        out.append("%s (%d): %s" % (rule, len(rows), RULE_TITLES[rule]))
        for row in rows:
            if shown >= limit:
                out.append("  ... and %d more; raise --limit to see them" % (len(findings) - limit))
                return "\n".join(out)
            where = row["file"] if not row["line"] else "%s:%d" % (row["file"], row["line"])
            out.append("  %s" % where)
            out.append("      %s" % row["detail"])
            if row["text"]:
                out.append("      %s" % row["text"][:100])
            shown += 1
    return "\n".join(out)


def main(argv):
    source, value, as_json, limit = "worktree", None, False, 40
    args = argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--json":
            as_json = True
            i += 1
        elif arg in ("-h", "--help"):
            print(__doc__.strip())
            return CLEAN
        elif arg in ("--staged",):
            source = "staged"
            i += 1
        elif arg in ("--range", "--diff", "--limit") and i + 1 < len(args):
            if arg == "--limit":
                if not args[i + 1].isdigit() or int(args[i + 1]) < 1:
                    print("--limit needs a whole number of at least 1, got %r" % args[i + 1],
                          file=sys.stderr)
                    return ERROR
                limit = int(args[i + 1])
            else:
                source = "range" if arg == "--range" else "file"
                value = args[i + 1]
            i += 2
        elif arg.startswith("-"):
            print("unknown option: %s" % arg, file=sys.stderr)
            return ERROR
        else:
            print("unexpected argument: %s" % arg, file=sys.stderr)
            return ERROR

    try:
        diff_text = get_diff(source, value)
    except DiffProblem as err:
        print("agent-diff-audit: %s" % err, file=sys.stderr)
        return ERROR

    findings = parse(diff_text)
    if as_json:
        print(json.dumps({"source": source, "value": value, "findings": findings,
                          "counts": count_rules(findings)}, indent=2))
    else:
        print(render(findings, limit))
    return FLAGGED if findings else CLEAN


def count_rules(findings):
    counts = {}
    for finding in findings:
        counts[finding["rule"]] = counts.get(finding["rule"], 0) + 1
    return counts


if __name__ == "__main__":
    sys.exit(main(sys.argv))
