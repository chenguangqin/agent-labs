---
name: python-tests
description: Write and run pytest tests for Python code in the workspace
---
# Python tests

1. Find the module under test with `list_files` and read it before writing anything.
2. Put tests in `tests/test_<module>.py`. One behaviour per test; name the test after the behaviour.
3. Cover the normal case, an edge case (empty input, boundary value) and an error case (`pytest.raises`).
4. Run `python -m pytest -q` with the `bash` tool. If a test fails, read the failure before changing code.
5. Report which tests you added and the final pytest summary line.
