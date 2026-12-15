"""Настройка Telegram-бота под Mini App через Bot API.

Создать самого бота может только владелец аккаунта в @BotFather (Telegram требует
подтверждение по телефону), а вот всё остальное — кнопку меню, описания, проверку
ссылки — этот скрипт делает сам.

    run.bat --setup-bot 123456:AA...     :: токен от BotFather
    run.bat --setup-bot                  :: взять сохранённый токен из data/bot_token.txt
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.config import Config  # noqa: E402

TOKEN_FILE = ROOT / "data" / "bot_token.txt"
API = "https://api.telegram.org/bot{token}/{method}"

DESCRIPTION = (
    "Статистика российских футболистов, играющих за клубы вне России: матчи, голы, "
    "передачи и минуты в текущем сезоне, с разбивкой по турнирам. Данные Transfermarkt."
)
SHORT_DESCRIPTION = "Россияне за границей: статистика сезона по клубам"
MENU_TEXT = "Статистика"


class BotApi:
    def __init__(self, token: str) -> None:
        self.token = token.strip()

    def call(self, method: str, payload: dict | None = None) -> dict:
        try:
            response = requests.post(
                API.format(token=self.token, method=method), json=payload or {}, timeout=30
            )
        except requests.RequestException as exc:
            raise SystemExit(
                "Не удалось связаться с api.telegram.org:\n"
                f"  {type(exc).__name__}: {exc}\n\n"
                "Похоже, доступ к Telegram заблокирован на этом компьютере/провайдере.\n"
                "Варианты:\n"
                "  • включить VPN и повторить команду;\n"
                "  • прописать прокси: set HTTPS_PROXY=http://host:port и повторить;\n"
                "  • настроить кнопку вручную в @BotFather: /setmenubutton -> выбрать бота ->\n"
                f"    вставить {site_url(Config())} -> задать название кнопки."
            )
        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(f"{method}: некорректный ответ Telegram ({response.status_code})")
        if not data.get("ok"):
            raise RuntimeError(
                f"{method}: {data.get('description') or response.status_code}"
            )
        return data.get("result")


def site_url(cfg: Config) -> str:
    repo = (cfg.section("site").get("repo") or "").strip("/")
    owner, _, name = repo.partition("/")
    return f"https://{owner.lower()}.github.io/{name}/"


def read_token(token: str | None) -> str:
    if token and token.strip():
        return token.strip()
    if TOKEN_FILE.exists():
        saved = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if saved:
            return saved
    raise SystemExit(
        "Нужен токен бота.\n"
        "1) Откройте @BotFather в Telegram\n"
        "2) /newbot, придумайте имя и username\n"
        "3) Скопируйте токен вида 123456789:AAH... и запустите:\n"
        "   run.bat --setup-bot 123456789:AAH..."
    )


def main(token: str | None = None) -> int:
    token = read_token(token)
    cfg = Config()
    url = site_url(cfg)
    api = BotApi(token)

    me = api.call("getMe")
    username = me.get("username")
    print(f"Бот: @{username} ({me.get('first_name')})")

    api.call(
        "setChatMenuButton",
        {
            "menu_button": {
                "type": "web_app",
                "text": MENU_TEXT,
                "web_app": {"url": url},
            }
        },
    )
    print(f"Кнопка меню -> {url}")

    api.call("setMyDescription", {"description": DESCRIPTION})
    api.call("setMyShortDescription", {"short_description": SHORT_DESCRIPTION})
    print("Описание обновлено")

    button = api.call("getChatMenuButton")
    print("Проверка кнопки:", json.dumps(button, ensure_ascii=False))

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(token.strip(), encoding="utf-8")
    print(f"Токен сохранён в {TOKEN_FILE} (папка data/ не попадает в git)")

    print(f"\nГотово. Откройте https://t.me/{username} и нажмите «{MENU_TEXT}».")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
