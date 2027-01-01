"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const ic = (name, size = 20) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
const money = (n) => Number(n).toLocaleString("ru-RU") + " ₽";
const day = (v) => new Date(v + "T12:00:00");
const dateLabel = (v, long = false) =>
  day(v)
    .toLocaleDateString("ru-RU", {
      day: "numeric",
      month: long ? "long" : "short",
      ...(long ? { year: "numeric" } : {}),
    })
    .replaceAll(".", "")
    .replace(" г", "");
const plural = (n, forms) =>
  n +
  " " +
  forms[
    n % 100 >= 11 && n % 100 <= 14
      ? 2
      : n % 10 === 1
        ? 0
        : n % 10 >= 2 && n % 10 <= 4
          ? 1
          : 2
  ];
const nights = (n) => plural(+n, ["ночь", "ночи", "ночей"]);
const people = (n) => plural(+n, ["турист", "туриста", "туристов"]);
const photo = (t) =>
  t.startsWith("upload-") ? "/media/" + t : "/static/img/" + t + ".webp";
const iconButton = (a, i, label, id = "", cls = "") =>
  `<button type="button" data-a="${a}" data-id="${esc(id)}" aria-label="${esc(label)}" title="${esc(label)}" class="round ${cls}">${ic(i)}</button>`;
const statusNames = {
  new: "Новая",
  contact: "В работе",
  confirmed: "Подтверждена",
  completed: "Завершена",
  cancelled: "Отменена",
};
function paymentLabel(o) {
  if (o.refunded) return o.refunded === o.total ? "Возврат" : "Частичный возврат";
  if (o.paid && !["confirmed","completed"].includes(o.state)) return "Оплата на сверке · место не подтверждено";
  if (o.paid) return "Оплачено";
  if (o.requote) return "Цена на согласовании · оплата приостановлена";
  if (!o.hold) return "";
  if (o.hold.returned) return "Учебный возврат";
  if (!o.hold.settled) return "Учебный резерв";
  return o.hold.captured ? "Учебный расчёт" : "Резерв снят";
}
function badge(o) {
  const label = paymentLabel(o);
  return `<span class="pill ${o.state}">${statusNames[o.state]}${label ? " · " + label : ""}</span>`;
}
const logo = `<a class="logo" href="/"><img alt="" width="46" height="46" src="/static/logo.svg"><b>Mango<span>Travel</span></b></a>`;
const wrap = (html) => `<div class="wrap inner">${html}</div>`;
const main = $("#main"),
  dlg = $("#dialog"),
  pop = $("#popover");
const initial = () => ({
  q: "",
  date: "",
  duration: "",
  people: 2,
  category: "",
  budget: "",
  sort: "popular",
});
let data,
  filters = initial(),
  favs = [],
  slide = 0,
  timer,
  orders = [],
  calendarMonth,
  selectedDay,
  bookingKey,
  cardTour;
const actions = {};
const params = new URLSearchParams(location.search);
for (const key in filters) if (params.has(key)) filters[key] = params.get(key);
filters.people = Math.min(12, Math.max(1, parseInt(filters.people) || 2));
if (!/^\d{4}-\d\d-\d\d$/.test(filters.date) || isNaN(day(filters.date)))
  filters.date = "";
function toast(text) {
  clearTimeout(timer);
  let t = $("#toast");
  t.hidden = false;
  t.textContent = text;
  timer = setTimeout(() => (t.hidden = true), 3400);
}
async function clearTripCopy() {
  await tripVault.sync(null, true).catch(() => {
    alert("Для удаления локальной копии очистите данные сайта в браузере.");
  });
}
async function api(url, payload, signal) {
  // Logout is a local privacy action even if the server response is lost.
  if (url === "logout") await clearTripCopy();
  const r = await fetch("/api/" + url, {
    signal,
    headers: {
      "X-Mango": "1",
      ...(payload ? { "Content-Type": "application/json" } : {}),
    },
    ...(payload ? { method: "POST", body: JSON.stringify(payload) } : {}),
  });
  const v = await r.json().catch(() => ({}));
  if (!r.ok)
    throw Object.assign(
      Error(v.detail || "Не получилось связаться с сервером."),
      { status: r.status, current: v.current },
    );
  if (["auth", "mini"].includes(url)) await clearTripCopy();
  return v;
}
function modal(title, body, wide = false) {
  pop.hidden = true;
  dlg.className = wide ? "wide" : "";
  dlg.innerHTML = `<div class="row dialog-head"><h2 id="dialog-title">${esc(title)}</h2>${iconButton("close", "X", "Закрыть")}</div>${body}`;
  dlg.setAttribute("aria-labelledby", "dialog-title");
  if (!dlg.open) dlg.showModal();
  dlg.scrollTop = 0;
}
const submit = (id, fn) => {
  const form = $(id);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const button = form.querySelector("button[type=submit]"),
      alert = form.querySelector("[role=alert]");
    if (button.disabled) return;
    if (alert) alert.textContent = "";
    button.disabled = true;
    try {
      await fn(Object.fromEntries(new FormData(form)), form);
    } catch (err) {
      if (alert) alert.textContent = err.message;
      else toast(err.message);
    } finally {
      button.disabled = false;
    }
  };
};
const errorBlock = '<p role="alert"></p>';
const link = (url, name, cls = "") =>
  `<a class="${cls}" href="${esc(url)}">${name}</a>`;
const go = (url) => location.assign(url);
const noResult = (icName, title, msg, cta) =>
  `<div class="empty">${ic(icName, 38)}<h2>${title}</h2><p>${msg}</p>${cta}</div>`;
