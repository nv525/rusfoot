"""Генерация статического сайта (JSON + фото) для Telegram Mini App."""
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

ASSETS = ("index.html", "app.js", "styles.css")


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

    for index, row in enumerate(rows, 1):
        photo = _prepare_photo(cfg, client, row["id"], row["photo_src"])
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

        players.append(
            {
                "id": row["id"],
                "first": row["first_name"] or "",
                "last": row["last_name"] or "",
                "full": row["full_name"] or "",
                "photo": photo,
                "club": row["club"] or "",
                "league": row["league"] or "",
                "country": row["country"] or "",
                "position": row["position"] or "",
                "age": row["age"],
                "season": season_label,
                "apps": row["apps"] or 0,
                "goals": row["goals"] or 0,
                "assists": row["assists"] or 0,
                "minutes": row["minutes"] or 0,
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
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "season": season,
        "seasons": [label for label, _ in season_counter.most_common()],
        "count": len(players),
        "players": players,
    }
    (data_dir / "players.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    meta = {
        "generated_at": payload["generated_at"],
        "season": season,
        "seasons": payload["seasons"],
        "count": len(players),
        "total_goals": sum(p["goals"] for p in players),
        "total_assists": sum(p["assists"] for p in players),
        "total_minutes": sum(p["minutes"] for p in players),
        "source": cfg.base_url,
    }
    (data_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    log.info("сайт: %d игроков, сезон %s", len(players), season)
