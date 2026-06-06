"""
healing_framework.py

Core framework that wraps Playwright's browser automation with a self-healing
layer. When a test tries to interact with an element that no longer exists
(because the UI changed, or someone renamed a CSS class), the framework
automatically scans the page and finds the closest matching element instead
of just crashing.

Quick primer on terminology used throughout this file:

  Locator   — A string (CSS selector, ID, XPath, etc.) that tells the browser
               "go find this element on the page." Example: "#login-btn" means
               "find the element whose id is login-btn."

  DOM       — Document Object Model. The browser converts the raw HTML into a
               tree of objects you can interact with. When we say "scan the DOM"
               we mean "look through every element on the current page."

  Healing   — When a locator breaks (element not found), we don't give up.
               Instead we search the DOM for the element that looks most like
               what we were trying to find. If we get a close enough match,
               we use that element and log what happened.

  Similarity scoring — We compare the broken locator string against attributes
               of every element on the page (id, class, text, name, placeholder,
               etc.) using Python's built-in SequenceMatcher. It returns a score
               from 0.0 (completely different) to 1.0 (identical). If the best
               match scores above our threshold (0.6), we consider it healed.
"""

import time
import traceback
from datetime import datetime
from difflib import SequenceMatcher
from dataclasses import dataclass, field
from playwright.sync_api import sync_playwright, Page, Browser, BrowserContext


# ---------------------------------------------------------------------------
# Data classes to hold test results and healing events
# ---------------------------------------------------------------------------

@dataclass
class HealingEvent:
    """Stores details about a single healing that happened during a test."""
    timestamp: str
    test_name: str
    original_locator: str       # what the test was looking for
    healed_locator: str         # what we found instead
    healed_tag: str             # tag name of the matched element (div, input, etc.)
    similarity_score: float     # how close the match was (0.0 to 1.0)
    element_text: str           # visible text of the matched element (if any)


@dataclass
class TestResult:
    """Stores the outcome of a single test."""
    name: str
    status: str                 # "passed", "failed", or "healed"
    duration: float             # seconds it took to run
    error: str = ""             # error message if it failed
    healings: list = field(default_factory=list)  # list of HealingEvent objects


# ---------------------------------------------------------------------------
# The main framework class
# ---------------------------------------------------------------------------

