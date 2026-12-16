"""Точка входа: python run.py [параметры]."""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.config import Config  # noqa: E402
from src.pipeline import run  # noqa: E402


def setup_logging(cfg: Config) -> None:
    logs_dir = cfg.path_for("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    log_file = logs_dir / f"run-{stamp}.log"

    fmt = "%(asctime)s  %(message)s"
    datefmt = "%H:%M:%S"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file, encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, datefmt=datefmt, handlers=handlers)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.info("лог: %s", log_file)


def main() -> int:
    parser = argparse.ArgumentParser(description="Статистика российских футболистов за рубежом")
    parser.add_argument("--force-discovery", action="store_true", help="заново собрать список игроков")
    parser.add_argument("--force-stats", action="store_true", help="заново запросить статистику")
    parser.add_argument("--limit", type=int, default=None, help="обработать только N игроков (для теста)")
    parser.add_argument(
        "--only-country",
        type=str,
        default=None,
        help="только эти страны клуба, id через запятую (например 157,81)",
    )
    parser.add_argument("--deploy", action="store_true", help="опубликовать на GitHub Pages")
    parser.add_argument("--no-site", action="store_true", help="не пересобирать сайт")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="читать страницы через headless-браузер (нужно на IP облачных раннеров)",
    )
    parser.add_argument(
        "--setup-bot",
        nargs="?",
        const="",
        default=None,
        metavar="TOKEN",
        help="настроить кнопку меню и описание Telegram-бота (токен от BotFather)",
    )
    args = parser.parse_args()

    if args.setup_bot is not None:
        import setup_bot

        return setup_bot.main(args.setup_bot or None)

    cfg = Config()
    setup_logging(cfg)
    log = logging.getLogger("rusfoot")

    countries = [c.strip() for c in (args.only_country or "").split(",") if c.strip()]
    use_browser = args.browser or os.environ.get("RUSFOOT_BROWSER") == "1"
    try:
        run(
            force_discovery=args.force_discovery,
            force_stats=args.force_stats,
            limit=args.limit,
            country_filter=countries or None,
            deploy=args.deploy,
            build=not args.no_site,
            use_browser=use_browser,
        )
    except KeyboardInterrupt:
        log.warning("прервано пользователем — прогресс сохранён в кэше")
        return 130
    except Exception as exc:  # noqa: BLE001
        log.exception("ошибка: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