function nav() {
  const account = data.role
    ? `<a href="/account" class="login">${ic("UserRound", 19)} Кабинет</a>`
    : `<button class="login" data-a="login">${ic("UserRound", 19)} Войти</button>`;
  $("#header").innerHTML = `<div class="wrap top">${logo}
 <nav>${link("/catalog", "Каталог туров")}<button data-a="countries">Направления ${ic("ChevronDown", 15)}</button><button data-a="about">О нас</button><button data-a="help">Помощь</button></nav>
 <div class="tools"><a href="/favorites" class="saved" aria-label="Избранное">${ic("Heart", 22)}<span>Избранное</span><b id="fav-count"></b></a>${account}${iconButton("menu", "Menu", "Меню", "", "mobile")}</div></div>`;
  $("#footer").innerHTML =
    `<div class="wrap"><div class="row">${logo}<div class="footer-links"><a href="/account">Мои заявки</a><button data-a="privacy">Конфиденциальность</button><a href="/admin">Сотрудникам</a><button data-a="help">Помощь</button></div></div>
 <p>${data.demo ? "Демонстрационный каталог. Направления, цены и даты приведены для примера. Бронирования у поставщиков не выполняются." : esc(data.company)} ${esc(data.support)}</p></div>`;
  paintFav();
}
function paintFav() {
  $("#fav-count").textContent = favs.length || "";
  const shortlist = $("#mc-shortlist");
  if (shortlist) {
    const count = data.tours.filter((t) => favs.includes(t.id)).length;
    shortlist.innerHTML =
      `<b>Mango Compare</b>` +
      (count > 1
        ? `<button class="soft" data-a="compare">Сравнить избранное · ${count}</button>`
        : `<small>${count ? "Добавьте ещё один тур" : "Добавьте два тура"} в избранное, чтобы сравнить цены для группы</small>`);
  }
  $$("[data-a=fav]").forEach((b) => {
    const set = favs.includes(+b.dataset.id);
    b.setAttribute("aria-pressed", set);
    b.setAttribute(
      "aria-label",
      (b.title = set ? "Убрать из избранного" : "Добавить в избранное"),
    );
  });
}
function readLocal() {
  try {
    const l = JSON.parse(localStorage.mtFav || "[]");
    return Array.isArray(l) ? l.filter(Number.isInteger) : [];
  } catch {
    return [];
  }
}
async function favorite(b) {
  const id = +b.dataset.id,
    newList = favs.includes(id) ? favs.filter((v) => v !== id) : [...favs, id];
  if (data.role) await api("favorites", { ids: newList });
  else
    try {
      localStorage.mtFav = JSON.stringify(newList);
    } catch {}
  favs = newList;
  if (location.pathname === "/favorites") favorites();
  paintFav();
}
const slides = [
  ["phi-phi", "Пхи-Пхи", "Таиланд"],
  ["cappadocia", "Каппадокия", "Турция"],
  ["maldives", "Атолл Ари", "Мальдивы"],
];
function hero() {
  return `<section class="hero">
 <img id="scenery" alt="" fetchpriority="high" src="${photo(slides[0][0])}">
 <div class="wrap billboard">
 <div class="hero-copy"><h1>Путешествия,<br>которые <span>вдохновляют<svg viewBox="0 0 390 22" preserveAspectRatio="none" aria-hidden="true"><path d="M3 17Q140 -5 341 8L387 15Q335 11 208 12Q141 12 3 22Z" fill="#ffbf32"/></svg></span></h1>
 <p>Туры по России и всему миру от Mango Travel</p></div>
 <div class="slidebar"><div class="pager">${slides.map((s, i) => `<button data-a="slide" data-id="${i}" aria-label="${s[1]}" aria-current="${i === 0}"></button>`).join("")}</div>
 <div class="slide-control"><span id="where">${ic("MapPin", 17)} Пхи-Пхи, Таиланд</span>${iconButton("prev", "ChevronLeft", "Предыдущий слайд")}${iconButton("next", "ChevronRight", "Следующий слайд")}</div></div></div></section>`;
}
function setSlide(i) {
  slide = (i + slides.length) % slides.length;
  const [pic, place, country] = slides[slide];
  $("#scenery").src = photo(pic);
  $("#scenery").className = "image" + slide;
  $("#where").innerHTML = ic("MapPin", 17) + " " + place + ", " + country;
  $$(".pager button").forEach((b, j) =>
    b.setAttribute("aria-current", j === slide),
  );
}
const durations = {
  "": "Любая",
  "1-3": "1–3 ночи",
  "4-6": "4–6 ночей",
  "7-9": "7–9 ночей",
  "10-90": "От 10 ночей",
};
function searchBox() {
  if (!Object.hasOwn(durations, filters.duration)) filters.duration = "";
  return `<div class="search-box" id="search">
 ${[
   ["destination", "MapPin", "Куда", filters.q || "Все направления"],
   [
     "when",
     "CalendarDays",
     "Когда",
     filters.date ? dateLabel(filters.date, true) : "Любые даты",
   ],
   ["duration", "Moon", "Длительность", durations[filters.duration] || "Любая"],
   ["guests", "Users", "Туристы", people(filters.people)],
 ]
   .map(
     ([action, i, name, value]) =>
       `<button class="field" data-a="${action}" aria-haspopup="true">${ic(i, 24)}<span><small>${name}</small><b>${esc(value)}</b></span>${ic("ChevronDown", 16)}</button>`,
   )
   .join("")}
 <button class="primary search-cta" data-a="search">${ic("Search", 21)} Найти туры</button></div>`;
}
function homePage() {
  const popular = [
    ...data.tours.filter((t) => t.featured),
    ...data.tours.filter((t) => !t.featured),
  ].slice(0, 4);
  const picks = [
    ...new Map(data.tours.map((t) => [t.country, t])).values(),
  ].slice(0, 6);
  main.innerHTML =
    hero() +
    `<div class="wrap search-wrap">${searchBox()}</div>
 <div class="wrap home">
 <section><div class="row title"><h2>Популярные туры</h2><a class="all" href="/catalog">Все туры ${ic("ArrowRight", 19)}</a></div>
 ${cards(popular)}</section>
 <section><div class="row title"><h2>Куда поехать</h2><button data-a="countries" class="all">Все направления ${ic("ArrowRight", 19)}</button></div>
 <div class="places">${picks.map((t) => `<a href="/catalog?q=${encodeURIComponent(t.country)}"><img loading="lazy" src="${photo(t.image)}" alt=""><b>${esc(t.country)}</b></a>`).join("")}</div></section>
 <div class="inspire">${ic("Compass", 44)}<div><h2>Подберём путешествие?</h2><p>Укажите бюджет и интересы, и мы подскажем, куда поехать.</p></div><button class="primary" data-a="match">Подобрать тур ${ic("ArrowRight")}</button></div>
 </div>`;
}
function avail(t, selectedDate = filters.date, ignoreRoom=false) {
  return Object.keys(t.slots).filter(
    (d) =>
      t.slots[d] >= filters.people &&
      (!(+filters.budget > 0) || fare(t, d) <= +filters.budget) &&
      (!selectedDate || d === selectedDate) && tripPlanner.fits(t,d,undefined,ignoreRoom),
  );
}
const query = () =>
  new URLSearchParams(
    Object.entries(filters).filter(([k, v]) => v !== initial()[k] && v !== ""),
  ).toString();
