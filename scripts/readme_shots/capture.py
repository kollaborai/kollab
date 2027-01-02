"""Capture the five README views from the running local WebUI."""

from __future__ import annotations

import os
import re
from pathlib import Path

from playwright.sync_api import Locator, Page, sync_playwright


def deny_pattern() -> re.Pattern[str]:
    patterns = [r"/Users/", r"/home/", r"\b10\.(?:\d{1,3}\.){2}\d{1,3}\b",
                r"\b172\.(?:1[6-9]|2\d|3[01])\.(?:\d{1,3}\.)\d{1,3}\b",
                r"\b192\.168\.(?:\d{1,3}\.)\d{1,3}\b"]
    for value in (os.environ.get("README_SHOTS_RUNTIME_HOST", ""),
                  os.environ.get("README_SHOTS_RUNTIME_LOGIN", "")):
        if len(value) > 2:
            patterns.append(re.escape(value))
    if extra := os.environ.get("README_SHOTS_DENY"):
        patterns.append(f"(?:{extra})")
    return re.compile("|".join(patterns), re.IGNORECASE)


def check_text(page: Page, deny: re.Pattern[str]) -> None:
    text = page.locator("body").inner_text()
    match = deny.search(text)
    if match:
        categories = []
        for label, pattern in (("user/home path", r"/Users/|/home/"),
                               ("private IPv4", r"\b(?:10\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.168\.)")):
            if re.search(pattern, text, re.IGNORECASE):
                categories.append(label)
        for label, key in (("runtime host", "README_SHOTS_RUNTIME_HOST"),
                           ("runtime login", "README_SHOTS_RUNTIME_LOGIN")):
            value = os.environ.get(key, "")
            if value and re.search(re.escape(value), text, re.IGNORECASE):
                categories.append(label)
        if os.environ.get("README_SHOTS_DENY") and re.search(
            f"(?:{os.environ['README_SHOTS_DENY']})", text, re.IGNORECASE
        ):
            categories.append("extra deny pattern")
        raise RuntimeError("privacy gate rejected page text: " + ", ".join(categories or ["runtime deny rule"]))


def save(page: Page, path: Path, deny: re.Pattern[str], **kwargs: object) -> None:
    check_text(page, deny)
    page.screenshot(path=str(path), **kwargs)
    print(f"saved {path.name}", flush=True)


def scroll_bottom(page: Page) -> None:
    page.mouse.move(950, 400)
    page.mouse.wheel(0, 28000)
    page.wait_for_timeout(400)
    button = page.get_by_role("button", name=re.compile("scroll", re.I))
    if button.count() and button.first.is_visible():
        button.first.click()
        page.wait_for_timeout(300)


def align_thread_card(card: Locator) -> None:
    position = card.evaluate(
        '''card => {
          const viewport = card.closest('[data-slot="aui_thread-viewport"]');
          if (!viewport) throw new Error("ACP card is outside the thread viewport");
          const offset = card.getBoundingClientRect().top - viewport.getBoundingClientRect().top;
          viewport.scrollTo({top: viewport.scrollTop + offset, behavior: "instant"});
          return {
            offset: card.getBoundingClientRect().top - viewport.getBoundingClientRect().top,
            scrollTop: viewport.scrollTop,
            maxScroll: viewport.scrollHeight - viewport.clientHeight,
          };
        }'''
    )
    print(
        "Thread viewport alignment "
        f"offset={position['offset']:.1f}px scrollTop={position['scrollTop']:.1f}px "
        f"maxScroll={position['maxScroll']:.1f}px",
        flush=True,
    )


def dismiss_welcome(page: Page) -> None:
    dialog = page.get_by_role("dialog")
    if dialog.count():
        guide = page.get_by_role("dialog")
        guide.get_by_role("button", name="Skip setup").click(timeout=10000)
        guide.wait_for(state="hidden", timeout=10000)
    else:
        opener = page.get_by_test_id("guided-setup-open")
        if opener.count():
            opener.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(state="visible")
            dismiss_welcome(page)
    # Closing the guide must not launch its "next free gem" session.


