
## v1.0.1 - 2026-12-14

The number of tests on the tests line is now checked.

Added:

- A test that reads the count out of README.md and compares it with the number of tests the suite actually runs. Writing the number down and never checking it is how a page ends up claiming a count the suite has left behind; adding a test now fails until the README says the new number. Teeth checked by adding a throwaway test and watching it fail.

- The count on the tests line was already wrong before this change: the README said 33 and the suite ran 35. Two tests had been added without the line being updated, which is exactly the drift this check exists to stop.

- 36 tests, up from 33.
