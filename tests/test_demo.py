"""
test_demo.py

Three demo tests that run against https://the-internet.herokuapp.com
(a free public test playground maintained by Dave Haeffner).

Test 1 — Normal login flow.  Uses correct locators, should pass clean.
Test 2 — Intentionally broken locator.  The locator is wrong on purpose
          so the healing engine kicks in and finds the right element.
Test 3 — Form interaction test.  Fills out inputs and verifies results.
"""


def test_login_valid_credentials(fw):
    """
    Test 1: Standard login with correct selectors.

    Steps:
        1. Navigate to the login page
        2. Enter the known-good username and password
        3. Click the login button
        4. Verify the success message appears

    This test should pass without triggering any healing because
    all the locators match what's actually on the page.
    """
    fw.navigate("https://the-internet.herokuapp.com/login")

    # The login page has an input with id="username" and id="password".
    # These are real, correct locators — no healing needed here.
    fw.find("#username").fill("tomsmith")
    fw.find("#password").fill("SuperSecretPassword!")

    # Click the login button (it's a button inside a form with type=submit)
    fw.find("button[type='submit']").click()

    # After login, the page shows a flash message with class "flash success".
    # We check that it contains the word "logged in".
    success_msg = fw.find("#flash")
    text = success_msg.inner_text()
    assert "logged in" in text.lower(), f"Expected success message, got: {text}"

    print("  Login succeeded — success banner verified.")


def test_healing_broken_locator(fw):
    """
    Test 2: Intentionally broken locator that triggers the healing engine.

    The login page has an input with id="username", but this test uses
    the WRONG selector "#user-name-field" on purpose. That element doesn't
    exist on the page.

    What should happen:
        1. find("#user-name-field") fails to locate the element.
        2. The framework scans all elements on the page.
        3. It compares "user-name-field" against every element's id, class,
           name, placeholder, etc.
        4. The input with id="username" scores highest because "username"
           and "user-name-field" are somewhat similar.
        5. The framework uses that input instead and logs the healing.

    We also use a broken selector for the login button to show healing
    works on buttons too.
    """
    fw.navigate("https://the-internet.herokuapp.com/login")

    # BROKEN locator — there's no element with id="user-name-field".
    # The healer should find #username instead.
    fw.find("#user-name-field").fill("tomsmith")

    # This one is correct — no healing needed
    fw.find("#password").fill("SuperSecretPassword!")

    # BROKEN locator — there's no element with id "login-btn".
    # The healer should find the real submit button (which has
    # class "radius" and type="submit" inside a form).
    fw.find("#login-btn").click()

    # Wait for the secure page to fully load after login
    fw.page.wait_for_url("**/secure", timeout=5000)

    # Verify login still worked even though two locators were broken.
    # We use page.locator directly here because #flash is the CORRECT
    # selector — we only want healing on the intentionally broken ones above.
    flash = fw.page.locator("#flash")
    flash.wait_for(state="visible", timeout=5000)
    text = flash.inner_text()
    assert "logged in" in text.lower(), f"Expected success after healing, got: {text}"

    print("  Login succeeded via healed locators.")


def test_checkboxes_interaction(fw):
    """
    Test 3: Interact with checkboxes on a different page.

    The checkboxes page at /checkboxes has two checkboxes. By default,
    checkbox 1 is unchecked and checkbox 2 is checked.

    Steps:
        1. Navigate to the checkboxes page
        2. Find the checkboxes
        3. Toggle them
        4. Verify the states changed
    """
    fw.navigate("https://the-internet.herokuapp.com/checkboxes")

    # The page has a form with id="checkboxes" containing two <input> tags.
    # We'll grab them by their type attribute.
    checkboxes = fw.page.locator("input[type='checkbox']")
    count = checkboxes.count()
    assert count == 2, f"Expected 2 checkboxes, found {count}"

    # Checkbox 1 is unchecked by default — click it to check it
    first_checkbox = checkboxes.nth(0)
    was_checked = first_checkbox.is_checked()
    first_checkbox.click()
    now_checked = first_checkbox.is_checked()
    assert was_checked != now_checked, "Checkbox state should have toggled"

    # Checkbox 2 is checked by default — click it to uncheck it
    second_checkbox = checkboxes.nth(1)
    was_checked_2 = second_checkbox.is_checked()
    second_checkbox.click()
    now_checked_2 = second_checkbox.is_checked()
    assert was_checked_2 != now_checked_2, "Checkbox 2 state should have toggled"

    print(f"  Toggled both checkboxes successfully.")
    print(f"    Checkbox 1: {was_checked} -> {now_checked}")
    print(f"    Checkbox 2: {was_checked_2} -> {now_checked_2}")
