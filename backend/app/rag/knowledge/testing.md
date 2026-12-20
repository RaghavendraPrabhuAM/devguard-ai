---
source: DevGuard Testing Guide
title: Writing Useful Unit Tests
url: https://docs.pytest.org/en/stable/how-to/index.html
agents: tests
cwe:
---
## What to test
Test behaviour through the public interface: the normal case, boundary values (empty input, zero, one, maximum), invalid input and error paths. For security-relevant code, add a test with a malicious input (for example an injection payload or `../` path) that proves it is rejected.

## How to write tests
Each test should check one behaviour, have a descriptive name, and be independent of other tests and of test order. Replace network, time and randomness with fakes so tests are fast and repeatable. Use `pytest.mark.parametrize` to cover many inputs without copying code. Assert on results, not on implementation details.