function cards(tours) {
  return `<div class="cards">${tours
    .map((t, i) => {
      const choices = avail(t);
      if (filters.sort !== "date" && !tripPlanner.chronological())
        choices.sort((a, b) => fare(t, a) - fare(t, b));
      const first =
        choices[0] ||
        Object.keys(t.slots).find((d) => t.slots[d] >= filters.people);
      const snapshot = first
        ? `data-trip-price="${fare(t, first) * filters.people}"`
        : "";
      const url =
        "/tour/" +
        t.id +
        "?" +
        new URLSearchParams({ people: filters.people, date: first || "" });
      return `<article class="tour" data-tour-id="${t.id}"><a href="${url}" ${snapshot} class="photo"><img loading="${i < 4 ? "eager" : "lazy"}" src="${photo(t.image)}" alt="${esc(t.place)}">
 <span class="photo-tag">${ic("MapPin", 15)}${esc(t.country)}</span></a>
 ${iconButton("fav", "Heart", "Добавить в избранное", t.id, "heart")}
 <a class="tour-info" href="${url}" ${snapshot}>${mangoCompare.sponsor(t)}<h3>${esc(t.title)}</h3><div class="detail">${ic("CalendarDays", 16)} ${first ? dateLabel(first) : "Нет мест"} <i></i> ${nights(t.nights)}</div><div class="price"><div><b>${first ? money(fare(t, first)) : "Нет мест"}</b> <small>${first ? "/ чел." : ""}</small></div>${ic("ArrowUpRight", 21)}</div>${first ? `<small class="mc-group">${people(filters.people)} · ${money(fare(t, first) * filters.people)}</small>` : ""}</a></article>`;
    })
    .join("")}</div>`;
}
const norm = (s) => s.toLowerCase().trim().replaceAll("ё", "е");
const option = (v, label, value) =>
  `<option value="${esc(v)}" ${String(v) === String(value) ? "selected" : ""}>${esc(label)}</option>`;
const field = (label, body) => `<label>${label}${body}</label>`;
const input = (label, name, value = "", attrs = "") =>
  field(label, `<input name="${name}" value="${esc(value)}" ${attrs}>`);
