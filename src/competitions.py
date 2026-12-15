"""Названия турниров: код Transfermarkt -> русское название.

Названия берутся со страницы турнира (по коду) и кэшируются в data/cache/competitions.json.
"""
from __future__ import annotations

import json
import logging
import re
import time

from .config import Config
from .tm import TmClient

log = logging.getLogger("rusfoot.competitions")

# базовый набор, чтобы не ходить в сеть за самым частым
SEED = {
    "CL": "Лига чемпионов УЕФА",
    "CLQ": "Квалификация Лиги чемпионов",
    "EL": "Лига Европы УЕФА",
    "ELQ": "Квалификация Лиги Европы",
    "UCOL": "Лига конференций УЕФА",
    "ECLQ": "Квалификация Лиги конференций",
    "USC": "Суперкубок УЕФА",
    "CWC": "Клубный чемпионат мира",
    "KLUB": "Клубный чемпионат мира",
}

BAD_TITLES = {"", "Соревнования", "Error", "Transfermarkt", "Матчи дня"}

# хвост вида "2026" или "26/27" в заголовке страницы
SEASON_TAIL = re.compile(r"\s+\d{4}$|\s+\d{2}/\d{2}$")
TITLE = re.compile(r"<title>([^<]*)</title>")
H1 = re.compile(r"<h1[^>]*>([^<]{2,120})</h1>")
SITE_SUFFIX = re.compile(r"\s*[|—–-]\s*Transfermarkt.*$", re.IGNORECASE)
NOISE = re.compile(r"\s*\((?:Подробный обзор|Detailed view|обзор)[^)]*\)\s*$", re.IGNORECASE)


def clean_name(name: str | None) -> str | None:
    """Убирает из названия турнира хвосты заголовка страницы и сезон."""
    if not name:
        return None
    text = SITE_SUFFIX.sub("", name)
    text = NOISE.sub("", text)
    text = SEASON_TAIL.sub("", text.strip()).strip()
    if text in BAD_TITLES:
        return None
    return text or None


class CompetitionNames:
    def __init__(self, cfg: Config, client: TmClient) -> None:
        self.cfg = cfg
        self.client = client
        self.file = cfg.cache_dir / "competitions.json"
        self.ttl = float(cfg.section("cache").get("competitions_ttl_days", 180)) * 86400
        self.names: dict[str, str] = dict(SEED)
        self.resolved: dict[str, float] = {}
        self.failed = 0
        self._dirty = False
        self._load()

    # ------------------------------------------------------------------ io
    def _load(self) -> None:
        if not self.file.exists():
            return
        try:
            payload = json.loads(self.file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return
        for code, name in (payload.get("names") or {}).items():
            cleaned = clean_name(name)
            if cleaned:
                self.names[code] = cleaned
            elif code not in self.names:
                self.names[code] = name
        self.resolved.update(payload.get("resolved") or {})

    def save(self) -> None:
        if not self._dirty:
            return
        payload = {"names": self.names, "resolved": self.resolved}
        self.file.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        self._dirty = False

    # -------------------------------------------------------------- helpers
    def add(self, code: str | None, name: str | None) -> None:
        """Регистрирует название, полученное не из сети (например, из поиска)."""
        if not code or not name:
            return
        current = self.names.get(code)
        if not current or current == code:
            if current != name:
                self.names[code] = name
                self._dirty = True

    def get(self, code: str) -> str:
        return self.names.get(code, code)

    @staticmethod
    def _clean_title(html: str) -> str | None:
        h1 = H1.search(html)
        if h1:
            text = clean_name(h1.group(1))
            if text:
                return text
        title = TITLE.search(html)
        if not title:
            return None
        return clean_name(title.group(1))

    def resolve(self, code: str, force: bool = False) -> str:
        """Достаёт название турнира по коду (с кэшем)."""
        if not code:
            return code
        if not force:
            cached_at = self.resolved.get(code)
            if cached_at and time.time() - float(cached_at) < self.ttl:
                return self.get(code)
        try:
            html = self.client.get_html(f"/x/startseite/wettbewerb/{code}")
        except Exception as exc:  # не критично — покажем код
            log.warning("турнир %s: %s", code, exc)
            self.failed += 1
            return self.get(code)
        name = self._clean_title(html)
        self.resolved[code] = time.time()
        self._dirty = True
        if name:
            self.names[code] = name
        return self.get(code)

    def resolve_all(self, codes: list[str], force: bool = False) -> None:
        pending = [
            code
            for code in codes
            if code and (force or not self.resolved.get(code) or time.time() - float(self.resolved[code]) >= self.ttl)
        ]
        if not pending:
            return
        log.info("уточняю названия турниров: %d", len(pending))
        for index, code in enumerate(pending, 1):
            self.resolve(code, force=force)
            if index % 20 == 0:
                log.info("  турниры: %d/%d", index, len(pending))
