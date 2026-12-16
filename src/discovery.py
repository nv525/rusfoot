"""Сбор списка российских игроков за рубежом через расширенный поиск Transfermarkt."""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from bs4 import BeautifulSoup

from .config import Config
from .tm import TmClient

log = logging.getLogger("rusfoot.discovery")

CACHE_VERSION = 2
FORM_PATH = "/detailsuche/spielerdetail/suche"

POSITION_MAP = {
    "Torwart": "Вратарь",
    "Abwehr": "Защитник",
    "Mittelfeld": "Полузащитник",
    "Sturm": "Нападающий",
}

SPACES = re.compile(r"\s+")


def _clean(value: str | None) -> str | None:
    if not value:
        return None
    return SPACES.sub(" ", value).strip() or None


def load_form(client: TmClient) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Считывает поля поисковой формы и список стран."""
    status, html = client.get_page(FORM_PATH)
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", id="spieler-detail-suche")
    if form is None:
        title = soup.title.get_text(strip=True) if soup.title else ""
        raise RuntimeError(
            "Не найдена форма расширенного поиска: "
            f"HTTP {status}, заголовок «{title}», {len(html)} байт. "
            "Похоже, Transfermarkt отдал заглушку или страницу блокировки."
        )

    fields: dict[str, str] = {}
    for el in form.find_all(["input", "select"]):
        name = el.get("name")
        if not name:
            continue
        if el.name == "select":
            opt = el.find("option", selected=True)
            fields[name] = opt.get("value", "") if opt else ""
        else:
            kind = el.get("type", "text")
            if kind in ("checkbox", "radio") and not el.has_attr("checked"):
                continue
            fields[name] = el.get("value", "")

    countries: list[tuple[str, str]] = []
    select = soup.find("select", {"name": "Detailsuche[w_land_id]"})
    if select:
        for opt in select.find_all("option"):
            value = opt.get("value", "")
            if value.isdigit():
                countries.append((value, opt.get_text(strip=True)))
    return fields, countries


def parse_rows(html: str, base_url: str) -> tuple[list[dict], int]:
    """Разбирает строки таблицы результатов. Возвращает (игроки, всего_страниц)."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="items")
    if table is None:
        return [], 0

    players: list[dict] = []
    rows = table.find_all("tr", class_=lambda c: c and ("odd" in c or "even" in c))
    for tr in rows:
        cells = tr.find_all("td", recursive=False)
        if len(cells) < 5:
            continue
        link = tr.find("a", href=re.compile(r"/profil/spieler/\d+"))
        if link is None:
            continue

        club_cell = cells[4]
        club_link = club_cell.find("a", href=re.compile(r"/verein/\d+"))
        if club_link is None:
            # колонка клуба пустая (бывает в нефильтрованной выдаче) — пропускаем
            continue

        pid = re.search(r"/profil/spieler/(\d+)", link["href"]).group(1)

        photo = None
        img = cells[1].find("img")
        if img and img.get("src") and "default.jpg" not in img["src"]:
            photo = img["src"]

        position = None
        inner_rows = cells[1].find_all("tr")
        if len(inner_rows) > 1:
            sub = inner_rows[1].find_all("td")
            if sub:
                position = _clean(sub[0].get_text(strip=True))
        if not position:
            german = cells[0].get("title") or ""
            position = POSITION_MAP.get(german, german or None)

        dob_text = _clean(cells[2].get_text(" ", strip=True))
        age = None
        m = re.search(r"\((\d{1,2})\)", dob_text or "")
        if m:
            age = int(m.group(1))

        club = _clean(club_link.get("title"))
        club_id = None
        m = re.search(r"/verein/(\d+)", club_link.get("href", ""))
        if m:
            club_id = m.group(1)

        club_logo = None
        crest = club_cell.find("img", src=re.compile(r"/wappen/"))
        if crest and crest.get("src"):
            club_logo = crest["src"].replace("/verysmall/", "/medium/")

        league_link = club_cell.find("a", href=re.compile(r"/wettbewerb/[A-Z0-9]+"))
        league = _clean(league_link.get("title")) if league_link else None
        league_id = None
        if league_link:
            m = re.search(r"/wettbewerb/([A-Z0-9]+)", league_link.get("href", ""))
            if m:
                league_id = m.group(1)

        flag = club_cell.find("img", class_="flaggenrahmen")
        country = _clean(flag.get("title")) if flag else None
        country_id = None
        if flag:
            m = re.search(r"/(\d+)\.png", flag.get("src", ""))
            if m:
                country_id = m.group(1)

        players.append(
            {
                "id": pid,
                "name": _clean(link.get_text(strip=True) or link.get("title") or ""),
                "tm_url": base_url + link["href"],
                "photo": photo,
                "position": position,
                "birth": dob_text,
                "age": age,
                "club": club,
                "club_id": club_id,
                "club_logo": club_logo,
                "league": league,
                "league_id": league_id,
                "country": country,
                "country_id": country_id,
            }
        )

    pages = [int(x) for x in re.findall(r"[?&]page=(\d+)", html)]
    return players, max(pages) if pages else 1


