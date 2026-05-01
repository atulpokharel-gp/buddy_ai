"""Browser controller — Playwright-based.

Falls back to httpx for read-only fetches if Playwright is not installed.
"""
from __future__ import annotations
from typing import Any

from security.audit_log import get_audit
from security.emergency_stop import check_or_raise

try:
    from playwright.async_api import async_playwright, Browser, Page  # type: ignore
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False
    async_playwright = None  # type: ignore


class BrowserAgent:
    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self._page = None

    @property
    def available(self) -> bool:
        return HAS_PLAYWRIGHT

    async def start(self, headless: bool = False) -> None:
        if not HAS_PLAYWRIGHT:
            return
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=headless)
        self._page = await self._browser.new_page()

    async def stop(self) -> None:
        try:
            if self._page:
                await self._page.close()
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self._pw = self._browser = self._page = None

    async def navigate(self, url: str) -> dict[str, Any]:
        check_or_raise()
        if not self._page:
            await self.start()
        if not self._page:
            # Fallback: httpx fetch only
            import httpx
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(url, follow_redirects=True)
                return {"url": str(r.url), "title": "", "status": r.status_code,
                        "text": r.text[:5000], "fallback": True}
        await self._page.goto(url, wait_until="domcontentloaded")
        title = await self._page.title()
        await get_audit().log(action="browser_navigate", details=url, permission_level=3, approved_by_user=True)
        return {"url": self._page.url, "title": title}

    async def inspect(self) -> dict[str, Any]:
        check_or_raise()
        if not self._page:
            return {"error": "no_page"}
        # Quick DOM summary: visible text + interactive elements
        text = (await self._page.evaluate("() => document.body && document.body.innerText"))[:3000]
        elements = await self._page.evaluate(
            """() => {
                const out = [];
                document.querySelectorAll('button, a, input, [role="button"]').forEach((el, i) => {
                    if (i > 60) return;
                    const r = el.getBoundingClientRect();
                    out.push({
                        tag: el.tagName.toLowerCase(),
                        role: el.getAttribute('role') || '',
                        label: (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').slice(0, 80),
                        selector: el.id ? '#' + el.id : '',
                        visible: r.width > 0 && r.height > 0,
                    });
                });
                return out;
            }"""
        )
        return {"url": self._page.url, "title": await self._page.title(), "text": text, "elements": elements}

    async def click(self, selector: str) -> dict[str, Any]:
        check_or_raise()
        if not self._page:
            return {"error": "no_page"}
        await self._page.click(selector)
        await get_audit().log(action="browser_click", details=selector, permission_level=3, approved_by_user=True)
        return {"ok": True}

    async def fill(self, selector: str, text: str) -> dict[str, Any]:
        check_or_raise()
        if not self._page:
            return {"error": "no_page"}
        await self._page.fill(selector, text)
        await get_audit().log(action="browser_fill", details=f"{selector}=<{len(text)} chars>",
                              permission_level=3, approved_by_user=True)
        return {"ok": True}


_agent: BrowserAgent | None = None


def get_browser_agent() -> BrowserAgent:
    global _agent
    if _agent is None:
        _agent = BrowserAgent()
    return _agent
