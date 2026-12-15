"""Публикация статического сайта на GitHub Pages."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .config import ROOT, Config

GIT = Path(r"C:\Program Files\Git\cmd\git.exe")
GH = Path(r"C:\Program Files\GitHub CLI\gh.exe")


def _run(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"команда {' '.join(args)} упала ({result.returncode}):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def _git() -> str:
    if GIT.exists():
        return str(GIT)
    return "git"


def _gh() -> str:
    if GH.exists():
        return str(GH)
    return "gh"


def deploy_site(cfg: Config, log) -> None:
    site = cfg.section("site")
    repo = site.get("repo") or "nv525/rusfoot"
    branch = site.get("branch") or "main"
    docs = cfg.site_dir

    if not (docs / "index.html").exists():
        raise FileNotFoundError(f"нет собранного сайта в {docs}")

    git = _git()
    gh = _gh()

    if not (ROOT / ".git").exists():
        log.info("git init")
        _run([git, "init", "-b", branch], ROOT)
        _run([git, "remote", "add", "origin", f"https://github.com/{repo}.git"], ROOT, check=False)

    # в свежем репозитории может не быть подписи автора коммита
    if not _run([git, "config", "user.email"], ROOT, check=False).stdout.strip():
        login = repo.split("/")[0]
        _run([git, "config", "user.email", f"{login}@users.noreply.github.com"], ROOT, check=False)
        _run([git, "config", "user.name", login], ROOT, check=False)

    _run([git, "add", "-A"], ROOT)

    status = _run([git, "status", "--porcelain"], ROOT).stdout.strip()
    if status:
        _run([git, "commit", "-m", "Обновление данных"], ROOT)
    else:
        log.info("изменений нет, коммит не нужен")

    log.info("push -> %s/%s", repo, branch)
    push = _run([git, "push", "-u", "origin", branch], ROOT, check=False)
    if push.returncode != 0:
        raise RuntimeError(f"git push не прошёл:\n{push.stdout}\n{push.stderr}")

    # включаем Pages, если ещё не включён
    check = _run([gh, "api", f"repos/{repo}/pages"], ROOT, check=False)
    if check.returncode != 0:
        log.info("включаю GitHub Pages (ветка %s, папка /%s)", branch, docs.name)
        created = _run(
            [
                gh,
                "api",
                "-X",
                "POST",
                f"repos/{repo}/pages",
                "-f",
                f"source[branch]={branch}",
                "-f",
                f"source[path]=/{docs.name}",
            ],
            ROOT,
            check=False,
        )
        if created.returncode != 0:
            log.warning("не удалось включить Pages автоматически: %s", created.stderr.strip())
    else:
        log.info("GitHub Pages уже включён")

    log.info(
        "готово. Адрес сайта: https://%s.github.io/%s/",
        repo.split("/")[0].lower(),
        repo.split("/")[1],
    )
