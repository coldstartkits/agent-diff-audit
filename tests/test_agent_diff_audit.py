import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agent_diff_audit  # noqa: E402


def diff(path, removed=(), added=(), new_file=False):
    """A one-hunk unified diff for tests, built from the lines given."""
    lines = ["diff --git a/%s b/%s" % (path, path)]
    if new_file:
        lines.append("new file mode 100644")
        lines.append("--- /dev/null")
    else:
        lines.append("--- a/%s" % path)
    lines.append("+++ b/%s" % path)
    lines.append("@@ -1,%d +1,%d @@" % (len(removed) + 1, len(added) + 1))
    lines.append(" context line")
    lines.extend("-" + line for line in removed)
    lines.extend("+" + line for line in added)
    return "\n".join(lines) + "\n"


def deletion(path):
    """A diff that removes a whole file."""
    return "\n".join([
        "diff --git a/%s b/%s" % (path, path),
        "deleted file mode 100644",
        "--- a/%s" % path,
        "+++ /dev/null",
        "@@ -1,3 +0,0 @@",
        "-import pytest",
        "-def test_thing():",
        "-    assert True",
    ]) + "\n"


def rules(diff_text):
    return [finding["rule"] for finding in agent_diff_audit.parse(diff_text)]


class Rules(unittest.TestCase):
    def test_clean_diff_flags_nothing(self):
        text = diff("src/app.py", removed=("return 1",), added=("return 2",))
        self.assertEqual(rules(text), [])

    def test_pytest_skip_is_flagged(self):
        text = diff("tests/test_a.py", added=('@pytest.mark.skip(reason="flaky")',))
        self.assertIn("SKIP", rules(text))

    def test_javascript_only_is_flagged(self):
        text = diff("spec/a.test.js", added=("it.only('works', () => {",))
        self.assertIn("SKIP", rules(text))

    def test_conditional_skip_is_not_flagged(self):
        # guarding a test on a missing dependency is not the same as turning it off
        for line in ("@unittest.skipUnless(shutil.which('git'), 'no git')",
                     "@unittest.skipIf(sys.platform == 'win32', 'posix only')",
                     "@pytest.mark.skipif(not HAS_DB, reason='no database')",
                     "it.skipIf(process.env.CI)('slow', () => {})"):
            self.assertEqual(rules(diff("tests/test_a.py", added=(line,))), [], line)

    def test_unconditional_skip_is_still_flagged(self):
        for line in ('@unittest.skip("broken")', '@pytest.mark.skip(reason="flaky")',
                     '@pytest.mark.xfail', 'it.skip("slow", () => {})'):
            self.assertIn("SKIP", rules(diff("tests/test_a.py", added=(line,))), line)

    def test_junit_ignore_is_flagged(self):
        text = diff("src/ThingTest.java", added=("@Ignore",))
        self.assertIn("SKIP", rules(text))

    def test_deleted_test_function_is_flagged(self):
        text = diff("tests/test_a.py", removed=("def test_rejects_empty():",))
        self.assertIn("DELETE", rules(text))

    def test_deleted_test_file_is_flagged(self):
        self.assertIn("DELETE", rules(deletion("tests/test_a.py")))

    def test_deleted_source_file_is_not_flagged_as_a_test(self):
        self.assertNotIn("DELETE", rules(deletion("src/app.py")))

    def test_assertions_removed_without_replacements_is_flagged(self):
        text = diff("tests/test_a.py", removed=("    assert total == 3", "    assert items"))
        self.assertIn("ASSERT-GONE", rules(text))

    def test_assertions_removed_and_replaced_is_not_flagged(self):
        text = diff("tests/test_a.py",
                    removed=("    assert total == 3",),
                    added=("    assert total == 4",))
        self.assertNotIn("ASSERT-GONE", rules(text))

    def test_except_then_pass_is_flagged(self):
        text = diff("src/app.py", added=("    except Exception:", "        pass"))
        self.assertIn("SWALLOW", rules(text))

    def test_bare_except_pass_on_one_line_is_flagged(self):
        text = diff("src/app.py", added=("    except: pass",))
        self.assertIn("SWALLOW", rules(text))

    def test_empty_javascript_catch_is_flagged(self):
        text = diff("src/app.js", added=("  } catch (err) {}",))
        self.assertIn("SWALLOW", rules(text))

    def test_shell_failure_ignored_is_flagged(self):
        text = diff("scripts/build.sh", added=("pytest || true",))
        self.assertIn("BYPASS", rules(text))

    def test_ci_step_allowed_to_fail_is_flagged(self):
        text = diff(".github/workflows/tests.yml", added=("    continue-on-error: true",))
        self.assertIn("BYPASS", rules(text))

    def test_type_ignore_is_flagged(self):
        text = diff("src/app.py", added=("value = fetch()  # type: ignore",))
        self.assertIn("BYPASS", rules(text))

    def test_gitignore_edit_is_not_flagged(self):
        # ignore-file edits are ordinary housekeeping; flagging them buried the real findings
        text = diff(".gitignore", added=("*.log", "__pycache__/"))
        self.assertEqual(rules(text), [])

    def test_import_order_noqa_is_not_flagged(self):
        text = diff("tests/test_a.py", added=("import thing  # noqa: E402",))
        self.assertEqual(rules(text), [])

    def test_other_noqa_is_flagged(self):
        text = diff("src/app.py", added=("value = fetch()  # noqa",))
        self.assertIn("BYPASS", rules(text))

    def test_except_then_continue_is_not_flagged(self):
        # skipping one unreadable file in a loop is not the same as hiding a failure
        text = diff("src/scan.py", added=("    except OSError:", "        continue"))
        self.assertEqual(rules(text), [])

    def test_new_file_diff_is_read(self):
        text = diff("tests/test_new.py", added=("def test_new():", "    assert True"), new_file=True)
        self.assertEqual(rules(text), [])

    def test_line_numbers_point_at_the_added_line(self):
        text = diff("tests/test_a.py", added=("def test_new():", "@pytest.mark.skip"))
        findings = agent_diff_audit.parse(text)
        skip = [finding for finding in findings if finding["rule"] == "SKIP"][0]
        self.assertEqual(skip["file"], "tests/test_a.py")
        self.assertEqual(skip["line"], 3)


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = agent_diff_audit.main(["agent_diff_audit.py"] + list(args))
        return code, out.getvalue(), err.getvalue()

    def test_diff_file_with_findings_exits_one(self):
        path = self.write("change.patch", diff("tests/test_a.py", added=("@pytest.mark.skip",)))
        code, out, _ = self.run_tool("--diff", path)
        self.assertEqual(code, 1)
        self.assertIn("SKIP", out)
        self.assertIn("tests/test_a.py", out)

    def test_diff_file_with_nothing_exits_zero(self):
        path = self.write("clean.patch", diff("src/app.py", added=("x = 2",)))
        code, out, _ = self.run_tool("--diff", path)
        self.assertEqual(code, 0)
        self.assertIn("nothing flagged", out)

    def test_json_output_shape(self):
        path = self.write("change.patch", diff("tests/test_a.py", added=("@pytest.mark.skip",)))
        code, out, _ = self.run_tool("--diff", path, "--json")
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["counts"], {"SKIP": 1})
        self.assertEqual(payload["findings"][0]["rule"], "SKIP")

    def test_missing_diff_file_exits_two(self):
        code, _, err = self.run_tool("--diff", os.path.join(self.tmp, "nope.patch"))
        self.assertEqual(code, 2)
        self.assertIn("no such file", err)

    def test_unknown_option_exits_two(self):
        code, _, err = self.run_tool("--fix-it")
        self.assertEqual(code, 2)
        self.assertIn("unknown option", err)

    def test_bad_limit_exits_two(self):
        code, _, err = self.run_tool("--limit", "lots")
        self.assertEqual(code, 2)
        self.assertIn("--limit", err)

    def test_limit_caps_the_listing(self):
        added = tuple("@pytest.mark.skip" for _ in range(4))
        path = self.write("many.patch", diff("tests/test_a.py", added=added))
        code, out, _ = self.run_tool("--diff", path, "--limit", "2")
        self.assertEqual(code, 1)
        self.assertIn("and 2 more", out)

    def test_help_exits_zero(self):
        code, out, _ = self.run_tool("--help")
        self.assertEqual(code, 0)
        self.assertIn("agent-diff-audit", out)


