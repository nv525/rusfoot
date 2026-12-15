"use strict";

/* Русские за границей — Mini App для Telegram.
   Данные: data/players.json (генерируется скриптом сборки). */

const state = {
  all: [],
  filtered: [],
  meta: null,
  sort: "minutes",
  query: "",
  country: "",
  league: "",
  position: "",
};

const el = (id) => document.getElementById(id);
const listEl = el("list");
const sheetEl = el("sheet");
const sheetBody = el("sheet-body");
const emptyEl = el("empty");

const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;

/* ------------------------------------------------------------ утилиты */

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function initial(name) {
  const text = (name || "").trim();
  return text ? text.charAt(0).toUpperCase() : "?";
}

function haptic(kind) {
  if (!tg || !tg.HapticFeedback) return;
  try {
    if (kind === "select") tg.HapticFeedback.selectionChanged();
    else tg.HapticFeedback.impactOccurred("light");
  } catch (_) {
    /* не критично */
  }
}

const plural = (n, one, few, many) => {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return few;
  return many;
};

const matchesLabel = (n) => `${n} ${plural(n, "матч", "матча", "матчей")}`;

/* --------------------------------------------------------- тема Telegram */

function applyTelegramTheme() {
  if (!tg) return;
  const p = tg.themeParams || {};
  const root = document.documentElement;
  const map = {
    "--bg": p.bg_color,
    "--text": p.text_color,
    "--muted": p.hint_color,
    "--card": p.secondary_bg_color,
    "--accent": p.link_color || p.button_color,
  };
  Object.entries(map).forEach(([key, value]) => {
    if (value) root.style.setProperty(key, value);
  });
  if (p.secondary_bg_color) {
    root.style.setProperty("--border", p.secondary_bg_color);
  }
  document.body.classList.add("tg");
  if (tg.setHeaderColor) {
    try {
      tg.setHeaderColor(p.bg_color || "#ffffff");
    } catch (_) {}
  }
}

/* -------------------------------------------------------------- рендеринг */

function fillSelect(node, values, allLabel) {
  const current = node.value;
  const options = [`<option value="">${allLabel}</option>`];
  values.forEach((value) => {
    options.push(`<option value="${esc(value)}">${esc(value)}</option>`);
  });
  node.innerHTML = options.join("");
  if (values.includes(current)) node.value = current;
}

function buildFilters() {
  const countries = [...new Set(state.all.map((p) => p.country).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "ru")
  );
  const leagues = [...new Set(state.all.map((p) => p.league).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "ru")
  );
  const positions = [...new Set(state.all.map((p) => p.position).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, "ru")
  );
  fillSelect(el("country"), countries, "Все страны");
  fillSelect(el("league"), leagues, "Все турниры");
  fillSelect(el("position"), positions, "Все амплуа");
}

const SORTERS = {
  minutes: (a, b) => b.minutes - a.minutes || b.goals - a.goals,
  goals: (a, b) => b.goals - a.goals || b.assists - a.assists || a.minutes - b.minutes,
  assists: (a, b) => b.assists - a.assists || b.goals - a.goals,
  apps: (a, b) => b.apps - a.apps || b.minutes - a.minutes,
  name: (a, b) => a.full.localeCompare(b.full, "ru"),
};

function matchesQuery(player, query) {
  if (!query) return true;
  const haystack = `${player.full} ${player.club} ${player.league} ${player.country}`.toLowerCase();
  return haystack.includes(query);
}

function cardHtml(player) {
  const photo = player.photo
    ? `<img class="avatar" src="${esc(player.photo)}" alt="${esc(player.full)}" loading="lazy" width="56" height="56">`
    : `<div class="avatar-placeholder">${esc(initial(player.full))}</div>`;
  const meta = [player.position, player.country, player.season].filter(Boolean).join(" · ");
  const club = [player.club, player.league].filter(Boolean).join(" · ");
  return `
    <article class="card" data-id="${esc(player.id)}" role="button" tabindex="0">
      ${photo}
      <div class="card-main">
        <div class="card-name">${esc(player.full)}</div>
        <div class="card-sub">${esc(club)}</div>
        <div class="card-meta">${esc(meta)}</div>
      </div>
      <div class="stats">
        <div class="stat"><b>${player.apps}</b><span>матчи</span></div>
        <div class="stat"><b>${player.goals}</b><span>голы</span></div>
        <div class="stat"><b>${player.assists}</b><span>ассисты</span></div>
        <div class="stat"><b>${player.minutes.toLocaleString("ru-RU")}</b><span>минуты</span></div>
      </div>
    </article>`;
}

function render() {
  const query = state.query.trim().toLowerCase();
  const rows = state.all.filter((player) => {
    if (state.country && player.country !== state.country) return false;
    if (state.league && player.league !== state.league) return false;
    if (state.position && player.position !== state.position) return false;
    return matchesQuery(player, query);
  });
  rows.sort(SORTERS[state.sort] || SORTERS.minutes);
  state.filtered = rows;

  listEl.innerHTML = rows.map(cardHtml).join("");
  emptyEl.classList.toggle("hidden", rows.length > 0);

  const total = state.all.length;
  el("count").textContent =
    rows.length === total
      ? `${total} ${plural(total, "футболист", "футболиста", "футболистов")}`
      : `${rows.length} из ${total}`;
  updateBackButton();
}

function updateBackButton() {
  if (!tg || !tg.BackButton) return;
  try {
    if (!sheetEl.classList.contains("hidden")) tg.BackButton.show();
    else tg.BackButton.hide();
  } catch (_) {}
}

/* ------------------------------------------------------------ карточка */

