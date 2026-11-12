"""Visual Playwright Browser Agent for F.R.E.J.A.

Maintains a live Chromium/Edge browser session that can be controlled both:
  1. Interactively from the HUD Visual Browser Window (click at x/y, navigate, type, scroll).
  2. Autonomously by F.R.E.J.A. via the `run_web_agent` tool, capturing JPEG screenshots
     and DOM telemetry after each step and saving artifacts in the active project workspace.
"""

import asyncio
import base64
import ipaddress
import socket
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus, urljoin, urlparse

from backend.services.project_service import project_manager


SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 800

# --- SSRF guard -------------------------------------------------------------------------
# The agent browses on the backend host, inside the home network. Without a guard any page
# (or a prompt-injected autonomous task) could make it load the router, the LLM server,
# 169.254.169.254 or localhost:8888 itself. Every request the browser makes - navigations,
# redirects, sub-resources - goes through _guard_route; only public internet hosts pass.
# Playwright only routes the first URL of a redirect chain, so _guard_route fetches with
# max_redirects=0 and validates every Location hop itself before handing the 3xx back. WebSockets and service workers bypass page.route entirely,
# so they are blocked outright, and the final page URL is re-checked after every action.
_host_verdicts: Dict[str, bool] = {}


async def _host_is_public(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".lan", ".internal", ".home")):
        return False
    if host in _host_verdicts:
        return _host_verdicts[host]
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, None)
        addrs = {info[4][0].split("%")[0] for info in infos}
        verdict = bool(addrs) and all(ipaddress.ip_address(a).is_global for a in addrs)
    except (socket.gaierror, ValueError, OSError):
        verdict = False
    if len(_host_verdicts) > 2000:
        _host_verdicts.clear()
    _host_verdicts[host] = verdict
    return verdict


