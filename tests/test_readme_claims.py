"""The numbers the README states, checked against the code that produces them.

The README says "22 offline tests" in four places. That number was true when it was
written; a test added without updating it makes every one of those sentences wrong, and a
judge reading them has no way to know. This test counts the test methods that
``unittest discover`` would run and fails when the README disagrees, so the drift is caught
by CI instead of by the reader.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"


def count_tests() -> int:
    """Test methods discoverable under tests/, counted the way unittest sees them."""
    total = 0
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                total += sum(
                    1
                    for item in node.body
                    if isinstance(item, ast.FunctionDef) and item.name.startswith("test")
                )
        total += sum(
            1
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test")
        )
    return total


class ReadmeClaims(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = README.read_text()
        self.count = count_tests()

    def test_readme_test_count_is_current(self):
        stated = {int(n) for n in re.findall(r"(\d+)\s+(?:offline\s+)?tests", self.readme)}
        stated |= {int(n) for n in re.findall(r"#\s*(\d+)\s+tests", self.readme)}
        self.assertTrue(stated, "README no longer states a test count")
        self.assertEqual(
            stated,
            {self.count},
            f"README states {sorted(stated)} tests but tests/ defines {self.count}: "
            "update every 'N tests' line in README.md with the change",
        )
        stale: list[str] = []
        for path in sorted(ROOT.rglob("*.md")):
            if any(part in {".venv", ".git", "node_modules"} for part in path.parts):
                continue
            if path == README:
                continue
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                for number in re.findall(r"(\d+)\s+(?:offline\s+)?tests", line):
                    if int(number) != self.count:
                        stale.append(
                            f"{path.relative_to(ROOT)}:{lineno}: states {number}, suite has {self.count}"
                        )
        self.assertEqual(stale, [], "update these documents with the change: " + "; ".join(stale))

    def test_addendum_numbers_are_reachable(self):
        """Every finding number in the addendum has a probe marker that prints it."""
        addendum = (ROOT / "docs" / "ADDENDUM-2026-12-11.md").read_text()
        numbers = [int(n) for n in re.findall(r"^##\s+(\d+)\.", addendum, re.M)]
        self.assertTrue(numbers, "the addendum has no numbered findings")
        scripts = "\n".join(
            path.read_text() for path in (ROOT / "scripts").glob("*.py")
        )
        # findings 11-15 come from the skills probe, 16 from the tasks probe
        for number in numbers:
            if number < 11:
                continue
            marker = f"{number}a"
            printed = f'"{marker}"' in scripts or f"[{marker}]" in scripts
            # a finding may instead be a measurement whose script names the addendum number
            named = f"#{number}" in scripts and "ADDENDUM-2026-12-11" in scripts
            self.assertTrue(
                printed or named,
                f"finding {number} is written up but no probe prints a {marker} observation "
                f"or names #{number} in the 2026-12-11 addendum",
            )


if __name__ == "__main__":
    unittest.main()