def dismiss_notices(page: Page) -> None:
    dismiss = page.get_by_role("button", name="Dismiss", exact=True)
    for _ in range(8):
        visible = [dismiss.nth(index) for index in range(dismiss.count())
                   if dismiss.nth(index).is_visible()]
        if not visible:
            return
        visible[0].click(timeout=10000)


PAGE_MS = 60000  # as long as page.goto may take; a busy CI Mac needed more than 30 seconds (#4001)
WORKSPACE_VIEWS = (("code", "shot-code-dark"), ("git", "shot-git-dark"), ("terminal", "shot-terminal-dark"))


def open_in_editor(page: Page, name: str, marker: str) -> None:
    """Quick-open a demo file and return once its code is drawn (marker is a regex from the file)."""
    page.keyboard.press("Meta+p")
    dialog = page.get_by_role("dialog", name="Quick open")
    dialog.get_by_role("textbox", name="Search files").fill(name)
    # Match the file name as a whole word, so cart.py never picks test_cart.py.
    dialog.get_by_role("button", name=re.compile(rf"(^|\W){re.escape(name)}")).first.click(timeout=20000)
    page.get_by_text(re.compile(marker)).first.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(300)


def warm_workspace_views(page: Page) -> None:
    """Open the Code Editor and Git views once, then return to the chat.

    Each view shows a loading screen the first time it opens. The demo video does
    this before the part it keeps, so the closing tour opens them at once. No file
    is opened here: the editor keeps open tabs, and a reopened file shows its
    cached buffer. The Terminal view is left out: opening it starts a terminal,
    which would run the tests before the fix and print absolute paths.
    """
    for tab in ("code", "git"):
        page.locator(f'[data-testid="{tab}-tab"]:visible').first.click(timeout=20000)
        page.wait_for_timeout(1500)
    page.locator('[data-testid="chat-tab"]:visible').first.click(timeout=20000)
    page.get_by_role("textbox", name="Message input").wait_for(state="visible", timeout=20000)


def show_workspace_view(page: Page, tab: str) -> None:
    """Open the Code Editor on checkout.py, the Git view, or a terminal that ran the tests."""
    # The folded rail and the docked panel both carry these buttons, and which one is
    # shown depends on the current view; either opens the same view.
    page.locator(f'[data-testid="{tab}-tab"]:visible').first.click(timeout=20000)
    if tab == "code":
        # Open the file as soon as the editor view is drawn, so the video holds no empty editor.
        page.get_by_text("select a file to open").or_(page.locator(".monaco-editor")).first.wait_for(
            state="visible", timeout=20000
        )
        page.wait_for_timeout(400)
        open_in_editor(page, "checkout.py", r"COUPONS")
        return
    page.wait_for_timeout(1500)
    if tab == "terminal":
        if not page.get_by_role("tab", name=re.compile(r"^Terminal 1")).count():
            new_terminal = page.get_by_role("button", name="New terminal", exact=True)
            if not new_terminal.count():
                raise RuntimeError("terminal view cannot open a terminal")
            new_terminal.last.click()
        page.get_by_text(re.compile(r"Ran 5 tests")).first.wait_for(state="visible", timeout=20000)


