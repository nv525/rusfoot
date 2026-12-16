"""Клиент Transfermarkt через headless-браузер.

Сайт закрыт AWS WAF (CloudFront): запросы с IP облачных раннеров получают
202 с пустым телом, пока браузер не выполнит JS-челлендж и не получит cookie
`aws-waf-token`. Playwright этот челлендж проходит, а затем страница уже
сама ходит на сайт — с правильными заголовками и cookie.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import urllib.parse
from typing import Any

from .tm import DEFAULT_UA, BlockedError, TmClient

log = logging.getLogger("rusfoot.browser")

FORM_PATH = "/detailsuche/spielerdetail/suche"

# JS: тот же fetch, что делает сама страница
FETCH_JS = """
async ({ url, method, body, timeout }) => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  const opts = {
    method,
    credentials: 'include',
    signal: controller.signal,
    headers: { 'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.5' },
  };
  if (body) {
    opts.body = body;
    opts.headers['Content-Type'] = 'application/x-www-form-urlencoded';
  }
  try {
    const response = await fetch(url, opts);
    const text = await response.text();
    return { status: response.status, text, url: response.url };
  } finally {
    clearTimeout(timer);
  }
}
"""

BINARY_JS = """
async ({ url, timeout }) => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(url, { credentials: 'include', signal: controller.signal });
    if (!response.ok) return { status: response.status, data: null };
    const buffer = new Uint8Array(await response.arrayBuffer());
    let binary = '';
    const chunk = 0x8000;
    for (let i = 0; i < buffer.length; i += chunk) {
      binary += String.fromCharCode.apply(null, buffer.subarray(i, i + chunk));
    }
    return { status: response.status, data: btoa(binary) };
  } finally {
    clearTimeout(timer);
  }
}
"""


class BrowserClient:
    """Повторяет интерфейс TmClient, но запросы идут из браузерной страницы."""

    def __init__(
        self,
        base_url: str,
        api: TmClient | None = None,
        timeout: int = 60,
        retries: int = 3,
        user_agent: str = DEFAULT_UA,
        headless: bool = True,
    ) -> None:
        from playwright.sync_api import sync_playwright  # тяжёлая зависимость — только тут

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = max(1, int(retries))
        self.api = api
        self.requests_made = 0
        self._ready = False

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        self._context = self._browser.new_context(
            user_agent=user_agent,
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            viewport={"width": 1280, "height": 900},
        )
        self._page = self._context.new_page()

    # ------------------------------------------------------------------ infra
    def _absolute(self, path: str) -> str:
        return path if path.startswith("http") else self.base_url + path

    def _warm_up(self) -> None:
        """Открывает сайт и ждёт, пока CloudFront пропустит браузер."""
        if self._ready:
            return
        for attempt in range(1, self.retries + 1):
            log.info("открываю Transfermarkt в браузере (попытка %d/%d)", attempt, self.retries)
            try:
                self._page.goto(
                    self.base_url + FORM_PATH,
                    wait_until="domcontentloaded",
                    timeout=self.timeout * 1000,
                )
                self._page.wait_for_selector("#spieler-detail-suche", timeout=45000)
            except Exception as exc:  # noqa: BLE001 — челлендж может занять время
                log.warning("сайт не пустил (%d/%d): %s", attempt, self.retries, str(exc)[:200])
                time.sleep(min(30, 5 * attempt))
                continue
            log.info("защита пройдена, cookie: %s", sorted(c["name"] for c in self._context.cookies()))
            self._ready = True
            return
        raise BlockedError(
            "Transfermarkt не открылся в браузере: не удалось пройти проверку CloudFront. "
            "Попробуйте позже или уменьшите частоту запросов."
        )

    def _fetch(self, path: str, method: str = "GET", data: dict[str, str] | None = None) -> tuple[int, str]:
        url = self._absolute(path)
        payload = urllib.parse.urlencode(data) if data else None
        last: tuple[int, str] = (0, "")
        for attempt in range(1, self.retries + 1):
            self._warm_up()
            try:
                result = self._page.evaluate(
                    FETCH_JS,
                    {"url": url, "method": method, "body": payload, "timeout": self.timeout * 1000},
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("браузер: %s %s (%d/%d): %s", method, url, attempt, self.retries, str(exc)[:200])
                self._ready = False
                time.sleep(min(30, 3 * attempt))
                continue

            self.requests_made += 1
            status, text = int(result.get("status") or 0), result.get("text") or ""
            last = (status, text)
            if status in (401, 403, 429):
                log.warning("блокировка: %s %s -> %s", method, url, status)
                self._ready = False
                time.sleep(min(120, 20 * attempt))
                continue
            # 202 с пустым телом — снова челлендж CloudFront
            if status == 202 and len(text) < 5000:
                log.warning("челлендж CloudFront на %s, переоткрываю страницу", url)
                self._ready = False
                time.sleep(min(30, 5 * attempt))
                continue
            return status, text

        status, text = last
        if status in (0, 202, 401, 403, 429) or not text:
            raise BlockedError(
                f"Transfermarkt не отдал страницу {url} (HTTP {status}, {len(text)} байт) "
                "после нескольких попыток — похоже, защита CloudFront не пропускает. "
                "Прогон остановлен, чтобы не опубликовать пустой отчёт."
            )
        return last

    # ---------------------------------------------------------------- public
    def get_page(self, path: str) -> tuple[int, str]:
        return self._fetch(path)

    def get_html(self, path: str) -> str:
        status, text = self._fetch(path)
        if status >= 400:
            log.warning("страница %s -> HTTP %s", path, status)
        return text

    def post_html(self, path: str, data: dict[str, str]) -> str:
        status, text = self._fetch(path, "POST", data)
        if status >= 400:
            log.warning("форма %s -> HTTP %s", path, status)
        return text

    def get_json(self, path: str) -> Any:
        """JSON берём напрямую из API: он не закрыт защитой и работает быстрее."""
        if self.api is not None:
            return self.api.get_json(path)
        status, text = self._fetch(path)
        try:
            return json.loads(text)
        except ValueError:
            log.warning("не JSON в ответе %s (HTTP %s)", path, status)
            return None

    def download(self, url: str) -> bytes:
        """Картинки: сначала пробуем напрямую (CDN), при отказе — через браузер."""
        if self.api is not None:
            try:
                data = self.api.download(url)
                if data:
                    return data
            except Exception as exc:  # noqa: BLE001 — CDN мог не пустить
                log.info("CDN недоступен напрямую (%s), качаю через браузер", str(exc)[:120])

        self._warm_up()
        result = self._page.evaluate(BINARY_JS, {"url": url, "timeout": self.timeout * 1000})
        self.requests_made += 1
        if not result.get("data"):
            raise RuntimeError(f"не удалось скачать {url} (HTTP {result.get('status')})")
        return base64.b64decode(result["data"])

    def close(self) -> None:
        try:
            self._context.close()
            self._browser.close()
            self._pw.stop()
        except Exception:  # noqa: BLE001 — закрытие не должно ломать прогон
            pass
