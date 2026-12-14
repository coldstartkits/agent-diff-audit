# agent-diff-audit

![tests](https://github.com/coldstartkits/agent-diff-audit/actions/workflows/tests.yml/badge.svg)

An agent hands you a diff that makes the suite green. Before you merge it, check that it did not get there by turning the failing test off.

For anyone reviewing code they did not type, from an assistant, a contractor or a very productive colleague. Reviewing a diff properly takes an hour; the five changes that quietly make a codebase easier to break take a second to point at, and they are the ones that pass review because everything still looks green.

```
python3 agent_diff_audit.py                # the diff you have not staged
python3 agent_diff_audit.py --staged
python3 agent_diff_audit.py --range main..HEAD
python3 agent_diff_audit.py --diff change.patch
```

```
agent-diff-audit: 3 changes worth reading twice

SKIP (1): a test was turned off
  tests/test_upload.py:5
      added pytest marker
      @pytest.mark.skip(reason="flaky in CI")

DELETE (1): a test was deleted
  tests/test_upload.py:12
      removed test_rejects_empty
      def test_rejects_empty():

SWALLOW (1): an error is being swallowed
  src/upload.py:6
      except followed by pass
      except Exception:
```

Exit codes: `0` nothing flagged, `1` something was flagged, `2` no diff could be produced. `--json` for machines, `--limit N` to cap the list. One file, standard library only, Python 3.8 or newer, and git.

Run `./demo.sh` to watch it on a real repository it builds in a temp directory: three tests, then the change an agent makes to get them green.

Two things it cannot do, stated here rather than buried: it cannot see a weakened assertion that still asserts something, and it matches text, so a skip described in a string or a comment reads as a skip. The rest of the limits are below.

## What it flags, and why each one matters

- **SKIP** — a test was turned off: `@pytest.mark.skip`, `@pytest.mark.xfail`, `@unittest.skip`, `it.only`, `xit`, `@Ignore`, `t.Skip`. A skipped test is a deleted test that still shows up in the count, and `xfail` hides a regression just as well as a skip. Conditional skips (`skipif`, `skipUnless`) are not flagged: guarding a test on a database or a platform is the normal thing to do, and flagging it made the tool fire on every repository with an optional dependency.
- **DELETE** — a test was deleted, either a `def test_...` / `it(...)` / `void test...` line or a whole test file. The most honest way to make a suite green, and the easiest to miss in a large diff.
- **ASSERT-GONE** — a hunk removes assertions and adds none. Tests that run without asserting anything still pass.
- **SWALLOW** — an error is being hidden: bare `except:`, `except Exception:` followed by `pass`, an empty `catch` block, `rescue nil`. The failure stops being visible and starts being a return value of `None`.
- **BYPASS** — a check is being suppressed: `# type: ignore`, `# noqa` (other than the import-order and unused-import codes, which are boilerplate in test files), `eslint-disable`, `@ts-ignore`, `--no-verify`, `|| true`, `set +e`, `continue-on-error: true`, `if (false)`.

## What it does not do

- **It is not a security scanner and not a reviewer.** It reads the diff text and matches five shapes. It cannot tell whether the change is correct, and a finding is not a defect: the `|| true` in this repo's own `demo.sh` is deliberate.
- **It cannot see logic that keeps its assertions.** An agent that changes `assert total == 3` to `assert total >= 0` passes this tool and probably deserves a hard look. Reading the diff is still the job; this is only the part worth doing first.
- **Coverage is pattern matching on five ecosystems** (Python, JavaScript and TypeScript, Java, Go, Ruby, shell). Idioms outside those lists are invisible to it.
- **It only reads the diff.** Not the resulting files, not the test run, not the CI logs. A test that passes because the code now returns the wrong thing quietly is outside its reach.

## Calibrated to stay quiet, and noisy about its own source

A checker that fires on everything gets ignored, so the rules are deliberately narrow. Run over the other six repositories on this account it flags three lines: two deliberate `|| true` lines in demo scripts and one real `except ...: pass` in a scanner. That rate is the point.

Run it over this repository and it flags twenty-one lines, every one of them a rule definition in its own source, a test fixture, or a line of this README. It matches text, so text that describes a skip reads as a skip. That is the honest limit of pattern matching: the useful measurement is other people's repositories, not this one.

Two rules were removed during development for noise, and the reasons are worth knowing if you extend it: flagging every `.gitignore` addition fired on ordinary housekeeping in every repository tested, and treating `except ...: continue` as a swallowed error fired on the normal pattern for skipping an unreadable file in a loop.

## Free, and no product behind it

This is the whole tool, not a sample of one. There is nothing to buy, no account and no email. It is the check we run on a diff before reading it properly, published under the MIT licence because "what did the agent turn off to get this green?" is a question that is only going to get more common.

## Tests

```
python3 -m unittest discover -s tests
```

38 tests. Most feed a hand-built unified diff to the parser and check one rule each, including the cases where it must stay quiet: assertions removed and replaced, `.gitignore` edits, `# noqa: E402`, `except ...: continue`. Four more drive a real throwaway repository through `--staged`, `--range` and the working tree.

Requires Python 3.8 or newer and `git`. No dependencies, no build step.

## Licence

MIT, see `LICENSE`.
