"""HTTP-клиент Transfermarkt: троттлинг, ретраи, детект блокировки."""
from __future__ import annotations

import logging
import time
from typing import Any

import requests

log = logging.getLogger("rusfoot.tm")

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class BlockedError(RuntimeError):
    """Transfermarkt ограничил доступ (403/429/страница блокировки)."""


class TmClient:
    def __init__(
        self,
        base_url: str,
        delay: float = 1.0,
        timeout: int = 60,
        retries: int = 3,
        user_agent: str = DEFAULT_UA,
        accept_language: str = "ru-RU,ru;q=0.9,en;q=0.5",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.delay = max(0.0, float(delay))
        self.timeout = timeout
        self.retries = max(1, int(retries))
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Language": accept_language,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "application/json;q=0.9,*/*;q=0.8"
                ),
            }
        )
        self._last_request = 0.0
        self.requests_made = 0

    # ------------------------------------------------------------------ utils
    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()

    @staticmethod
    def _looks_blocked(status: int, text: str) -> bool:
        if status in (401, 403, 429):
            return True
        head = text[:4000].lower()
        return "access denied" in head or "zugriff verweigert" in head or "доступ запрещен" in head

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        url = path if path.startswith("http") else self.base_url + path
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            self._throttle()
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:  # сеть отвалилась
                last_error = exc
                log.warning("сеть: %s %s (%d/%d): %s", method, url, attempt, self.retries, exc)
                time.sleep(min(30, 3 * attempt))
                continue

            self.requests_made += 1
            text = resp.text if resp.headers.get("content-type", "").startswith("text") else ""

            if self._looks_blocked(resp.status_code, text):
                log.warning("блокировка: %s %s -> %s", method, url, resp.status_code)
                if attempt == self.retries:
                    raise BlockedError(
                        f"Transfermarkt ограничил доступ ({resp.status_code}) на {url}. "
                        "Подождите 10–30 минут и запустите снова — прогресс сохранится."
                    )
                time.sleep(min(120, 20 * attempt))
                continue

            if resp.status_code >= 500:
                log.warning("сервер: %s %s -> %s", method, url, resp.status_code)
                if attempt == self.retries:
                    resp.raise_for_status()
                time.sleep(min(20, 3 * attempt))
                continue

            return resp

        raise last_error or RuntimeError(f"не удалось выполнить запрос {url}")

    # ---------------------------------------------------------------- public
    def get_page(self, path: str) -> tuple[int, str]:
        """Статус и HTML страницы (нужен для диагностики заглушек/блокировок)."""
        resp = self._request("GET", path)
        return resp.status_code, resp.text

    def get_html(self, path: str) -> str:
        return self._request("GET", path).text

    def get_json(self, path: str) -> Any:
        resp = self._request("GET", path)
        try:
            return resp.json()
        except ValueError:
            log.warning("не JSON в ответе %s", path)
            return None

    def post_html(self, path: str, data: dict[str, str]) -> str:
        return self._request("POST", path, data=data).text

    def download(self, url: str) -> bytes:
        resp = self._request("GET", url)
        resp.raise_for_status()
        return resp.content
