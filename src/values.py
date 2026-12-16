"""Рыночная стоимость игрока и её последнее изменение."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from .config import Config
from .tm import TmClient

log = logging.getLogger("rusfoot.values")

# внутренний JSON-эндпоинт Transfermarkt: полная история стоимости
API = "https://tmapi.transfermarkt.technology/player/{player_id}/market-value-history"

CACHE_VERSION = 2


def _history(raw: dict | None) -> list[dict]:
    data = (raw or {}).get("data") or {}
    rows = data.get("history") or []
    clean: list[dict] = []
    for row in rows:
        value = (row.get("marketValue") or {}).get("value")
        date = (row.get("marketValue") or {}).get("determined")
        if not isinstance(value, (int, float)) or not date:
            continue
        clean.append({"value": int(value), "date": str(date)[:10]})
    clean.sort(key=lambda item: item["date"])
    return clean


def aggregate(raw: dict | None) -> dict | None:
    history = _history(raw)
    if not history:
        return None
    current = history[-1]
    # 0 означает «стоимость снята» — показываем «нет данных», а не 0 €
    if current["value"] <= 0:
        return None
    previous = history[-2] if len(history) > 1 else None
    return {
        "value": current["value"],
        "date": current["date"],
        "prev": previous["value"] if previous else None,
        "prev_date": previous["date"] if previous else None,
    }


def cache_path(cfg: Config, player_id: str) -> Path:
    folder = cfg.cache_dir / "values"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{player_id}.json"


def get_value(
    cfg: Config, client: TmClient, player_id: str, force: bool = False
) -> dict | None:
    ttl = float(cfg.section("cache").get("values_ttl_days", 7)) * 86400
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

    raw = client.get_json(API.format(player_id=player_id))
    result = aggregate(raw)
    path.write_text(
        json.dumps({"v": CACHE_VERSION, "ts": time.time(), "data": result}, ensure_ascii=False),
        encoding="utf-8",
    )
    return result
