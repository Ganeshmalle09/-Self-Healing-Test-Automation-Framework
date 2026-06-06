"""
run_tests.py

Entry point for the test suite. Does three things:
    1. Spins up the browser via the healing framework
    2. Runs each test function one by one
    3. Generates a styled HTML report (report.html) with the results

Usage:
    python run_tests.py
"""

import os
from datetime import datetime
from jinja2 import Environment, FileSystemLoader

from healing_framework import HealingTestBase
from tests.test_demo import (
    test_login_valid_credentials,
    test_healing_broken_locator,
    test_checkboxes_interaction,
)


def generate_report(results):
    """
    Take the list of TestResult objects and render them into a nice
    HTML report using the Jinja2 template.

    The report gets saved as report.html in the project root.
    """
    # Count up how many tests landed in each status
    passed = sum(1 for r in results if r.status == "passed")
    healed = sum(1 for r in results if r.status == "healed")
    failed = sum(1 for r in results if r.status == "failed")

    # Load the HTML template from the project directory
    template_dir = os.path.dirname(os.path.abspath(__file__))
    env = Environment(loader=FileSystemLoader(template_dir))
    template = env.get_template("report_template.html")

    # Render the template with our data
    html_content = template.render(
        timestamp=datetime.now().strftime("%B %d, %Y at %I:%M %p"),
        total=len(results),
        passed=passed,
        healed=healed,
        failed=failed,
        results=results,
    )

    # Write the report file
    report_path = os.path.join(template_dir, "report.html")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    print(f"\nReport saved to: {report_path}")
    return report_path


def main():
    """Set up the framework, run all tests, tear down, and build the report."""

    # We run headless (no visible browser window) for speed.
    # Change to headless=False if you want to watch the tests execute.
    fw = HealingTestBase(headless=True)

    # List of tests to run, in order.
    # Each entry is a (function, display_name) tuple.
    test_suite = [
        (test_login_valid_credentials, "Login with valid credentials"),
        (test_healing_broken_locator, "Login with broken locators (healing)"),
        (test_checkboxes_interaction, "Checkbox toggle interactions"),
    ]

    try:
        fw.setup()

        for test_func, test_name in test_suite:
            fw.run_test(test_func, test_name)

    finally:
        # Always tear down the browser, even if something crashed
        fw.teardown()

    # Print a summary to the console
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    for r in fw.results:
        icon = {"passed": "  PASS", "healed": "  HEAL", "failed": "  FAIL"}
        healing_note = ""
        if r.healings:
            healing_note = f"  ({len(r.healings)} healed)"
        print(f"  [{icon[r.status]}]  {r.name}  ({r.duration}s){healing_note}")

    total = len(fw.results)
    passed = sum(1 for r in fw.results if r.status == "passed")
    healed = sum(1 for r in fw.results if r.status == "healed")
    failed = sum(1 for r in fw.results if r.status == "failed")

    print(f"\n  Total: {total}  |  Passed: {passed}  |  Healed: {healed}  |  Failed: {failed}")
    print("=" * 60)

    # Generate the HTML report
    generate_report(fw.results)


if __name__ == "__main__":
    main()