function sheetHtml(player) {
  const photo = player.photo
    ? `<img class="player-photo" src="${esc(player.photo)}" alt="${esc(player.full)}" width="76" height="76">`
    : `<div class="avatar-placeholder" style="width:76px;height:76px;border-radius:18px;font-size:24px">${esc(
        initial(player.full)
      )}</div>`;

  const club = [player.club, player.country].filter(Boolean).join(" · ");
  const seasonText = player.season ? `Сезон ${player.season}` : "";

  const rows = player.competitions
    .map(
      (c) => `
      <tr>
        <td>${esc(c.name)}</td>
        <td>${c.apps}</td>
        <td>${c.goals}</td>
        <td>${c.assists}</td>
        <td>${c.minutes.toLocaleString("ru-RU")}</td>
      </tr>`
    )
    .join("");

  const nt = player.nt || {};
  const ntText =
    nt.apps > 0
      ? `<div class="nt-row">
           <span>Сборная России:</span>
           <span>${nt.apps} ${plural(nt.apps, "матч", "матча", "матчей")} · ${nt.goals} ${plural(
          nt.goals,
          "гол",
          "гола",
          "голов"
        )} · ${nt.assists} ${plural(nt.assists, "передача", "передачи", "передач")}</span>
         </div>`
      : "";

  return `
    <div class="player-head">
      ${photo}
      <div>
        <h2>${esc(player.full)}</h2>
        <p>${esc(club)}</p>
        <p>${esc([player.position, seasonText].filter(Boolean).join(" · "))}</p>
      </div>
    </div>
    <div class="tiles">
      <div class="tile"><b>${player.apps}</b><span>матчи</span></div>
      <div class="tile"><b>${player.goals}</b><span>голы</span></div>
      <div class="tile"><b>${player.assists}</b><span>ассисты</span></div>
      <div class="tile"><b>${player.minutes.toLocaleString("ru-RU")}</b><span>минуты</span></div>
    </div>
    <div class="section-title">По турнирам</div>
    <table class="table">
      <thead>
        <tr><th>Турнир</th><th>И</th><th>Г</th><th>А</th><th>Мин</th></tr>
      </thead>
      <tbody>
        ${rows}
        <tr class="total">
          <td>Всего за клуб</td>
          <td>${player.apps}</td>
          <td>${player.goals}</td>
          <td>${player.assists}</td>
          <td>${player.minutes.toLocaleString("ru-RU")}</td>
        </tr>
      </tbody>
    </table>
    ${ntText}
    ${
      player.url
        ? `<a class="tm-link" href="${esc(player.url)}" target="_blank" rel="noopener">Профиль на Transfermarkt</a>`
        : ""
    }`;
}

function openSheet(playerId) {
  const player = state.all.find((p) => p.id === playerId);
  if (!player) return;
  sheetBody.innerHTML = sheetHtml(player);
  sheetEl.classList.remove("hidden");
  document.body.classList.add("no-scroll");
  haptic("select");
  updateBackButton();
}

function closeSheet() {
  if (sheetEl.classList.contains("hidden")) return;
  sheetEl.classList.add("hidden");
  document.body.classList.remove("no-scroll");
  updateBackButton();
}

/* ------------------------------------------------------------- события */

function bind() {
  let timer = null;
  el("search").addEventListener("input", (event) => {
    const value = event.target.value;
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.query = value;
      render();
    }, 120);
  });

  el("country").addEventListener("change", (event) => {
    state.country = event.target.value;
    haptic();
    render();
  });
  el("league").addEventListener("change", (event) => {
    state.league = event.target.value;
    haptic();
    render();
  });
  el("position").addEventListener("change", (event) => {
    state.position = event.target.value;
    haptic();
    render();
  });
  el("sort").addEventListener("change", (event) => {
    state.sort = event.target.value;
    haptic();
    render();
  });

  listEl.addEventListener("click", (event) => {
    const card = event.target.closest(".card");
    if (card) openSheet(card.dataset.id);
  });
  listEl.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const card = event.target.closest(".card");
    if (!card) return;
    event.preventDefault();
    openSheet(card.dataset.id);
  });

  el("sheet-close").addEventListener("click", closeSheet);
  sheetEl.addEventListener("click", (event) => {
    if (event.target === sheetEl) closeSheet();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSheet();
  });

  if (tg && tg.BackButton) {
    tg.BackButton.onClick(closeSheet);
  }
}

/* -------------------------------------------------------------- загрузка */

function renderHeader() {
  const meta = state.meta || {};
  const seasonChip = el("season-chip");
  const seasons = (meta.seasons || []).filter(Boolean);
  if (seasons.length) {
    const shown = seasons.slice(0, 3).join(", ");
    const tail = seasons.length > 3 ? "…" : "";
    seasonChip.textContent =
      seasons.length === 1 ? `Сезон ${shown}` : `Сезоны: ${shown}${tail}`;
    seasonChip.classList.remove("hidden");
  }
  const updated = el("updated");
  if (meta.generated_at) {
    const date = new Date(meta.generated_at);
    const text = date.toLocaleDateString("ru-RU", {
      day: "numeric",
      month: "long",
      year: "numeric",
    });
    updated.textContent = `Обновлено ${text}`;
  }
}

async function init() {
  if (tg) {
    try {
      tg.ready();
      tg.expand();
      if (tg.enableClosingConfirmation) tg.enableClosingConfirmation();
    } catch (_) {}
    applyTelegramTheme();
  }

  try {
    const response = await fetch("data/players.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const payload = await response.json();
    state.meta = payload;
    state.all = (payload.players || []).slice();
  } catch (error) {
    listEl.innerHTML = "";
    emptyEl.textContent = "Не удалось загрузить данные. Попробуйте позже.";
    emptyEl.classList.remove("hidden");
    console.error(error);
    return;
  }

  buildFilters();
  renderHeader();
  bind();
  render();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
