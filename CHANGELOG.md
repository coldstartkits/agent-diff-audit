
## v1.0.1 - 2026-12-14

The number of tests on the tests line is now checked.

Added:

- A test that reads the count out of README.md and compares it with the number of tests the suite actually runs. Writing the number down and never checking it is how a page ends up claiming a count the suite has left behind; adding a test now fails until the README says the new number. Teeth checked by adding a throwaway test and watching it fail.

- The count on the tests line was already wrong before this change: the README said 33 and the suite ran 35. Two tests had been added without the line being updated, which is exactly the drift this check exists to stop.

- 36 tests, up from 33.

## v1.0.2 - 2026-12-14

"No dependencies" is now checked rather than stated.

Added:

- Two tests: the repository holds exactly one Python file, and every import in it is in the standard library. A third-party import would only have shown up when someone ran the tool on a machine without that package. The import check skips itself on Python before 3.10, where `sys.stdlib_module_names` does not exist, and CI runs 3.12 as well.

- 38 tests, up from 36.

## v1.0.3 - 2026-12-14

One realistic change, three ways to hide a failure, all caught through git.

Added:

- A test that stages a change shaped like the ones this tool exists for: a test skipped, an error swallowed by `except Exception: pass` written across two lines, and a CI step set to `continue-on-error: true`. It checks all three are flagged, each against the file it is in.

- Until now each rule was proved with a hand-built diff and only three of the five categories were driven through git end to end. The swallowed error is the case where the two-line form matters, and it is caught by the header-and-quiet-body rule rather than the single-line pattern, which a hand-built diff would not have shown.

- Teeth checked by making the except header pattern match nothing: this test fails, and so does the single rule test.

- 39 tests, up from 38.