def _query(
    client: TmClient,
    fields: dict[str, str],
    country_id: str,
    citizenship_id: str,
    tier: int | None = None,
    page: int | None = None,
) -> str:
    data = dict(fields)
    data["Detailsuche[land_id]"] = citizenship_id
    data["Detailsuche[w_land_id]"] = country_id
    data["Detailsuche[aktiv]"] = "1"
    if tier is not None:
        data["Detailsuche[art_neu][]"] = str(tier)
    path = FORM_PATH + (f"?page={page}" if page and page > 1 else "")
    return client.post_html(path, data)


def _fetch_country_tier(
    client: TmClient,
    fields: dict[str, str],
    country_id: str,
    citizenship_id: str,
    tier: int | None,
    base_url: str,
) -> list[dict]:
    html = _query(client, fields, country_id, citizenship_id, tier)
    players, pages = parse_rows(html, base_url)
    if pages > 1:
        for page in range(2, pages + 1):
            extra_html = _query(client, fields, country_id, citizenship_id, tier, page)
            extra, _ = parse_rows(extra_html, base_url)
            if not extra:
                break
            known = {p["id"] for p in players}
            fresh = [p for p in extra if p["id"] not in known]
            if not fresh:
                break
            players.extend(fresh)
    return players


def discover(
    cfg: Config,
    client: TmClient,
    force: bool = False,
    country_filter: list[str] | None = None,
) -> dict[str, dict]:
    """Возвращает словарь {player_id: данные игрока}.

    Логика: сначала одним запросом проверяем, есть ли вообще россияне в клубах
    страны. Если есть — уточняем по дивизионам (1–6). Фильтр по дивизиону
    возвращает только тех, кто реально играл в этом дивизионе в текущем
    сезоне, и сам отсекает юношеские и резервные первенства.
    """
    filters = cfg.section("filters")
    citizenship = str(filters.get("citizenship_id", 141))
    excluded = {str(x) for x in filters.get("excluded_countries", [])}
    divisions = [int(x) for x in filters.get("divisions", [1, 2, 3, 4, 5, 6])]
    ttl = float(cfg.section("cache").get("discovery_ttl_days", 30)) * 86400

    cache_dir = cfg.cache_dir / "discovery"
    cache_dir.mkdir(parents=True, exist_ok=True)

    log.info("загружаю форму поиска")
    fields, countries = load_form(client)
    log.info("стран в фильтре: %d", len(countries))

    players: dict[str, dict] = {}
    for position, (country_id, country_name) in enumerate(countries, 1):
        if country_id in excluded:
            continue
        if country_filter and country_id not in country_filter:
            continue

        cache_file: Path = cache_dir / f"{country_id}.json"
        data = None
        if cache_file.exists() and not force:
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                if (
                    cached.get("v") == CACHE_VERSION
                    and time.time() - float(cached.get("ts", 0)) < ttl
                ):
                    data = cached
            except (ValueError, OSError):
                data = None

        if data is None:
            probe = _fetch_country_tier(client, fields, country_id, citizenship, None, cfg.base_url)
            found: list[dict] = []
            if probe:
                seen: set[str] = set()
                for tier in divisions:
                    for player in _fetch_country_tier(
                        client, fields, country_id, citizenship, tier, cfg.base_url
                    ):
                        if player["id"] not in seen:
                            seen.add(player["id"])
                            found.append(player)
                log.info("%s: %d", country_name, len(found))
            data = {"v": CACHE_VERSION, "ts": time.time(), "country": country_name, "players": found}
            cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        for player in data["players"]:
            player = dict(player)
            if not player.get("country"):
                player["country"] = country_name
            if not player.get("country_id"):
                player["country_id"] = country_id
            players[player["id"]] = player

        if position % 25 == 0:
            log.info("  проверено стран: %d/%d, найдено игроков: %d", position, len(countries), len(players))

    log.info("всего найдено игроков: %d", len(players))
    return players