def capture(out: Path, port: int) -> None:
    deny = deny_pattern()
    launch_args = os.environ.get("README_SHOTS_CHROMIUM_ARGS")
    args = launch_args.split() if launch_args else (
        ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] if sys_platform() == "darwin" else []
    )
    output = out / "png"
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=args)

        def open_page(width: int = 1280, height: int = 800, scale: int = 2, mobile: bool = False):
            context = browser.new_context(viewport={"width": width, "height": height},
                                          device_scale_factor=scale, color_scheme="dark",
                                          is_mobile=mobile, has_touch=mobile,
                                          reduced_motion="reduce")
            context.add_init_script(
                "if (location.origin !== 'null') {"
                "window.localStorage.setItem('kollab.session-panel', 'open');"
                "window.localStorage.setItem('kollab.setup-guide.v1', "
                "JSON.stringify({step: 'done', dismissed: true}));"
                "window.localStorage.setItem('kollab.whats-new.v1', "
                "JSON.stringify({seenVersion: '999.0.0'}));}"
            )
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2500)
            return context, page

        context, page = open_page()
        dismiss_notices(page)
        page.locator("[data-sidebar-agent-row]").get_by_role(
            "button", name="Koordinator", exact=True
        ).first.click(timeout=20000)
        composer = page.get_by_role("textbox", name="Message input")
        composer.wait_for(state="visible", timeout=20000)
        if not (composer.get_attribute("placeholder") or "").startswith("Message Koordinator"):
            raise RuntimeError("hero composer is not scoped to Koordinator")
        page.get_by_role("group", name="Session view").wait_for(state="visible", timeout=10000)
        composer.fill(
            "Nice. Commit it with a clear message,\n"
            "then open a PR against main.\n\n"
            "Link the issue in the first line."
        )
        scroll_bottom(page)
        page.wait_for_timeout(500)
        dismiss_notices(page)
        save(page, output / "hero-dark.png", deny)

        page.keyboard.press("Escape")
        apps = page.get_by_role("button", name="Apps")
        if apps.count():
            apps.first.click()
            page.wait_for_timeout(900)
        dismiss_notices(page)
        save(page, output / "shot-apps-dark.png", deny)

        page.keyboard.press("Escape")
        page.locator("[data-sidebar-agent-row]").get_by_role(
            "button", name="claude", exact=True
        ).first.click(timeout=20000)
        page.wait_for_timeout(700)
        first_tool, checkout_tools = open_file_cards(page)
        align_thread_card(first_tool)
        page.wait_for_timeout(400)
        checkout_tools.last.click()
        checkout_tools.last.scroll_into_view_if_needed()
        align_thread_card(first_tool)
        page.wait_for_timeout(500)
        diff_visible = page.get_by_text("Before", exact=True).count() and page.get_by_text(
            "After", exact=True
        ).count()
        if not diff_visible:
            print("ACP edit diff metadata is not rendered in the expanded tool card", flush=True)
            # A collapsed card is still an actual UI state. Do not present the
            # fallback raw JSON as if it were the intended before/after view.
            checkout_tools.last.click()
            page.wait_for_timeout(300)
        dismiss_notices(page)
        save(page, output / "shot-acp-dark.png", deny)

        page.keyboard.press("Escape")
        save(page, output / "shot-roster-dark.png", deny,
             clip={"x": 0, "y": 0, "width": 320, "height": 800})

        # Show the workspace tools with the expanded session controls visible.
        page.locator("[data-sidebar-agent-row]").get_by_role(
            "button", name="Koordinator", exact=True
        ).first.click(timeout=20000)
        for tab, stem in WORKSPACE_VIEWS:
            show_workspace_view(page, tab)
            dismiss_notices(page)
            save(page, output / f"{stem}.png", deny)
        context.close()

        context, mobile = open_page(390, 844, 3, True)
        dismiss_notices(mobile)
        review = open_phone_review(mobile)
        align_thread_card(review)
        mobile.wait_for_timeout(300)
        save(mobile, output / "shot-mobile-dark.png", deny)
        context.close()
        browser.close()
    print("capture browser closed", flush=True)


def open_file_cards(page: Page) -> tuple[Locator, Locator]:
    """Open the steps of the Claude chat. Return the cart.py card and both cards of checkout.py (read and edit)."""
    # The entries sit in a group that starts closed. Its label has changed before, so find it by its slot.
    group = page.locator('[data-slot="tool-group-trigger"]').last
    group.wait_for(state="attached", timeout=PAGE_MS)
    if group.get_attribute("aria-expanded") != "true":
        group.click()
        page.wait_for_timeout(500)
    first = page.get_by_role("button", name=re.compile(r"cart\.py", re.I)).first
    first.wait_for(state="attached", timeout=PAGE_MS)
    checkout = page.get_by_role("button", name=re.compile(r"checkout\.py", re.I))
    checkout.nth(1).wait_for(state="attached", timeout=PAGE_MS)
    return first, checkout


