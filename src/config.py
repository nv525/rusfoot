"""Загрузка конфигурации проекта."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class Config:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else ROOT / "config.yaml"
        self.raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}

    def section(self, name: str) -> dict:
        return dict(self.raw.get(name) or {})

    def list_section(self, name: str) -> list:
        return list(self.raw.get(name) or [])

    def path_for(self, key: str) -> Path:
        rel = (self.raw.get("paths") or {}).get(key)
        if not rel:
            raise KeyError(f"paths.{key} не задан в config.yaml")
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def base_url(self) -> str:
        return self.section("source")["base_url"].rstrip("/")

    @property
    def cache_dir(self) -> Path:
        p = ROOT / (self.section("cache").get("dir") or "data/cache")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def site_dir(self) -> Path:
        p = ROOT / (self.section("site").get("dir") or "site")
        p.mkdir(parents=True, exist_ok=True)
        return p
