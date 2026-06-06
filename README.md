# Self-Healing Test Automation Framework

A Python test automation framework built on Playwright that automatically recovers from broken element locators. When a CSS selector or ID changes (due to UI updates, refactoring, or dynamic content), the framework scans the page DOM, finds the closest matching element using string similarity scoring, and continues the test instead of failing.

## How It Works

1. Tests use `fw.find("#some-selector")` instead of raw Playwright locators
2. If the element exists, it returns immediately (no overhead)
3. If the element is **not found**, the healing engine activates:
   - Extracts the meaningful part of the broken locator (e.g., `#login-btn` -> `login-btn`)
   - Scans every visible element on the page via JavaScript
   - Compares the search term against each element's `id`, `class`, `name`, `placeholder`, `aria-label`, `text`, and other attributes
   - Scores each comparison using Python's `SequenceMatcher` (0.0 to 1.0)
   - If the best match scores above **0.6** (60% similarity), it uses that element
   - Logs the healing event with original locator, replacement, and confidence score
4. After all tests run, generates an HTML report with full details

## Project Structure

```
self-healing-framework/
├── healing_framework.py     # Core framework with self-healing logic
├── run_tests.py             # Test runner + report generator
├── report_template.html     # Jinja2 HTML report template
├── requirements.txt         # Python dependencies
├── tests/
│   └── test_demo.py         # 3 demo tests against the-internet.herokuapp.com
└── report.html              # Generated after running tests
```

## Setup

```bash
# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers (one-time setup)
playwright install chromium
```

## Run Tests

```bash
python run_tests.py
```

This will:
- Launch a headless Chromium browser
- Run all 3 demo tests
- Print results to the console
- Generate `report.html` with detailed results

Open `report.html` in any browser to see the visual report.

## Demo Tests

All tests run against [the-internet.herokuapp.com](https://the-internet.herokuapp.com) (a free public test practice site).

| Test | What It Does | Expected Outcome |
|------|-------------|-----------------|
| Login with valid credentials | Logs in with correct selectors | PASS (no healing) |
| Login with broken locators | Uses `#user-name-field` instead of `#username` | HEAL (framework auto-corrects) |
| Checkbox interactions | Toggles checkboxes and verifies state | PASS |

## How Similarity Scoring Works

The framework uses `difflib.SequenceMatcher` to compare strings. It finds the longest contiguous matching subsequence and returns a ratio:

| Broken Locator | Page Element | Score | Healed? |
|---------------|-------------|-------|---------|
| `#user-name-field` | `id="username"` | ~0.65 | Yes |
| `.login-submit-btn` | `class="fa fa-sign-in"` or button text | ~0.62 | Yes |
| `#completely-wrong` | `id="username"` | ~0.20 | No (below 0.6) |

## Configuration

In `healing_framework.py`:
- `HEALING_THRESHOLD = 0.6` — Minimum similarity score to accept a match (0.0 to 1.0)
- `ELEMENT_TIMEOUT = 3000` — How long to wait for an element before triggering healing (ms)
- `headless=True` — Set to `False` in `run_tests.py` to watch the browser

## Tech Stack

- **Python 3.9+**
- **Playwright** — Browser automation
- **difflib** — String similarity matching (standard library)
- **Jinja2** — HTML report generation
