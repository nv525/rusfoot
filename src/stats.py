"""Статистика игрока: агрегация покомандных данных Transfermarkt по сезону."""
from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path

from .config import Config
from .tm import TmClient

log = logging.getLogger("rusfoot.stats")

# внутренний JSON-эндпоинт: открыт и с домашнего IP, и с раннеров GitHub
API = "https://tmapi.transfermarkt.technology/player/{player_id}/performance-game"

# менять при изменении правил агрегации, чтобы кэш статистики пересчитался
CACHE_VERSION = 4

# сколько последних сезонов запрашивать: текущий и предыдущий.
# seasonId у Transfermarkt — год начала сезона (2026 = «26/27» или «2026»).
SEASONS_BACK = 1


def _perf_url(player_id: str) -> str:
    year = date.today().year
    seasons = "&".join(f"seasonIds[]={year - back}" for back in range(SEASONS_BACK + 1))
    return API.format(player_id=player_id) + "?" + seasons


def _played(entry: dict) -> bool:
    state = (entry.get("statistics", {}).get("generalStatistics") or {}).get("participationState")
    return state == "played"


def _season_info(entry: dict) -> dict:
    return (entry.get("gameInformation") or {}).get("season") or {}


def _date(entry: dict) -> str:
    return ((entry.get("gameInformation") or {}).get("date") or {}).get("dateTimeUTC") or ""


# competitionTypeId 7 — юношеские первенства; их коды начинаются с JGD.
# Российские турниры (RU1, RU2, RUP...) не считаем: отчёт про игру за границей.
YOUTH_TYPES = {7}
YOUTH_PREFIXES = ("JGD",)
EXCLUDED_PREFIXES = ("RU",)


def _skip_competition(competition_id: str | None, type_id: int | None) -> bool:
    if type_id in YOUTH_TYPES:
        return True
    code = str(competition_id or "")
    return code.startswith(YOUTH_PREFIXES) or code.startswith(EXCLUDED_PREFIXES)


def aggregate(raw: dict) -> dict | None:
    data = (raw or {}).get("data") or {}
    entries = data.get("performance") or []
    played = [e for e in entries if _played(e)]
    if not played:
        return None

    def is_club_game(entry: dict) -> bool:
        info = entry.get("gameInformation") or {}
        return not info.get("isNationalGame") and not _skip_competition(
            info.get("competitionId"), info.get("competitionTypeId")
        )

    club_games = [e for e in played if is_club_game(e)]
    if not club_games:
        return None

    latest = max(club_games, key=_date)
    latest_info = latest.get("gameInformation") or {}
    latest_season = latest_info.get("season") or {}
    season_id = latest_info.get("seasonId")
    season_key = (season_id, (latest_season.get("display") or "").strip())

    def same_season(info: dict) -> bool:
        # один и тот же seasonId бывает у календарных и осенне-весенних турниров
        # (например, Беларусь-2026 и Россия 25/26), поэтому сравниваем и подпись
        return (info.get("seasonId"), ((info.get("season") or {}).get("display") or "").strip()) == season_key

    season_label = season_key[1] or str(season_id or "")

    comps: dict[str, dict] = {}
    totals = {"apps": 0, "goals": 0, "assists": 0, "minutes": 0}
    national = {"apps": 0, "goals": 0, "assists": 0, "minutes": 0}

    for entry in played:
        info = entry.get("gameInformation") or {}
        if not same_season(info):
            continue
        stats = entry.get("statistics") or {}
        goals = (stats.get("goalStatistics") or {}).get("goalsScoredTotal") or 0
        assists = (stats.get("goalStatistics") or {}).get("assists") or 0
        minutes = (stats.get("playingTimeStatistics") or {}).get("playedMinutes") or 0

        if info.get("isNationalGame"):
            for key, value in (("apps", 1), ("goals", goals), ("assists", assists), ("minutes", minutes)):
                national[key] += value
            continue

        comp_id = info.get("competitionId") or "?"
        if _skip_competition(comp_id, info.get("competitionTypeId")):
            continue
        bucket = comps.setdefault(comp_id, {"id": comp_id, "apps": 0, "goals": 0, "assists": 0, "minutes": 0})
        bucket["apps"] += 1
        bucket["goals"] += goals
        bucket["assists"] += assists
        bucket["minutes"] += minutes
        totals["apps"] += 1
        totals["goals"] += goals
        totals["assists"] += assists
        totals["minutes"] += minutes

    return {
        "season_id": season_id,
        "season_label": season_label,
        "last_match": _date(latest)[:10],
        **totals,
        "nt": national,
        "comps": sorted(comps.values(), key=lambda c: c["minutes"], reverse=True),
    }


def cache_path(cfg: Config, player_id: str) -> Path:
    folder = cfg.cache_dir / "stats"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{player_id}.json"


def get_stats(cfg: Config, client: TmClient, player_id: str, force: bool = False) -> dict | None:
    ttl = float(cfg.section("cache").get("stats_ttl_hours", 6)) * 3600
    path = cache_path(cfg, player_id)
    if path.exists() and not force:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if (
                cached.get("v") == CACHE_VERSION
                and time.time() - float(cached.get("ts", 0)) < ttl
            ):
                return cached.get("data")
        except (ValueError, OSError):
            pass

    raw = client.get_json(_perf_url(player_id))
    if not raw:
        return None
    result = aggregate(raw)
    path.write_text(
        json.dumps({"v": CACHE_VERSION, "ts": time.time(), "data": result}, ensure_ascii=False),
        encoding="utf-8",
    )
    return result
