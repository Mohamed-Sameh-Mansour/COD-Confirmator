#!/usr/bin/env python3
"""Runs all Phase 1, Phase 2, and Phase 3 test suites and prints a summary report."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(ROOT / "tests"), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    print("\n=======================================================")
    print(f"TOTAL TESTS RUN: {result.testsRun}")
    print(f"FAILURES: {len(result.failures)} | ERRORS: {len(result.errors)}")
    print("=======================================================")
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