class HealingTestBase:
    """
    A base class that wraps Playwright with self-healing capabilities.

    Usage:
        1. Create an instance
        2. Call setup() to launch the browser
        3. Run your tests, using find() instead of page.locator()
        4. Call teardown() when done

    The find() method works just like a normal locator, but if the element
    isn't found, it automatically tries to heal by scanning the page.
    """

    # Minimum similarity score to accept a healed element.
    # 0.6 means the match must be at least 60% similar.
    HEALING_THRESHOLD = 0.6

    # How long to wait for an element before deciding it's missing (ms).
    ELEMENT_TIMEOUT = 3000

    def __init__(self, headless=True):
        self.headless = headless
        self.playwright = None
        self.browser: Browser = None
        self.context: BrowserContext = None
        self.page: Page = None

        # Collects all test results so we can build a report later
        self.results: list[TestResult] = []

        # Tracks the currently running test name (set by run_test)
        self._current_test = ""

    # -------------------------------------------------------------------
    # Browser lifecycle
    # -------------------------------------------------------------------

    def setup(self):
        """Launch the browser and open a new page. Call this before running tests."""
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=self.headless)
        self.context = self.browser.new_context()
        self.page = self.context.new_page()

    def teardown(self):
        """Close everything. Call this after all tests are done."""
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()

    def navigate(self, url):
        """Go to a URL and wait for the page to fully load."""
        self.page.goto(url, wait_until="domcontentloaded")

    # -------------------------------------------------------------------
    # The core find() method with self-healing
    # -------------------------------------------------------------------

    def find(self, locator_string):
        """
        Find an element on the page. This is the method tests should use
        instead of calling page.locator() directly.

        How it works:
            1. Try to find the element using the original locator.
            2. If found, return it immediately (happy path).
            3. If NOT found, call _heal() to scan the page for a similar element.
            4. If healing succeeds, log the event and return the healed element.
            5. If healing also fails, raise an error so the test fails.

        Args:
            locator_string: A CSS selector, text selector, or any Playwright
                            locator string. Examples: "#username", ".btn-primary",
                            "text=Login"

        Returns:
            A Playwright Locator object you can .click(), .fill(), etc.
        """
        locator = self.page.locator(locator_string)

        try:
            # Give the element a few seconds to appear on the page.
            # If it shows up in time, we're good — just return it.
            locator.first.wait_for(state="attached", timeout=self.ELEMENT_TIMEOUT)
            return locator.first
        except Exception:
            # Element wasn't found. Time to heal.
            pass

        # ------- healing path -------
        print(f"  [HEAL] Element not found: '{locator_string}' — scanning page...")
        healed = self._heal(locator_string)

        if healed is not None:
            element, event = healed
            print(f"  [HEAL] Found replacement: <{event.healed_tag}> "
                  f"(score: {event.similarity_score:.2f})")
            return element
        else:
            # Couldn't heal — nothing on the page was close enough
            raise ElementNotFoundError(
                f"Element '{locator_string}' not found and could not be healed."
            )

    # -------------------------------------------------------------------
    # Self-healing engine
    # -------------------------------------------------------------------

    def _heal(self, broken_locator):
        """
        Scan every element on the page, score each one against the broken
        locator, and return the best match if it's above our threshold.

        The scoring works like this:
            - We extract the "search terms" from the broken locator. For example,
              if the locator is "#login-button", the search term is "login-button".
            - For each element on the page, we collect its attributes: id, class,
              name, placeholder, aria-label, text content, tag name, href, value.
            - We compute a similarity score between the search term and each
              attribute using SequenceMatcher.
            - The element's final score is the highest score among all its attributes.
            - We pick the element with the highest overall score.

        Returns:
            Tuple of (locator, HealingEvent) if healed, or None if no match.
        """
        # Step 1: Pull out the meaningful part of the locator.
        # "#login-btn" -> "login-btn", ".submit-form" -> "submit-form",
        # "text=Click here" -> "Click here"
        search_term = self._extract_search_term(broken_locator)

        # Step 2: Grab a snapshot of every element on the page.
        # We use JavaScript to walk the DOM and collect attributes.
        candidates = self._get_all_elements()

        if not candidates:
            return None

        # Step 3: Score each candidate element
        best_score = 0.0
        best_candidate = None

        for candidate in candidates:
            score = self._score_candidate(search_term, candidate)

            if score > best_score:
                best_score = score
                best_candidate = candidate

        # Step 4: Accept the match only if it's above our threshold
        if best_score < self.HEALING_THRESHOLD or best_candidate is None:
            return None

        # Step 5: Build a locator for the healed element.
        # We prefer ID > name > class > text > nth-child as the strategy.
        healed_locator_str = self._build_locator(best_candidate)
        healed_element = self.page.locator(healed_locator_str).first

        # Step 6: Record what happened
        event = HealingEvent(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            test_name=self._current_test,
            original_locator=broken_locator,
            healed_locator=healed_locator_str,
            healed_tag=best_candidate.get("tag", "unknown"),
            similarity_score=round(best_score, 3),
            element_text=best_candidate.get("text", "")[:80],
        )

        # Attach the healing event to the current test result
        if self.results:
            self.results[-1].healings.append(event)

        return (healed_element, event)

    def _extract_search_term(self, locator_string):
        """
        Pull out the "meaningful" part from a locator string so we can
        compare it against element attributes.

        Examples:
            "#username"           -> "username"
            ".btn-primary"        -> "btn-primary"
            "[name='email']"      -> "email"
            "text=Sign In"        -> "Sign In"
            "input[type='text']"  -> "input text"
            "//div[@id='main']"   -> "main"
        """
        s = locator_string.strip()

        # Handle text= selectors
        if s.lower().startswith("text="):
            return s[5:].strip().strip("'\"")

        # Handle XPath
        if s.startswith("//") or s.startswith("(//"):
            # Try to extract attribute values from xpath
            import re
            attrs = re.findall(r"@[\w-]+=\s*['\"]([^'\"]+)['\"]", s)
            if attrs:
                return " ".join(attrs)
            # Fall back to extracting tag names and text
            tags = re.findall(r"/([\w]+)", s)
            return " ".join(tags)

        # Handle attribute selectors like [name='email']
        if "[" in s and "=" in s:
            import re
            vals = re.findall(r"=\s*['\"]?([^'\"\]]+)", s)
            tag_part = s.split("[")[0].lstrip("#.")
            parts = [tag_part] + vals if tag_part else vals
            return " ".join(parts)

        # Handle ID selector: #some-id
        if s.startswith("#"):
            return s[1:]

        # Handle class selector: .some-class
        if s.startswith("."):
            return s[1:].replace(".", " ")

        # Everything else — strip common CSS pseudo-selectors and return
        return s.split(":")[0].split(">")[-1].strip()

    def _get_all_elements(self):
        """
        Use JavaScript to walk the entire DOM and collect info about every
        interactive or visible element. Returns a list of dicts, each containing
        the element's tag, id, classes, text, and other attributes.

        We skip invisible elements and things like <script>, <style>, <meta>
        because those aren't things a user would interact with.
        """
        return self.page.evaluate("""() => {
            // Tags we don't care about — they're never test targets
            const skipTags = new Set([
                'script', 'style', 'meta', 'link', 'head', 'html', 'noscript', 'br', 'hr'
            ]);

            const elements = [];
            const allNodes = document.querySelectorAll('*');

            for (const el of allNodes) {
                const tag = el.tagName.toLowerCase();
                if (skipTags.has(tag)) continue;

                // Skip elements that aren't visible on screen
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 && rect.height === 0) continue;

                // Gather everything we know about this element
                elements.push({
                    tag: tag,
                    id: el.id || '',
                    classes: el.className || '',
                    name: el.getAttribute('name') || '',
                    type: el.getAttribute('type') || '',
                    placeholder: el.getAttribute('placeholder') || '',
                    ariaLabel: el.getAttribute('aria-label') || '',
                    href: el.getAttribute('href') || '',
                    value: el.value || '',
                    text: (el.innerText || '').trim().substring(0, 120),
                    dataTestId: el.getAttribute('data-test-id') || '',
                    role: el.getAttribute('role') || '',
                    // Build a CSS path we can use to re-locate this element
                    nthIndex: Array.from(el.parentElement?.children || []).indexOf(el)
                });
            }
            return elements;
        }""")

    def _score_candidate(self, search_term, candidate):
        """
        Compare the search term against all attributes of a candidate element.
        Return the highest similarity score found.

        We use SequenceMatcher from Python's difflib module. It compares two
        strings and returns a ratio between 0.0 (nothing in common) and
        1.0 (identical). It's based on the longest contiguous matching
        subsequence, which works well for catching renamed CSS classes
        (e.g., "login-btn" vs "login-button" scores ~0.82).

        We also apply a bonus for interactive elements (input, button, select,
        textarea, a) because when a test is looking for something, it's almost
        always trying to interact with a clickable or fillable element, not a
        random div or span.
        """
        search_lower = search_term.lower()

        # All the text values we'll compare against
        comparisons = [
            candidate.get("id", ""),
            candidate.get("name", ""),
            candidate.get("placeholder", ""),
            candidate.get("ariaLabel", ""),
            candidate.get("text", ""),
            candidate.get("dataTestId", ""),
            candidate.get("href", ""),
            candidate.get("value", ""),
            candidate.get("role", ""),
        ]

        # Also check individual CSS class names
        class_str = candidate.get("classes", "")
        if isinstance(class_str, str):
            comparisons.extend(class_str.split())

        best = 0.0
        for attr_value in comparisons:
            if not attr_value:
                continue
            ratio = SequenceMatcher(
                None,
                search_lower,
                str(attr_value).lower()
            ).ratio()
            if ratio > best:
                best = ratio

        # Boost interactive elements — tests almost always target these.
        # A 15% bonus means an input scoring 0.60 beats a div scoring 0.68.
        interactive_tags = {"input", "button", "select", "textarea", "a"}
        tag = candidate.get("tag", "").lower()
        if tag in interactive_tags:
            best = min(best * 1.15, 1.0)

        # Small boost for elements that have a name or placeholder — they're
        # usually form fields, which are common test targets.
        if candidate.get("name") or candidate.get("placeholder"):
            best = min(best * 1.05, 1.0)

        return best

    def _build_locator(self, candidate):
        """
        Build a Playwright locator string from the candidate element's attributes.
        We try to use the most stable attribute available.

        Priority order:
            1. data-test-id  (best practice for test selectors)
            2. id            (usually unique on a page)
            3. name          (common on form inputs)
            4. aria-label    (accessible and fairly stable)
            5. text content  (works but fragile if text changes)
            6. tag + class   (last resort)
        """
        if candidate.get("dataTestId"):
            return f"[data-test-id='{candidate['dataTestId']}']"

        if candidate.get("id"):
            return f"#{candidate['id']}"

        if candidate.get("name"):
            tag = candidate.get("tag", "*")
            return f"{tag}[name='{candidate['name']}']"

        if candidate.get("ariaLabel"):
            return f"[aria-label='{candidate['ariaLabel']}']"

        # If the element has a tag + class combo, prefer that over text
        # because text selectors can accidentally match multiple elements
        # (e.g., "Login" matches both a heading and a button).
        tag = candidate.get("tag", "div")
        classes = candidate.get("classes", "")
        if classes and isinstance(classes, str):
            first_class = classes.split()[0]
            return f"{tag}.{first_class}"

        # Fall back to tag + type for form elements
        elem_type = candidate.get("type", "")
        if elem_type and tag in ("input", "button"):
            return f"{tag}[type='{elem_type}']"

        # Last resort — use text with tag qualifier
        text = candidate.get("text", "").strip()
        if text and len(text) < 50:
            return f"{tag}:has-text('{text}')"

        return tag

    # -------------------------------------------------------------------
    # Test runner
    # -------------------------------------------------------------------

    def run_test(self, test_func, test_name=None):
        """
        Run a single test function and record the result.

        This wrapper catches exceptions, tracks timing, and determines whether
        the test passed, was healed, or failed outright.

        Args:
            test_func: A callable that takes `self` (the framework instance)
                       as its only argument.
            test_name: Human-readable name. Defaults to the function name.
        """
        name = test_name or test_func.__name__
        self._current_test = name
        print(f"\n{'='*60}")
        print(f"Running: {name}")
        print(f"{'='*60}")

        start = time.time()

        # Prepare an empty result — we'll fill in status after the test runs
        result = TestResult(name=name, status="passed", duration=0)
        self.results.append(result)

        try:
            test_func(self)
        except Exception as e:
            result.status = "failed"
            result.error = str(e)
            # Print the traceback so the developer can see what went wrong
            traceback.print_exc()

        result.duration = round(time.time() - start, 2)

        # If the test didn't fail but healing happened, mark it as "healed"
        if result.status == "passed" and result.healings:
            result.status = "healed"

        status_icon = {"passed": "PASS", "healed": "HEAL", "failed": "FAIL"}
        print(f"  Result: [{status_icon[result.status]}] ({result.duration}s)")


# ---------------------------------------------------------------------------
# Custom exception
# ---------------------------------------------------------------------------

class ElementNotFoundError(Exception):
    """Raised when an element can't be found and healing also failed."""
    pass
