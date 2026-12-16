"""Генерация статического сайта (JSON + фото + гербы) для Telegram Mini App."""
from __future__ import annotations

import io
import json
import logging
import re
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .config import ROOT, Config
from .store import Store
from .tm import TmClient

log = logging.getLogger("rusfoot.site")

ASSETS = ("index.html", "app.js", "styles.css", "favicon.png")

# минимальная выборка минут, ниже которой «гол+пас за 90» не показываем
MIN_MINUTES_FOR_RATE = 300


def _prepare_photo(cfg: Config, client: TmClient, player_id: str, src: str | None) -> str | None:
    """Скачивает и уменьшает фото. Возвращает относительный путь или None."""
    if not src:
        return None
    photos_dir = cfg.site_dir / "photos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    target = photos_dir / f"{player_id}.webp"
    if target.exists() and target.stat().st_size > 0:
        return f"photos/{player_id}.webp"

    big = re.sub(r"/portrait/(small|medium|header|big)/", "/portrait/big/", src)
    try:
        raw = client.download(big)
    except Exception as exc:
        log.warning("фото %s: %s", player_id, exc)
        return None

    height = int(cfg.section("site").get("photo_height", 220))
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGBA")
        ratio = height / image.height
        width = max(1, int(image.width * ratio))
        image = image.resize((width, height), Image.LANCZOS)
        # webp с альфа-каналом: вырезанный портрет нормально ложится на любую тему
        image.save(target, "WEBP", quality=82, method=4)
    except Exception as exc:
        log.warning("не смог обработать фото %s: %s", player_id, exc)
        return None
    return f"photos/{player_id}.webp"


def _prepare_logo(cfg: Config, client: TmClient, club_id: str, src: str | None) -> str | None:
    """Скачивает герб клуба и уменьшает до высоты logo_height."""
    if not src or not club_id:
        return None
    logos_dir = cfg.site_dir / "logos"
    logos_dir.mkdir(parents=True, exist_ok=True)
    target = logos_dir / f"{club_id}.webp"
    if target.exists() and target.stat().st_size > 0:
        return f"logos/{club_id}.webp"

    try:
        raw = client.download(src)
    except Exception as exc:
        log.warning("герб %s: %s", club_id, exc)
        return None

    height = int(cfg.section("site").get("logo_height", 40))
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGBA")
        ratio = height / image.height
        width = max(1, int(image.width * ratio))
        image = image.resize((width, height), Image.LANCZOS)
        image.save(target, "WEBP", quality=90, method=4)
    except Exception as exc:
        log.warning("не смог обработать герб %s: %s", club_id, exc)
        return None
    return f"logos/{club_id}.webp"


def _rate(minutes: int, apps: int, goals: int, assists: int) -> dict:
    """Производные метрики: минуты на матч и результативность за 90 минут."""
    per_match = round(minutes / apps, 1) if apps else 0.0
    if minutes >= MIN_MINUTES_FOR_RATE:
        ga90 = round((goals + assists) / minutes * 90, 2)
    else:
        ga90 = None
    return {"min_per_match": per_match, "ga_per_90": ga90}



def build_site(cfg: Config, store: Store, client: TmClient) -> None:
    site_dir = cfg.site_dir
    data_dir = site_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    for asset in ASSETS:
        src = ROOT / "webapp" / asset
        if not src.exists():
            raise FileNotFoundError(f"нет файла фронтенда: {src}")
        shutil.copy2(src, site_dir / asset)

    (site_dir / ".nojekyll").write_text("", encoding="utf-8")

    rows = store.players()
    players: list[dict] = []
    season_counter: Counter[str] = Counter()
    top_leagues = {str(code) for code in cfg.list_section("top_leagues")}
    league_top_counter: Counter[str] = Counter()

    for index, row in enumerate(rows, 1):
        photo = _prepare_photo(cfg, client, row["id"], row["photo_src"])
        logo = _prepare_logo(cfg, client, row["club_id"], row["club_logo_src"])
        competitions = [
            {
                "id": c["competition_id"],
                "name": c["competition_name"] or c["competition_id"],
                "apps": c["apps"] or 0,
                "goals": c["goals"] or 0,
                "assists": c["assists"] or 0,
                "minutes": c["minutes"] or 0,
            }
            for c in store.competitions_for(row["id"])
        ]
        season_label = row["season_label"] or ""
        if season_label:
            season_counter[season_label] += 1

        apps = row["apps"] or 0
        goals = row["goals"] or 0
        assists = row["assists"] or 0
        minutes = row["minutes"] or 0
        top = str(row["league_id"] or "") in top_leagues
        if top:
            league_top_counter[row["league"] or ""] += 1

        players.append(
            {
                "id": row["id"],
                "first": row["first_name"] or "",
                "last": row["last_name"] or "",
                "full": row["full_name"] or "",
                "photo": photo,
                "club": row["club"] or "",
                "club_logo": logo,
                "league": row["league"] or "",
                "league_id": row["league_id"] or "",
                "top_league": top,
                "country": row["country"] or "",
                "position": row["position"] or "",
                "age": row["age"],
                "season": season_label,
                "apps": apps,
                "goals": goals,
                "assists": assists,
                "minutes": minutes,
                "value": row["market_value"],
                "value_prev": row["market_value_prev"],
                "value_date": row["market_value_date"],
                "metrics": _rate(minutes, apps, goals, assists),
                "nt": {
                    "apps": row["nt_apps"] or 0,
                    "goals": row["nt_goals"] or 0,
                    "assists": row["nt_assists"] or 0,
                    "minutes": row["nt_minutes"] or 0,
                },
                "competitions": competitions,
                "url": row["tm_url"] or "",
            }
        )
        if index % 25 == 0:
            log.info("  фото/данные: %d/%d", index, len(rows))

    season = season_counter.most_common(1)[0][0] if season_counter else ""
    bot = (cfg.section("site").get("bot") or "").lstrip("@")
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "season": season,
        "seasons": [label for label, _ in season_counter.most_common()],
        "count": len(players),
        "bot": bot,
        "players": players,
    }
    (data_dir / "players.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    top_players = sum(1 for p in players if p["top_league"])
    meta = {
        "generated_at": payload["generated_at"],
        "season": season,
        "seasons": payload["seasons"],
        "count": len(players),
        "total_goals": sum(p["goals"] for p in players),
        "total_assists": sum(p["assists"] for p in players),
        "total_minutes": sum(p["minutes"] for p in players),
        "top_league_count": top_players,
        "top_leagues": [
            {"name": name, "count": count}
            for name, count in league_top_counter.most_common()
        ],
        "bot": bot,
        "source": cfg.base_url,
    }
    (data_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    log.info(
        "сайт: %d игроков, сезон %s, в топ-лигах %d", len(players), season, top_players
    )