function catalog() {
  main.innerHTML =
    wrap(`<div class="row title"><h1>Каталог туров</h1><button class="all" data-a="match">${ic("Compass")} Подобрать тур</button></div>${searchBox()}
 <div class="filters">${["", ...data.categories].map((c) => `<button class="chip" data-a="category" aria-pressed="${filters.category === c}" data-id="${esc(c)}">${esc(c || "Все туры")}</button>`).join("")}
 <button class="chip" data-a="budget">${ic("SlidersHorizontal", 16)} ${+filters.budget ? "До " + money(filters.budget) : "Бюджет"}</button></div>
 <details id="planner" class="mt-planner"></details><div id="leaveHint"></div>
 <div id="mc-shortlist" aria-live="polite"></div><div class="row sort"><span id="results"></span><select id="sort" aria-label="Сортировка">${Object.entries(
   {
     popular: "По популярности",
     total: "По сумме за группу",
     low: "Сначала дешевле",
     high: "Сначала дороже",
     date: "Ближайшие даты",
   },
 )
   .map(([k, s]) => option(k, s, filters.sort))
   .join("")}</select></div><div id="tours"></div>`);
  tripPlanner.mount();
  $("#sort").onchange = (e) => {
    filters.sort = e.target.value;
    renderResults();
  };
  renderResults();
  freshness();
}
function matchesTrip(t) {
  const range =
    (Object.hasOwn(durations, filters.duration) && filters.duration) || "1-90";
  const [min, max] = range.split("-").map(Number);
  return (
    norm(t.country + " " + t.place + " " + t.title).includes(norm(filters.q)) &&
    (!filters.category || t.category === filters.category) &&
    min <= t.nights &&
    t.nights <= max
  );
}
function calendarDates() {
  // Keep all dates selectable when changing only the current departure.
  return data.tours.filter(matchesTrip).flatMap((t) => avail(t, ""));
}
function renderResults() {
  const list = data.tours.filter((t) => matchesTrip(t) && avail(t).length);
  tripPlanner.suggest(list);
  if (!list.length) mangoCompare.emptySearch(filters,tripPlanner.shortage());
  if (filters.sort === "total")
    list.sort(
      (a, b) => filters.people * lowFare(a) - filters.people * lowFare(b),
    );
  if (filters.sort === "low") list.sort((a, b) => lowFare(a) - lowFare(b));
  if (filters.sort === "high") list.sort((a, b) => lowFare(b) - lowFare(a));
  if (filters.sort === "date")
    list.sort((a, b) => avail(a)[0].localeCompare(avail(b)[0]));
  $("#results").innerHTML =
    plural(list.length, ["тур", "тура", "туров"]) +
    ` <button class="text" data-a="reset">Сбросить</button>`;
  $("#tours").innerHTML = list.length
    ? cards(list)
    : noResult(
        "Search",
        "Нет подходящих туров",
        "Попробуйте другие даты или число туристов.",
        link("/catalog", "Все туры", "primary"),
      );
  mangoCompare.watchCards();
  history.replaceState({}, "", "/catalog" + (query() ? "?" + query() : ""));
  paintFav();
}
function searchChanged() {
  pop.hidden = true;
  if (location.pathname === "/catalog") catalog();
  else $("#search").outerHTML = searchBox();
}
function dropdown(btn, content) {
  if (!pop.hidden && pop.dataset.name === btn.dataset.a) {
    pop.hidden = true;
    return false;
  }
  pop.dataset.name = btn.dataset.a;
  pop.innerHTML = content;
  pop.hidden = false;
  const b = btn.getBoundingClientRect(),
    w = pop.offsetWidth;
  pop.style.left = Math.max(10, Math.min(innerWidth - w - 10, b.left)) + "px";
  pop.style.top = b.bottom + scrollY + 8 + "px";
  if (b.bottom + pop.offsetHeight > innerHeight)
    pop.scrollIntoView({ block: "nearest", behavior: "smooth" });
  return true;
}
function destination(b) {
  if (
    !dropdown(
      b,
      `<input placeholder="Страна, город или тур" aria-label="Страна, город или тур" id="place-search" value="${esc(filters.q)}"><div class="choices" id="places"></div>`,
    )
  )
    return;
  const box = $("#place-search");
  function found() {
    const q = box.value.trim(),
      matches = data.tours.filter((t) =>
        norm(t.country + " " + t.place + " " + t.title).includes(norm(q)),
      );
    $("#places").innerHTML =
      `<button data-a="place" data-id="">${ic("Globe2", 18)} Все направления</button>` +
      [...new Set(matches.map((t) => t.country))]
        .map(
          (v) =>
            `<button data-a="place" data-id="${esc(v)}">${ic("MapPin", 18)}${esc(v)}</button>`,
        )
        .join("") +
      matches
        .map(
          (t) =>
            `<button data-a="place" data-id="${esc(t.place)}">${ic("Compass", 18)}${esc(t.place)} <small>${esc(t.country)}</small></button>`,
        )
        .join("");
  }
  box.oninput = found;
  box.onkeydown = (e) => {
    if (e.key === "Enter") {
      filters.q = box.value.trim();
      searchChanged();
    }
  };
  found();
  box.focus({ preventScroll: true });
  box.select();
}
function calendar() {
  const first = new Date(
    calendarMonth.getFullYear(),
    calendarMonth.getMonth(),
    1,
  );
  const month = first
    .toLocaleDateString("ru-RU", { month: "long", year: "numeric" })
    .replace(" г.", "");
  const dates = new Set(calendarDates());
  const days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  pop.innerHTML = `<div class="row">${iconButton("month", "ChevronLeft", "Назад", -1)}<b>${month}</b>${iconButton("month", "ChevronRight", "Вперёд", 1)}</div>
 <div class="calendar">${["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((s) => "<small>" + s + "</small>").join("")}${"<i></i>".repeat((first.getDay() + 6) % 7)}
 ${Array.from({ length: days }, (_, i) => {
   const d =
     first.getFullYear() +
     "-" +
     String(first.getMonth() + 1).padStart(2, 0) +
     "-" +
     String(i + 1).padStart(2, 0);
   return `<button data-a="day" data-id="${d}" aria-pressed="${d === filters.date}" ${dates.has(d) ? "" : "disabled"}>${i + 1}</button>`;
 }).join(
   "",
 )}</div><small>Выделены доступные даты начала тура</small><button data-a="day" data-id="" class="text">Любые даты</button>`;
}
function guests(b) {
  if (
    dropdown(
      b,
      `<div class="row"><b>Туристы</b><div class="counter">${iconButton("adjust", "Minus", "Уменьшить", -1)}<strong id="amount">${filters.people}</strong>${iconButton("adjust", "Plus", "Увеличить", 1)}</div></div><p>Единая цена за каждого участника.</p><button class="primary full" data-a="acceptGuests">Готово</button>`,
    )
  )
    $("#amount").textContent = filters.people;
}
const bullets = (s) =>
  `<ul class="included">${s
    .split("\n")
    .filter(Boolean)
    .map((v) => `<li>${ic("Check", 17)}${esc(v)}</li>`)
    .join("")}</ul>`;