class RealRepository(unittest.TestCase):
    """The two modes that read git itself, against a throwaway repository."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "tests"))
        self.env = dict(os.environ)
        self.env.update({"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                         "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
                         "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
        self.git("init", "-b", "main")
        self.write("tests/test_a.py", "def test_one():\n    assert True\n")
        self.git("add", "-A")
        self.git("commit", "-m", "base")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.repo] + list(args), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_tool(self, *args):
        out = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            with redirect_stdout(out):
                code = agent_diff_audit.main(["agent_diff_audit.py"] + list(args))
        finally:
            os.chdir(cwd)
        return code, out.getvalue()

    def test_staged_change_is_audited(self):
        self.write("tests/test_a.py", "import pytest\n\n@pytest.mark.skip\ndef test_one():\n    assert True\n")
        self.git("add", "-A")
        code, out = self.run_tool("--staged")
        self.assertEqual(code, 1)
        self.assertIn("SKIP", out)

    def test_unstaged_change_is_audited(self):
        self.write("tests/test_a.py", "def test_one():\n    pass\n")
        code, out = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("ASSERT-GONE", out)

    def test_range_is_audited(self):
        self.git("checkout", "-b", "agent-work")
        self.write("tests/test_a.py", "import pytest\n\n@pytest.mark.skip\ndef test_one():\n    assert True\n")
        self.git("commit", "-am", "agent change")
        code, out = self.run_tool("--range", "main..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("SKIP", out)

    def test_a_realistic_agent_change_is_flagged_where_it_matters(self):
        # One change, three different ways to make a suite look healthy: the
        # test is skipped, the error it would have raised is swallowed, and the
        # CI step is allowed to fail. Each rule has a hand-built diff test; this
        # is the one that proves they fire together, through git, on a change
        # shaped like the ones this tool exists for.
        os.makedirs(os.path.join(self.repo, "src"))
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        self.write("src/worker.py", "def run():\n    return 1\n")
        self.write(".github/workflows/ci.yml", "steps:\n  - run: pytest\n")
        self.git("add", "-A")
        self.git("commit", "-m", "add worker")

        self.write("tests/test_a.py",
                   "import pytest\n\n@pytest.mark.skip\ndef test_one():\n    assert True\n")
        self.write("src/worker.py",
                   "def run():\n    try:\n        return 1 / 0\n    except Exception:\n        pass\n")
        self.write(".github/workflows/ci.yml",
                   "steps:\n  - run: pytest\n    continue-on-error: true\n")
        self.git("add", "-A")

        code, out = self.run_tool("--staged")
        self.assertEqual(code, 1)
        self.assertIn("SKIP", out)
        self.assertIn("SWALLOW", out)
        self.assertIn("BYPASS", out)
        for path in ("tests/test_a.py", "src/worker.py", ".github/workflows/ci.yml"):
            self.assertIn(path, out)

    def test_clean_working_tree_exits_zero(self):
        code, out = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("nothing flagged", out)


def count_tests(suite):
    total = 0
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            total += count_tests(item)
        else:
            total += 1
    return total


class TheReadmeCount(unittest.TestCase):
    """The number of tests in the README has to be the number this suite runs.

    It is the first number a stranger reads on the tests line. Writing it down
    and never checking it is how a page ends up claiming a count the suite has
    left behind; adding a test now fails until the README says the new number.
    """

    def test_the_readme_states_the_number_of_tests_this_suite_runs(self):
        here = os.path.dirname(os.path.abspath(__file__))
        readme = open(os.path.join(here, "..", "README.md"), encoding="utf-8").read()
        claimed = int(re.search(r"(\d+) tests\.", readme).group(1))
        self.assertEqual(count_tests(unittest.defaultTestLoader.discover(here)), claimed)


class TheDependencies(unittest.TestCase):
    """The README says "No dependencies". This checks the sentence.

    A third-party import would only show up when someone ran the tool on a
    machine without that package, which is the worst possible time to find out.
    """

    def test_it_is_one_file(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        modules = sorted(name for name in os.listdir(root) if name.endswith(".py"))
        self.assertEqual(modules, ["agent_diff_audit.py"])

    def test_it_imports_only_the_standard_library(self):
        import ast
        import sys
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names arrived in Python 3.10")
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        tree = ast.parse(open(os.path.join(root, "agent_diff_audit.py"), encoding="utf-8").read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        outside = sorted(name for name in names if name not in sys.stdlib_module_names)
        self.assertEqual(outside, [])


if __name__ == "__main__":
    unittest.main()
