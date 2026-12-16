"""Полный прогон: сбор игроков -> статистика -> БД."""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timezone

from .build_site import build_site
from .competitions import CompetitionNames
from .config import Config
from .discovery import discover
from .stats import get_stats
from .store import Store
from .tm import TmClient
from .values import get_value

log = logging.getLogger("rusfoot")

# сколько дней после окончания сезона игрок ещё считается «играющим в этом сезоне»
SEASON_GRACE_DAYS = 90

SPLIT = re.compile(r"^(\d{2})/(\d{2})$")
CALENDAR = re.compile(r"^(\d{4})$")


def season_end(label: str | None) -> date | None:
    """Дата окончания сезона по подписи Transfermarkt ("26/27" или "2026")."""
    text = (label or "").strip()
    match = SPLIT.match(text)
    if match:
        return date(2000 + int(match.group(2)), 6, 30)
    match = CALENDAR.match(text)
    if match:
        return date(int(match.group(1)), 12, 31)
    return None


def is_current(label: str | None, today: date | None = None) -> bool:
    end = season_end(label)
    if end is None:
        return True
    today = today or date.today()
    return (today - end).days <= SEASON_GRACE_DAYS


def split_name(full: str) -> tuple[str, str]:
    parts = (full or "").split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return "", parts[0]
    return " ".join(parts[:-1]), parts[-1]


def run(
    force_discovery: bool = False,
    force_stats: bool = False,
    limit: int | None = None,
    country_filter: list[str] | None = None,
    deploy: bool = False,
    build: bool = True,
    use_browser: bool = False,
) -> None:
    cfg = Config()
    source = cfg.section("source")
    api = TmClient(
        cfg.base_url,
        delay=source.get("delay_seconds", 1.0),
        timeout=source.get("timeout", 60),
        retries=source.get("retries", 3),
    )
    # HTML-страницы закрыты CloudFront; в облаке их читает headless-браузер,
    # а JSON-API и картинки качаются напрямую.
    html = api
    browser = None
    if use_browser:
        from .browser import BrowserClient

        browser = BrowserClient(
            cfg.base_url,
            api=api,
            timeout=source.get("timeout", 60),
            retries=source.get("retries", 3),
        )
        html = browser
    store = Store(cfg.path_for("database"))
    names = CompetitionNames(cfg, api)
    run_started = datetime.now(timezone.utc).isoformat(timespec="seconds")

    log.info("=== 1. Поиск игроков ===")
    found = discover(cfg, html, force=force_discovery, country_filter=country_filter)
    if not limit and not country_filter and len(found) < 100:
        raise RuntimeError(
            f"Поиск вернул подозрительно мало игроков ({len(found)}). "
            "Скорее всего Transfermarkt отдал заглушку вместо результатов — "
            "сайт не обновлён, данные остались прежними."
        )

    for player in found.values():
        names.add(player.get("league_id"), player.get("league"))

    log.info("=== 2. Статистика ===")
    items = list(found.values())
    if limit:
        items = items[:limit]

    processed = 0
    skipped = 0
    started = time.time()
    for index, player in enumerate(items, 1):
        pid = player["id"]
        stats = get_stats(cfg, api, pid, force=force_stats)
        if not stats or stats.get("apps", 0) <= 0:
            skipped += 1
            continue
        if not is_current(stats.get("season_label")):
            skipped += 1
            continue

        value = get_value(cfg, api, pid, force=force_stats)
        first, last = split_name(player.get("name", ""))
        season_id = stats.get("season_id")
        record = {
            "id": pid,
            "first_name": first,
            "last_name": last,
            "full_name": player.get("name"),
            "photo": None,
            "photo_src": player.get("photo"),
            "tm_url": player.get("tm_url"),
            "club": player.get("club"),
            "club_id": player.get("club_id"),
            "club_logo_src": player.get("club_logo"),
            "league": player.get("league"),
            "league_id": player.get("league_id"),
            "country": player.get("country"),
            "country_id": player.get("country_id"),
            "position": player.get("position"),
            "birth": player.get("birth"),
            "age": player.get("age"),
            "season_id": season_id,
            "season_label": stats.get("season_label"),
            "apps": stats.get("apps", 0),
            "goals": stats.get("goals", 0),
            "assists": stats.get("assists", 0),
            "minutes": stats.get("minutes", 0),
            "nt_apps": (stats.get("nt") or {}).get("apps", 0),
            "nt_goals": (stats.get("nt") or {}).get("goals", 0),
            "nt_assists": (stats.get("nt") or {}).get("assists", 0),
            "nt_minutes": (stats.get("nt") or {}).get("minutes", 0),
            "market_value": (value or {}).get("value"),
            "market_value_prev": (value or {}).get("prev"),
            "market_value_date": (value or {}).get("date"),
            "last_match": stats.get("last_match"),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        store.upsert_player(record)

        comp_rows = []
        for comp in stats.get("comps", []):
            code = comp.get("id")
            name = names.get(code)
            if name == code:
                name = names.resolve(code)
            comp_rows.append({**comp, "name": name})
        store.replace_competitions(pid, season_id, comp_rows)
        store.commit()

        processed += 1
        if index % 10 == 0 or index == len(items):
            elapsed = time.time() - started
            rate = index / elapsed if elapsed else 0
            eta = (len(items) - index) / rate if rate else 0
            log.info(
                "  %d/%d (в отчёте %d, без матчей %d) ~%.0f мин осталось",
                index, len(items), processed, skipped, eta / 60,
            )

    names.save()
    if not limit and not processed:
        raise RuntimeError(
            "Не удалось собрать статистику ни по одному игроку — похоже, изменился API "
            "Transfermarkt. Сайт не пересобран."
        )
    if not limit:
        removed = store.prune_before(run_started)
        if removed:
            log.info("убрано из отчёта устаревших игроков: %d", removed)
    store.set_meta("generated_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    store.commit()

    log.info("=== 3. Сборка сайта ===")
    if build:
        build_site(cfg, store, html)
    else:
        log.info("сборка сайта пропущена (--no-site)")

    if deploy:
        log.info("=== 4. Публикация ===")
        from .deploy import deploy_site

        deploy_site(cfg, log)

    if browser is not None:
        browser.close()
    store.close()
    log.info(
        "готово: игроков в отчёте %d, запросов к сайту %d",
        processed,
        api.requests_made + (getattr(html, "requests_made", 0) if html is not api else 0),
    )