async def assert_public_url(url: str) -> None:
    """Raises ValueError unless url is http(s) to a host resolving only to public IPs."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Only http(s) URLs are allowed, got '{parsed.scheme or url}'.")
    if not await _host_is_public(parsed.hostname or ""):
        raise ValueError(f"Blocked: '{parsed.hostname}' is a local/private address and is off-limits to the web agent.")


class WebAgentService:
    """Manages a persistent Playwright browser page and autonomous web navigation loop."""

    def __init__(self):
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._lock = asyncio.Lock()
        self.last_screenshot_b64: Optional[str] = None
        self.current_url: str = "about:blank"
        self.current_title: str = "F.R.E.J.A. Visual Web Agent"
        self.status: str = "idle"
        self.action_log: List[Dict[str, Any]] = []

    def _log_action(self, action: str, detail: str) -> None:
        entry = {
            "timestamp": time.strftime("%H:%M:%S"),
            "action": action,
            "detail": detail,
        }
        self.action_log.append(entry)
        if len(self.action_log) > 60:
            self.action_log = self.action_log[-60:]
        print(f"[WEB-AGENT] {action}: {detail}")

    async def _ensure_page(self):
        if self._page and not self._page.is_closed():
            return self._page

        from playwright.async_api import async_playwright

        if not self._playwright:
            self._playwright = await async_playwright().start()

        # Try bundled chromium first, then system Microsoft Edge / Google Chrome on Windows
        launch_attempts = [
            {"headless": True},
            {"headless": True, "channel": "msedge"},
            {"headless": True, "channel": "chrome"},
        ]
        last_err = None
        for opts in launch_attempts:
            try:
                self._browser = await self._playwright.chromium.launch(
                    **opts,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                break
            except Exception as err:
                last_err = err

        if not self._browser:
            raise RuntimeError(f"Could not launch Chromium/Edge via Playwright: {last_err}")

        self._context = await self._browser.new_context(
            viewport={"width": SCREEN_WIDTH, "height": SCREEN_HEIGHT},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            # Service-worker traffic is not seen by context.route - block service workers.
            service_workers="block",
        )
        await self._context.route("**/*", self._guard_route)
        # WebSocket connections are not seen by context.route either; refuse all of them.
        if hasattr(self._context, "route_web_socket"):
            await self._context.route_web_socket("**/*", self._block_websocket)
        self._page = await self._context.new_page()
        return self._page

    async def _guard_route(self, route) -> None:
        url = route.request.url
        try:
            await assert_public_url(url)
        except ValueError as err:
            self._log_action("BLOCKED", str(err))
            await route.abort("blockedbyclient")
            return
        try:
            # max_redirects=0 so a 3xx comes back to us instead of being followed blindly.
            response = await route.fetch(max_redirects=0)
            if 300 <= response.status < 400:
                # The browser follows a fulfilled redirect itself WITHOUT routing the next hop
                # again, so the whole chain is validated here before the 3xx is handed over.
                await self._assert_redirect_chain_is_public(route, url, response)
        except ValueError as err:
            self._log_action("BLOCKED", f"Redirect from {url} refused: {err}")
            await route.abort("blockedbyclient")
            return
        except Exception as err:
            self._log_action("FETCH_FAILED", f"{url}: {err}")
            await route.abort("failed")
            return
        await route.fulfill(response=response)

    async def _assert_redirect_chain_is_public(self, route, url: str, response, max_hops: int = 10) -> None:
        """Raises ValueError if any hop of the redirect chain starting at response is non-public."""
        current_url, current = url, response
        for _ in range(max_hops):
            location = current.headers.get("location")
            if not location:
                return
            next_url = urljoin(current_url, location)
            await assert_public_url(next_url)
            current_url = next_url
            current = await route.fetch(url=next_url, max_redirects=0)
            if not (300 <= current.status < 400):
                return
        raise ValueError(f"Too many redirects starting at {url}.")

    async def _block_websocket(self, ws) -> None:
        self._log_action("BLOCKED", f"WebSocket {ws.url} is not allowed for the web agent.")
        await ws.close(code=1008, reason="Blocked by F.R.E.J.A. web agent policy")

    async def _assert_page_is_public(self, page) -> None:
        """Defense in depth: never read content from a page that ended up on a non-public host."""
        current = page.url or ""
        if current in ("", "about:blank"):
            return
        try:
            await assert_public_url(current)
        except ValueError as err:
            self._log_action("BLOCKED", f"Page landed on a blocked URL ({current}); leaving it.")
            try:
                await page.goto("about:blank")
            except Exception:
                pass
            raise ValueError(str(err)) from err

    async def _capture_state(self, save_to_project: bool = False) -> Dict[str, Any]:
        if not self._page or self._page.is_closed():
            return self.get_state()

        try:
            self.current_url = self._page.url
            self.current_title = await self._page.title() or self.current_url
            raw_bytes = await self._page.screenshot(type="jpeg", quality=75)
            self.last_screenshot_b64 = base64.b64encode(raw_bytes).decode("ascii")

            if save_to_project:
                try:
                    proj_dir = project_manager.get_project_path() / "browser"
                    proj_dir.mkdir(parents=True, exist_ok=True)
                    snap_file = proj_dir / f"browser_{int(time.time())}.jpg"
                    snap_file.write_bytes(raw_bytes)
                except Exception:
                    pass
        except Exception as e:
            print(f"[WEB-AGENT] Screenshot capture warning: {e}")

        return self.get_state()

    def get_state(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "status": self.status,
            "url": self.current_url,
            "title": self.current_title,
            "width": SCREEN_WIDTH,
            "height": SCREEN_HEIGHT,
            "screenshot_b64": self.last_screenshot_b64,
            "logs": self.action_log[-25:],
            "active_project": project_manager.get_active_project(),
        }

    async def get_interactive_elements(self) -> List[Dict[str, Any]]:
        """Extracts clickable/interactive elements with their bounding boxes and labels."""
        if not self._page or self._page.is_closed():
            return []
        try:
            items = await self._page.evaluate(
                """() => {
                    const sel = 'a, button, input, select, textarea, [role="button"], [onclick]';
                    const nodes = Array.from(document.querySelectorAll(sel));
                    const out = [];
                    for (const el of nodes) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width < 6 || rect.height < 6) continue;
                        if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) continue;
                        const label = (
                            el.innerText ||
                            el.value ||
                            el.getAttribute('placeholder') ||
                            el.getAttribute('aria-label') ||
                            el.getAttribute('title') ||
                            ''
                        ).trim().replace(/\\s+/g, ' ').slice(0, 80);
                        if (!label && el.tagName !== 'INPUT') continue;
                        out.push({
                            tag: el.tagName.toLowerCase(),
                            type: el.getAttribute('type') || '',
                            label: label || `<${el.tagName.toLowerCase()}>`,
                            x: Math.round(rect.left + rect.width / 2),
                            y: Math.round(rect.top + rect.height / 2),
                            href: el.getAttribute('href') || ''
                        });
                        if (out.length >= 35) break;
                    }
                    return out;
                }"""
            )
            return items or []
        except Exception:
            return []

    async def get_page_text_excerpt(self, max_chars: int = 3000) -> str:
        if not self._page or self._page.is_closed():
            return ""
        try:
            txt = await self._page.evaluate("() => (document.body && document.body.innerText) ? document.body.innerText : ''")
            cleaned = "\n".join(line.strip() for line in (txt or "").splitlines() if line.strip())
            return cleaned[:max_chars]
        except Exception:
            return ""

    async def execute_action(
        self,
        action: str,
        url: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        selector: Optional[str] = None,
        text: Optional[str] = None,
        press_enter: bool = True,
        direction: str = "down",
        amount: int = 450,
    ) -> Dict[str, Any]:
        """Executes a single interactive browser action and returns the updated state + screenshot."""
        async with self._lock:
            self.status = f"executing:{action}"
            try:
                page = await self._ensure_page()

                if action == "navigate":
                    target_url = (url or "").strip()
                    if not target_url:
                        raise ValueError("URL is required for navigate action")
                    if not target_url.startswith(("http://", "https://")):
                        if "." in target_url and " " not in target_url:
                            target_url = "https://" + target_url
                        else:
                            target_url = f"https://duckduckgo.com/?q={quote_plus(target_url)}"
                    await assert_public_url(target_url)
                    self._log_action("NAVIGATE", target_url)
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
                    await asyncio.sleep(0.5)

                elif action == "click":
                    if selector:
                        self._log_action("CLICK", f"selector={selector}")
                        await page.click(selector, timeout=8000)
                    elif x is not None and y is not None:
                        px = max(0, min(SCREEN_WIDTH - 1, int(x)))
                        py = max(0, min(SCREEN_HEIGHT - 1, int(y)))
                        self._log_action("CLICK", f"({px}, {py})")
                        await page.mouse.click(px, py)
                    else:
                        raise ValueError("Click requires either (x, y) coordinates or a selector")
                    await asyncio.sleep(0.6)

                elif action == "type":
                    if selector:
                        await page.click(selector, timeout=8000)
                    elif x is not None and y is not None:
                        px = max(0, min(SCREEN_WIDTH - 1, int(x)))
                        py = max(0, min(SCREEN_HEIGHT - 1, int(y)))
                        await page.mouse.click(px, py)
                    if text is not None:
                        self._log_action("TYPE", f"'{text[:40]}' (enter={press_enter})")
                        await page.keyboard.press("Control+A")
                        await page.keyboard.press("Backspace")
                        await page.keyboard.type(text, delay=15)
                        if press_enter:
                            await page.keyboard.press("Enter")
                            await asyncio.sleep(0.8)

                elif action == "scroll":
                    delta_y = abs(int(amount)) if direction != "up" else -abs(int(amount))
                    self._log_action("SCROLL", f"{direction} ({delta_y}px)")
                    await page.mouse.wheel(0, delta_y)
                    await asyncio.sleep(0.35)

                elif action == "back":
                    self._log_action("BACK", "History back")
                    await page.go_back(wait_until="domcontentloaded", timeout=10000)

                elif action == "forward":
                    self._log_action("FORWARD", "History forward")
                    await page.go_forward(wait_until="domcontentloaded", timeout=10000)

                elif action == "reload":
                    self._log_action("RELOAD", self.current_url)
                    await page.reload(wait_until="domcontentloaded", timeout=15000)

                await self._assert_page_is_public(page)
                self.status = "ready"
                state = await self._capture_state(save_to_project=(action == "navigate"))
                state["text_excerpt"] = await self.get_page_text_excerpt(1200)
                return state

            except Exception as err:
                self.status = "error"
                self._log_action("ERROR", str(err))
                state = await self._capture_state()
                state["ok"] = False
                state["error"] = str(err)
                return state

    async def run_autonomous_task(
        self,
        prompt: str,
        start_url: Optional[str] = None,
        max_steps: int = 4,
    ) -> Dict[str, Any]:
        """Runs an autonomous visual browser task driven by Freja's LLM."""
        from backend.services.llm_client import generate_json

        self._log_action("TASK_START", prompt)
        initial_url = start_url
        if not initial_url:
            # Extract URL if present in prompt, otherwise start with DuckDuckGo search
            import re
            url_match = re.search(r"https?://[^\s)\"']+", prompt)
            if url_match:
                initial_url = url_match.group(0)
            else:
                initial_url = f"https://duckduckgo.com/?q={quote_plus(prompt)}"

        nav_res = await self.execute_action("navigate", url=initial_url)
        if not nav_res.get("ok"):
            return nav_res

        summary_answer = ""
        steps_taken = 1

        for step in range(max_steps):
            elements = await self.get_interactive_elements()
            excerpt = await self.get_page_text_excerpt(2500)
            planner_prompt = (
                f"You are F.R.E.J.A.'s autonomous visual Web Agent.\n"
                f"User task: {prompt}\n"
                f"Current URL: {self.current_url}\n"
                f"Page Title: {self.current_title}\n"
                f"Step {step + 1} of {max_steps}.\n\n"
                f"Visible Page Text Excerpt:\n{excerpt}\n\n"
                f"Interactive Elements on Screen (with center x, y coordinates):\n"
                f"{elements[:25]}\n\n"
                "Decide the next single browser action or finish if the task is complete / information is found.\n"
                "Return ONLY valid JSON with this structure:\n"
                "{\n"
                '  "action": "done" | "click" | "type" | "scroll" | "navigate",\n'
                '  "x": 0,\n'
                '  "y": 0,\n'
                '  "url": "",\n'
                '  "text": "",\n'
                '  "direction": "down",\n'
                '  "reason": "short explanation",\n'
                '  "answer": "if action is done, comprehensive answer/summary for the user"\n'
                "}"
            )
            try:
                decision = await generate_json(planner_prompt, temperature=0.1)
            except Exception as llm_err:
                self._log_action("PLANNER_WARN", f"LLM decision fallback: {llm_err}")
                break

            if not isinstance(decision, dict):
                break

            act = (decision.get("action") or "done").lower()
            reason = decision.get("reason") or ""
            self._log_action("AI_STEP", f"{act.upper()} — {reason}")

            if act == "done":
                summary_answer = decision.get("answer") or excerpt[:1200]
                break
            elif act == "click":
                await self.execute_action("click", x=decision.get("x"), y=decision.get("y"))
            elif act == "type":
                await self.execute_action(
                    "type",
                    x=decision.get("x"),
                    y=decision.get("y"),
                    text=decision.get("text", ""),
                    press_enter=True,
                )
            elif act == "scroll":
                await self.execute_action("scroll", direction=decision.get("direction", "down"))
            elif act == "navigate" and decision.get("url"):
                await self.execute_action("navigate", url=decision.get("url"))
            else:
                break
            steps_taken += 1

        final_excerpt = await self.get_page_text_excerpt(2000)
        if not summary_answer:
            summary_answer = final_excerpt[:1500] or f"Navigated to {self.current_title} ({self.current_url})."

        # Save summary note to active project's browser folder
        try:
            project_manager.save_project_file(
                filename=f"web_agent_{int(time.time())}.md",
                content=f"# Web Agent Task: {prompt}\n- **URL:** {self.current_url}\n- **Title:** {self.current_title}\n\n## Summary\n{summary_answer}\n",
                subfolder="browser",
            )
        except Exception:
            pass

        state = await self._capture_state(save_to_project=True)
        state["summary"] = summary_answer
        state["steps_taken"] = steps_taken
        state["text_excerpt"] = final_excerpt
        return state

    async def close(self) -> Dict[str, Any]:
        async with self._lock:
            try:
                if self._page and not self._page.is_closed():
                    await self._page.close()
                if self._context:
                    await self._context.close()
                if self._browser:
                    await self._browser.close()
            except Exception:
                pass
            self._page = None
            self._context = None
            self._browser = None
            self.status = "closed"
            self._log_action("CLOSE", "Browser session closed")
            return self.get_state()


web_agent_service = WebAgentService()