def open_phone_review(mobile: Page) -> Locator:
    """Open the Koordinator chat on the phone, where the sidebar starts closed. Return the review it ends with."""
    mobile.get_by_role("button", name=re.compile("sidebar", re.I)).first.click(timeout=PAGE_MS)
    koordinator = mobile.locator("[data-sidebar-agent-row]").get_by_role("button", name="Koordinator", exact=True)
    koordinator.first.click(timeout=PAGE_MS)
    review = mobile.get_by_text("Reviewed the diff:", exact=False).last
    review.wait_for(state="attached", timeout=PAGE_MS)
    mobile.wait_for_timeout(400)
    dismiss_notices(mobile)
    return review


def sys_platform() -> str:
    import sys
    return sys.platform


def convert_and_gate(out: Path, version: str, commit: str) -> None:
    deny = deny_pattern()
    import subprocess
    outputs = {"hero-dark": ("png/hero-dark.png", (2560, 1600)),
               "shot-acp-dark": ("png/shot-acp-dark.png", (2560, 1600)),
               "shot-apps-dark": ("png/shot-apps-dark.png", (2560, 1600)),
               "shot-mobile-dark": ("png/shot-mobile-dark.png", (1170, 2532)),
               "shot-roster-dark": ("png/shot-roster-dark.png", None),
               "shot-code-dark": ("png/shot-code-dark.png", (2560, 1600)),
               "shot-git-dark": ("png/shot-git-dark.png", (2560, 1600)),
               "shot-terminal-dark": ("png/shot-terminal-dark.png", (2560, 1600))}
    try:
        from PIL import Image
    except ImportError:
        Image = None  # type: ignore[assignment,misc]
    import shutil
    cwebp = shutil.which("cwebp")
    manifest: dict[str, object] = {"kollab_version": version, "commit": commit, "files": []}
    for stem, (png_rel, expected) in outputs.items():
        png = out / png_rel
        if not png.is_file():
            raise RuntimeError(f"missing screenshot: {png.name}")
        with png.open("rb") as handle:
            if deny.search(handle.read().decode("latin1")):
                raise RuntimeError(f"privacy gate rejected raw bytes: {png.name}")
        dimensions: tuple[int, int]
        if Image is not None:
            with Image.open(png) as image:
                dimensions = image.size
                webp = out / f"{stem}.webp"
                image.save(webp, "WEBP", quality=88)
        else:
            import shutil
            if cwebp:
                webp = out / f"{stem}.webp"
                subprocess.run([cwebp, "-quiet", "-q", "88", str(png), "-o", str(webp)], check=True)
            else:
                webp = out / f"{stem}.png"
                webp.write_bytes(png.read_bytes())
            from struct import unpack
            with png.open("rb") as handle:
                data = handle.read(24)
            dimensions = unpack(">II", data[16:24])
        if expected and dimensions != expected:
            raise RuntimeError(f"{png.name} is {dimensions}, expected {expected}")
        data = webp.read_bytes()
        if deny.search(data.decode("latin1")):
            raise RuntimeError(f"privacy gate rejected raw bytes: {webp.name}")
        manifest["files"].append({"file": webp.name, "pixels": list(dimensions), "bytes": len(data),
                                  "png": png_rel})
    (out / "manifest.json").write_text(__import__("json").dumps(manifest, indent=2) + "\n")
    for path in sorted(out.rglob("*")):
        if path.is_file() and deny.search(path.read_bytes().decode("latin1")):
            raise RuntimeError(f"privacy gate rejected raw bytes: {path.relative_to(out)}")
    print("privacy gate passed", flush=True)