const route = (s) =>
  s
    .split("\n")
    .filter(Boolean)
    .map(
      (v, i) =>
        `<div class="day"><b>День ${i + 1}</b><span>${esc(v)}</span></div>`,
    )
    .join("");
const countSelect = (n, max = 12) =>
  `<select name="people">${Array.from({ length: max }, (_, i) => option(i + 1, people(i + 1), n)).join("")}</select>`;
function detail(t) {
  if (!t) {
    main.innerHTML = wrap(
      noResult(
        "MapPin",
        "Этот тур недоступен",
        "Выберите другой маршрут.",
        link("/catalog", "В каталог", "primary"),
      ),
    );
    return;
  }
  cardTour = t;
  shortlist.seen(t);
  const dates = Object.entries(t.slots).filter(([d, n]) => n > 0);
  const first =
    (Object.hasOwn(t.slots, params.get("start")) &&
      t.slots[params.get("start")] > 0 &&
      params.get("start")) ||
    avail(t)[0] ||
    dates[0]?.[0];
  main.innerHTML =
    wrap(`<div class="row crumbs"><a class="text" href="/catalog">${ic("ArrowLeft", 18)} Каталог туров</a><div class="tools">${iconButton("share", "Share2", "Поделиться")}${iconButton("fav", "Heart", "Добавить в избранное", t.id)}</div></div>
 <div class="tour-layout"><section><img class="cover" src="${photo(t.image)}" alt="${esc(t.place)}"><div class="detail">${ic("MapPin", 17)} ${esc([t.country,t.region,t.district,t.place].filter(Boolean).join(" · "))} <i></i> ${nights(t.nights)}</div>
 ${mangoCompare.sponsor(t)}<h1>${esc(t.title)}</h1><p class="lead">${esc(t.description)}</p>${data.role==="client"?'<details id="tour-correction"></details>':""}</section>
 <aside class="box booking"><h2><span id="unit">${money(fare(t, first))}</span> <small>/ чел.</small></h2>
 ${
   t.search_only
     ? '<p role="status">Пока доступен только поиск. Проверяем отмену брони у поставщика.</p>'
     : dates.length
     ? `${mangoCompare.dates}<form id="choose">${field("Дата начала", `<select name="start">${dates.map(([d, n]) => option(d, dateLabel(d, true) + " · " + money(fare(t, d)) + " · " + plural(n, ["место", "места", "мест"]), first)).join("")}</select>`)}
 ${field("Туристы", countSelect(filters.people))}
 <div id="mc-price" aria-live="polite"></div><div class="row bill"><b>Итого</b><b id="total"></b></div>${errorBlock}<button type="submit" class="primary full">Оставить заявку ${ic("ArrowRight", 18)}</button></form>
 <p>${t.supplier ? "Проверим цену и наличие у оператора " + esc(t.supplier) + "." : "После отправки заявки держим места " + data.hold_minutes + " мин. без предоплаты."}</p>`
     : "<p>Свободных мест нет.</p>"
 }
 ${data.demo ? "<small>Демонстрационный тур. Реальные брони не оформляются.</small>" : ""}</aside>
 <section class="program"><h2>Программа тура</h2>${route(t.program)}${landmarks(t)}${routeAccess(t)}${data.role?`<a class="soft" href="/account?section=brief&trip=${t.id}-${esc(t.dates.find(d=>d===params.get("start"))||t.dates[0])}">Сведения о заезде и подписка</a>`:""}${Family.panel(t)}${Itinerary.panel()}${TripDesk.panel()}
 <details id="route-checks" class="mt-planner"><summary>Проверить планы на поездку</summary>
 <p>Учебные примеры. Замените значения данными из своих документов. Расчёты остаются в этой вкладке. Они не подтверждают бронирование и не заменяют правила перевозчика.</p>
 <label>Тема<select></select></label><form autocomplete="off"><div class="mt-window"></div>
 <button class="primary" type="submit">Проверить план</button><output aria-live="polite"></output></form></details>
 <details class="mt-planner" id="bike-check"><summary>Велотрек по дням · импорт и GPX</summary>
 <p>Запреты берутся из вашего файла. Каждая точка должна находиться в пределах 150 км от одной из остановок. Данные остаются здесь. Участки не соединяются автоматически.</p>
 <p>Пример участка в массиве JSON. При запрете укажите closed со значением true и отдельный массив detour с точками согласованного объезда.</p>
 <code style="overflow-wrap:anywhere">[{"day":1,"closed":false,"points":[{"lat":55.75,"lon":37.62},{"lat":55.76,"lon":37.61}]}]</code>
 <label>JSON до 1 МБ<input type="file" id="bike-track" accept=".json,application/json"></label><div aria-live="polite"></div></details>
 ${data.role==="staff"?'<details id="tourTranslation"></details>':""}<h2>В стоимость входит</h2>${bullets(t.includes)}
 <p>Дорога до места встречи и обратно, визы и личные расходы оплачиваются отдельно, если в описании не указано иное.</p></section></div>`);
  bindWidths();
  Itinerary.bind();
  TripDesk.bind();
  RouteChecks.bind(t);
  TourEditor.report(t);
  if(data.role==="staff")TourLanguages.bind(t);
  if(data.role==="client" && !t.supplier && Object.keys(t.slots).length) waitForTour(t);
  Family.update(t,"");
  if (window.L) initRoute(t);
  if (dates.length && !t.search_only) {
    const f = $("#choose");
    const wanted = params.get("start") || filters.date;
    if (wanted && !(t.slots[wanted] > 0)) {
      f.elements.start.add(new Option("Выберите новую дату", ""), 0);
      f.elements.start.value = "";
    }
    mangoCompare.bindDates(t);
    function calc() {
      Family.update(t,f.elements.start.value);
      const count = +f.elements.people.value;
      if (!f.elements.start.value) {
        $("#unit").textContent = "—";
        $("#total").textContent = "—";
        f.querySelector("button").disabled = true;
        f.querySelector("[role=alert]").textContent =
          "Прежняя дата недоступна. Выберите другую.";
        mangoCompare.dateWarning(t, "", count, true);
        return;
      }
      $("#unit").textContent = money(fare(t, f.elements.start.value));
      $("#total").textContent = money(count * fare(t, f.elements.start.value));
      const bad = t.slots[f.elements.start.value] < count;
      f.querySelector("button").disabled = bad;
      mangoCompare.dateWarning(t, f.elements.start.value, count, bad);
      f.querySelector("[role=alert]").textContent = bad
        ? "Недостаточно мест. Измените дату или число туристов."
        : "";
      // The in-page refresh rebuilds the form from the original URL parameters.
      params.set("start", f.elements.start.value);
      filters.people = count;
      history.replaceState(
        {},
        "",
        location.pathname + "?" + new URLSearchParams(new FormData(f)),
      );
    }
    f.onchange = calc;
    calc();
    submit("#choose", (v) => booking(t, v.start, +v.people));
  } else mangoCompare.dateWarning(t, "", filters.people, true);
  paintFav();
}
function booking(t, start, n) {
  bookingKey = Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) =>
    v.toString(16).padStart(2, "0"),
  ).join("");
  modal(
    "Заявка на тур",
    `<div class="summary"><b>${esc(t.title)}</b><p>${dateLabel(start, true)} · ${people(n)} · ${money(fare(t, start) * n)}</p></div>
 <form id="book">${mangoCompare.changeNote(t, start, n, true)}${input("Ваше имя", "name", "", 'required minlength="2" maxlength="90" autocomplete="name" placeholder="Иван Петров"')}
 ${input("Телефон", "phone", "", 'type="tel" required minlength="7" maxlength="28" placeholder="+7 900 000-00-00" autocomplete="tel"')}
 ${input("Электронная почта · по желанию", "email", data.telegram ? "" : data.email || "", 'type="email" maxlength="180"')}
 ${n > 1 ? input("Возраст детей через запятую · если едут", "ages", "", "placeholder='5, 10' maxlength=32") + "<small>Укажите возраст на дату поездки. Цена за каждого участника одинаковая.</small>" : ""}
 ${mangoCompare.insurancePanel(t, start, n)}
 ${field("Пожелания", '<textarea name="message" rows="2" maxlength="1000" placeholder="Например, нужен детский стул"></textarea>')}
 ${data.demo ? '<p class="notice">Деморежим. Для проверки используйте вымышленные контакты.</p>' : ""}
 <label class="check"><input type="checkbox" name="consent" required><span>Согласен на обработку данных для ответа на заявку. <a href="/?privacy=1" target="_blank" class="text">Условия</a></span></label>
 ${errorBlock}<button type="submit" class="primary full">Отправить заявку</button></form>`,
  );
  draftTrip(t,start,n);
  const formId = mangoCompare.token();
  mangoCompare.bindForm(t, formId);
  const getPolicy = mangoCompare.bindInsurance(t, start, n);
  submit("#book", async (v, form) => {
    delete v["mc-option"];
    if (v.ages && !/^\s*\d{1,2}(\s*,\s*\d{1,2})*\s*$/.test(v.ages))
      throw Error("Укажите возраст детей числами через запятую.");
    const r = await api("orders", {
      ...v,
      comparison: {
        ...mangoCompare.selection(t, start, n),
        form: formId,
        agree: !!$("#mc-agree")?.checked,
      },
      policy: getPolicy(),
      ages: v.ages ? v.ages.split(",").map(Number) : [],
      reserve: !t.supplier,
      consent: v.consent === "on",
      tour_id: t.id,
      version: t.version,
      start,
      people: n,
      key: bookingKey,
    }).catch((err) => {
      if (err.status === 409 && /страховк/i.test(err.message))
        form.dispatchEvent(new Event("mc-expired"));
      if (err.message === "На эту дату не хватает мест.")
        mangoCompare.dateWarning(t, start, n, true);
      if (err.message === "Выберите актуальную дату.")
        mangoCompare.invalidDate(t);
      if (
        err.status === 409 &&
        form.isConnected &&
        !form.querySelector(".mc-reload")
      ) {
        const retry = document.createElement("a");
        retry.className = "text mc-reload";
        retry.href = location.href;
        retry.textContent = "Загрузить актуальные условия тура";
        form.querySelector("[role=alert]").after(retry);
      }
      throw err;
    });
    if (!form.isConnected)
      return toast("Заявка сохранена в разделе «Мои заявки».");
    modal(
      "Заявка принята",
      `<div class="success">${ic("CheckCircle2", 46)}<h2>${esc(r.code)}</h2><p>${esc(t.title)} · ${dateLabel(start, true)}</p></div>
 ${holdText({ ...r, supplier: t.supplier, state: "new" })}<p>${data.demo ? "Заявка сохранена в демонстрационной базе." : "Менеджер проверит места и свяжется с вами."} ${data.role ? "Статус доступен в вашем кабинете." : "Статус доступен в этом браузере в течение 30 дней. Войдите здесь, чтобы привязать заявку к кабинету."}</p><a class="primary full" href="/account">Мои заявки ${ic("ArrowRight")}</a>`,
    );
  });
}
function favorites() {
  const list = data.tours.filter((t) => favs.includes(t.id));
  main.innerHTML = wrap(
    `<div class="row title"><h1>Избранное</h1>${list.length > 1 ? '<button class="soft" data-a="compare">Сравнить туры</button>' : ""}</div>${data.role?'<button class="soft" id="teamPlans">Совместный выбор</button>':"<p>Войдите в кабинет, чтобы выбирать тур вместе.</p>"}${shortlist.changes(list)}${list.length ? cards(list) : noResult("Heart", "Здесь будут любимые туры", "Нажмите на сердечко на фотографии тура.", link("/catalog", "Выбрать тур", "primary"))}`,
  );
  if($("#teamPlans"))$("#teamPlans").onclick=()=>TripGroups.overview().catch(e=>toast(e.message));
  mangoCompare.watchCards();
  paintFav();
}
function compare() {
  function render(n) {
    // Compare the same group across all tours; never reduce its size silently.
    const list = data.tours
      .filter((t) => favs.includes(t.id))
      .map((t) => {
        const first = Object.keys(t.slots)
          .filter((d) => t.slots[d] >= n)
          .sort((a, b) => fare(t, a) - fare(t, b) || a.localeCompare(b))[0];
        return { t, first, total: first ? fare(t, first) * n : Infinity };
      })
      .sort((a, b) => a.total - b.total);
    modal(
      "Mango Compare · туры",
      `
      <p>Минимальная стоимость для всей группы на доступные даты. Платные услуги вне программы в расчёт не входят.</p>
      ${field("Состав группы", countSelect(n))}
      <div class="table-wrap mc-table"><table><thead><tr><th>Тур</th><th>Ночей</th><th>За человека</th><th>За группу</th><th>Дата заезда</th></tr></thead>
        <tbody>${list
          .map(({ t, first, total }) => {
            const title = first
              ? `<a class="text" href="/tour/${t.id}?start=${first}&people=${n}" data-trip-price="${total}">${esc(t.title)}</a>`
              : esc(t.title);
            return `<tr><td>${mangoCompare.sponsor(t)}${title}</td><td data-label="Ночей">${t.nights}</td><td data-label="За человека">${first ? money(fare(t, first)) : "—"}</td><td data-label="За группу"><b>${first ? money(total) : "Нет мест"}</b></td><td data-label="Дата заезда">${first ? dateLabel(first, true) : "—"}</td></tr>`;
          })
          .join("")}</tbody></table></div><details class="mt-planner" id="compareServices"></details>`,
      true,
    );
    shortlist.pin(list,n);
    tripPlanner.compare(list);
    $("#dialog select[name=people]").onchange = (e) => render(+e.target.value);
  }
  render(filters.people);
}
function login(register = false, staff = false) {
  modal(
    staff
      ? "Вход для сотрудников"
      : register
        ? "Создать аккаунт"
        : "Войти в Mango Travel",
    `<form id="auth">
 ${input("Электронная почта", "email", "", 'type="email" required autocomplete="username"')}
 ${input("Пароль", "password", "", `type="password" required maxlength="128" autocomplete="${register ? "new-password" : "current-password"}" ${register ? 'minlength="10" placeholder="От 10 символов"' : ""}`)}
 ${errorBlock}<button type="submit" class="primary full">${register ? "Зарегистрироваться" : "Войти"}</button></form>
 ${staff ? "" : `<button class="text space" data-a="${register ? "login" : "register"}">${register ? "У меня уже есть аккаунт" : "Зарегистрироваться"}</button>`}`,
  );
  submit("#auth", async (v) => {
    await api("auth", { ...v, register });
    const saved = readLocal();
    if (saved.length) {
      const me = await api("home");
      await api("favorites", {
        ids: [...new Set([...saved, ...me.favorites])],
      });
      localStorage.removeItem("mtFav");
      localStorage.removeItem("mtIgnoredPlaces");
    }
    location.reload();
  });
}
function orderHTML(o) {
  return `<article class="box order"><div class="row"><b>${o.code}</b>${badge(o)}</div><h2>${esc(o.title)}</h2><p>${dateLabel(o.start, true)} · ${people(o.people)} · ${money(o.total)}</p>
 ${o.hold ? `<p>Учебный резерв · ${money(o.hold.reserved)}${o.hold.settled ? ` · списано ${money(o.hold.captured)} · освобождено ${money(o.hold.released)}` : ""}</p>` : ""}
 ${o.net !== o.total ? `<p><strong>С учётом корректировок · ${money(o.net)}</strong></p>${o.hold ? "" : "<p>Нужна сверка с менеджером. Корректировка документа не подтверждает возврат денег.</p>"}` : ""}
 ${chatEntry(o)}${travelBudget.link(o)}${mangoCompare.policy(o)}${window.opsReminders(o)}${holdText(o)}${filesFor(o)}${o.refunded ? "<p>Возвращено " + money(o.refunded) + "</p>" : ""}
 <div class="buttons"><button class="soft" data-a="document" data-id="${o.code}">${ic("Printer", 16)} Маршрут и заявка</button>
 ${["new", "contact"].includes(o.state) ? `<button class="text" data-a="cancel" data-id="${o.code}">Отменить заявку</button>` : ""}
 ${o.requote&&o.price_offer?.state==="pending"&&o.version===o.price_offer.version&&o.state==="confirmed"?`<p>Новая цена ${money(o.price_offer.after)} вместо ${money(o.price_offer.before)} · ${esc(o.price_offer.reason)} · ${esc(o.price_offer.comment)}. Согласование не списывает деньги.</p>${["accept","decline"].map(choice=>`<button class="soft" data-a="replyPrice" data-choice="${choice}" data-id="${o.code}">${choice==="accept"?"Согласовать сумму":"Отклонить цену"}</button>`).join("")}`:""}
 ${data.payment && !o.requote && !o.hold && o.net === o.total && !(data.self_receipt && o.supplier) && o.state === "confirmed" && !o.paid ? `<button class="primary" data-a="pay" data-id="${o.code}">${data.mango_demo ? "Mango Bank · учебный счёт / проверка" : "Перейти к оплате"}</button>` : ""}</div></article>`;
}
async function account() {
  orders = await api("mine");
  const guestBilling = !data.role && orders.length > 0;
  const sectionAllowed = data.role || (guestBilling && params.get("section") === "suppliers");
  if (sectionAllowed && !params.has("return") && await tripSection("/account")) return;
  main.innerHTML =
    wrap(`<div class="row title"><h1>Мои заявки</h1><div class="buttons">${data.role === "staff" ? link("/admin", "Панель сотрудника", "soft") : ""}${data.role ? '<button data-a="logout" class="text">Выйти</button>' : '<button data-a="login" class="soft">Войти</button>'}</div></div>
 <p>${data.role ? esc(data.email) : "Показаны гостевые заявки этого браузера. Чтобы отслеживать их на других устройствах, войдите или зарегистрируйтесь здесь."}</p>
 ${data.role || guestBilling ? tripNavigation("/account") : ""}
 ${orders.some(o=>o.state==="confirmed")?window.roomSwap.entry(false):""}
 ${orders.length ? orders.map(orderHTML).join("") : noResult("Luggage", "Заявок пока нет", "Найдите интересный маршрут в каталоге.", link("/catalog", "Каталог туров", "primary"))}`);
  await tripGuideFromLink();
  const code = params.get("return");
  if (code && data.payment && orders.some((o) => o.code === code)) {
    history.replaceState({}, "", "/account");
    params.delete("return");
    await pay(code, false);
  }
}
function showDocument(o) {
  modal(
    "Заявка " + o.code,
    `<section class="document"><b>Mango Travel · ${statusNames[o.state]} ${data.demo ? "· Демо" : ""}</b>
 <h2>${esc(o.title)}</h2><p>${esc(o.route)} · ${dateLabel(o.start, true)} · ${nights(o.nights)}</p><h3>${people(o.people)} · ${money(o.total)}</h3>${route(o.program)}
 <h3>Включено</h3>${bullets(o.includes)}<p>Это маршрут и расчёт по заявке. Для поездки нужны документы от туроператора.</p></section>
 <p>Копия сформирована ${esc(new Date().toLocaleString("ru-RU"))}. Версия заявки: ${esc(o.version ?? "не указана")}. После сохранения PDF статус, цены и изменения маршрута автоматически не обновляются. Перед поездкой сверьтесь с менеджером.</p>
 <button class="primary" data-a="print">${ic("Printer")} Печать или PDF</button>`,
    true,
  );
}
async function pay(code, redirect = true) {
  const result = await api(
    "orders/" + code + "/payment" + (redirect ? "" : "/check"),
    {},
  );
  if (result.status === "demo-hold") {
    toast("Бронь использует учебный резерв. Откройте сервис поездки.");
  } else if (result.paid) {
    toast(
      data.mango_demo ? "Демо-оплата подтверждена без списания" : "Оплачено",
    );
    await account();
  } else if (result.url && redirect) go(result.url);
  else
    toast(
      result.status === "canceled"
        ? "Платёж отменён"
        : result.status === "inactive"
          ? "Активного платежа нет"
          : data.mango_demo
            ? "Учебный счёт ожидает подтверждения в Mango Bank"
            : "Оплата пока не подтверждена",
    );
}
function match() {
  modal(
    "Подобрать тур",
    `<form id="match">${input("Место или интересы", "query", filters.q.slice(0,80), "maxlength=80 placeholder='Например, Кападокия'")}<div class="two">${field("Туристы", countSelect(filters.people))}${input("Минимум ночей", "min_nights", "", "type=number min=1 max=90")} </div>${input("Дата начала · по желанию", "start", filters.date, "type=date min=" + data.today)}${input("Бюджет на человека, ₽", "budget", filters.budget, "type=number min=1 placeholder=100000")}
 ${field("Что вам интересно?", '<select name="category">' + ["", ...data.categories].map((v) => option(v, v || "Любой отдых", filters.category)).join("") + "</select>")}
 <button class="primary full" type="submit">Показать варианты</button>${errorBlock}</form><div id="shortlist"></div>
 ${data.ai ? `<form id="ask"><h3>Спросить ИИ о маршруте</h3><p>Запрос получит внешний сервис. Не указывайте личные данные.</p><textarea name="query" maxlength="500" minlength="2" required></textarea>${errorBlock}<button type="submit" class="soft">Задать вопрос</button><p id="answer" role="status"></p><button id="fallback-match" type="button" class="soft" hidden>Обычный поиск с этими параметрами</button></form>` : ""}`,
  );
  submit("#match", smarterMatch());
  if (data.ai) bindRouteAssistant();
  if (data.role === "client") window.attachTravelHandoff(dlg);
}
