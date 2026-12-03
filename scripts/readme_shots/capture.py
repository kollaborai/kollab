"""Capture the five README views from the running local WebUI."""

from __future__ import annotations

import os
import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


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


def dismiss_welcome(page: Page) -> None:
    dialog = page.get_by_role("dialog")
    if dialog.count():
        guide = page.get_by_role("dialog")
        get_started = guide.get_by_role("button", name="Get Started", exact=True)
        if get_started.count():
            get_started.click(timeout=10000)
        guide.get_by_role("button", name="Skip setup").click(timeout=10000)
        guide.wait_for(state="hidden", timeout=10000)
    else:
        opener = page.get_by_test_id("guided-setup-open")
        if opener.count():
            opener.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(state="visible")
            dismiss_welcome(page)
    start = page.get_by_role("button", name="Start Session", exact=True)
    if start.count() and start.is_enabled():
        start.click(timeout=10000)
    page.get_by_role("textbox", name="Message input").wait_for(state="visible", timeout=10000)


def capture(out: Path, port: int) -> None:
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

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
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2500)
            return context, page

        context, page = open_page()
        dismiss_welcome(page)
        try:
            page.get_by_role("button", name=re.compile("Koordinator", re.I)).first.click(timeout=20000)
        except PlaywrightTimeout:
            page.get_by_text("Koordinator", exact=False).first.click(timeout=10000)
        page.wait_for_timeout(1000)
        save(page, output / "hero-dark.png", deny)

        page.keyboard.press("Escape")
        apps = page.get_by_role("button", name="Apps")
        if apps.count():
            apps.first.click()
            page.wait_for_timeout(900)
        save(page, output / "shot-apps-dark.png", deny)

        page.keyboard.press("Escape")
        page.get_by_role("button", name=re.compile("Claude Code CLI", re.I)).first.click(timeout=20000)
        page.wait_for_timeout(700)
        scroll_bottom(page)
        cards = page.get_by_text(re.compile(r"^\d+ tool calls?$")).last
        if cards.count():
            cards.click()
            page.wait_for_timeout(500)
        edit = page.get_by_role("button", name="Edit shop/checkout.py", exact=False)
        if edit.count():
            edit.last.click()
            page.wait_for_timeout(500)
        save(page, output / "shot-acp-dark.png", deny)

        page.keyboard.press("Escape")
        save(page, output / "shot-roster-dark.png", deny,
             clip={"x": 0, "y": 0, "width": 320, "height": 800})
        context.close()

        context, mobile = open_page(390, 844, 3, True)
        dismiss_welcome(mobile)
        save(mobile, output / "shot-mobile-dark.png", deny)
        context.close()
        browser.close()
    print("capture browser closed", flush=True)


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
               "shot-roster-dark": ("png/shot-roster-dark.png", None)}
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
