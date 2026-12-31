"use strict";
// Calendar constraints remain local. Empty searches include departure and party only on opt-in.
const tripPlanner = (() => {
  let prefs = {};
  const days = 86400000;
  const shift = (d, i) =>
    new Date(Date.parse(d) + days * i).toISOString().slice(0, 10);
  const valid = (d) =>
    /^\d{4}-\d\d-\d\d$/.test(d) &&
    Number.isFinite(Date.parse(d)) &&
    shift(d, 0) === d;
  const tokens = (s) => [
    ...new Set(
      (s || "")
        .trim()
        .split(/[\s,;]+/)
        .filter(Boolean),
    ),
  ];
  function parse(raw) {
    const p = {
      ...raw,
      windows: [],
      blocked: tokens(raw.exclude),
      rest: new Set(tokens(raw.daysOff)),
    };
    for (const [a, b] of [
      [p.startA, p.endA],
      [p.startB, p.endB],
    ]) {
      if (!a && !b) continue;
      if (!valid(a) || !valid(b) || b < a)
        throw Error("Проверьте начало и конец отпуска.");
      p.windows.push([a, b]);
    }
    if ([...p.blocked, ...p.rest].some((d) => !valid(d)))
      throw Error("Укажите существующие даты в формате ГГГГ-ММ-ДД.");
    if (
      !!p.eventDate !== !!p.city.trim() ||
      (p.eventDate && !valid(p.eventDate))
    )
      throw Error("Для события нужны город и дата.");
    if (
      p.maxWork !== "" &&
      (!/^\d{1,2}$/.test(p.maxWork) || Number(p.maxWork) > 91)
    )
      throw Error("Укажите от 0 до 91 отгула.");
    if (
      p.children &&
      (!Number.isInteger(+p.children) ||
        +p.children >= filters.people ||
        +p.children < 0)
    )
      throw Error(
        "Укажите детей в общем составе группы с одним взрослым или более.",
      );
    if (p.pet && (!(+p.mass > 0) || !(+p.pets >= 1)))
      throw Error("Укажите вес самого тяжёлого питомца и количество.");
    return p;
  }
  const season = (d) => Math.floor((Number(d.slice(5, 7)) % 12) / 3) + 1;
  function accommodation(t, people, kids) {
    if (!kids) return true;
    const family = t.family || {};
    if (!family.roomMax || family.roomKids == null) return null;
    return people <= family.roomMax && kids <= family.roomKids && people > kids;
  }
  function shortage() {
    const kids = +prefs.children || 0;
    const expected = data.tours.filter(
      (t) => matchesTrip(t) && avail(t, filters.date, true).length,
    );
    return {
      consent: !!prefs.metrics,
      children: kids,
      people: filters.people,
      rooms: !!(
        kids > 0 &&
        kids < filters.people &&
        expected.length &&
        expected.every((t) => accommodation(t, filters.people, kids) === false)
      ),
    };
  }
  function fits(t, d, p = prefs, ignoreRoom = false) {
    if (!p.windows) return true;
    if (
      !ignoreRoom &&
      +p.children &&
      !accommodation(t, filters.people, +p.children)
    )
      return false;
    if (p.pet && !Family.match(t.family, p)) return false;
    const end = shift(d, t.nights);
    if (p.windows.length && !p.windows.some(([a, b]) => d >= a && end <= b))
      return false;
    if (p.season && season(d) !== +p.season) return false;
    if (p.blocked.some((day) => d <= day && day <= end)) return false;
    if (p.eventDate) {
      const i = (Date.parse(p.eventDate) - Date.parse(d)) / days;
      const entry = (t.cityDays ?? data.cityDays?.[t.id])?.[d]?.[i];
      if (
        i < 0 ||
        i > t.nights ||
        !entry ||
        norm(entry.trim()) !== norm(p.city.trim())
      )
        return false;
    }
    if (p.maxWork !== "") {
      let count = 0;
      for (let i = 0; i <= t.nights; i++) {
        const dt = shift(d, i),
          weekday = new Date(dt).getUTCDay();
        if (
          weekday > 0 &&
          weekday < 6 &&
          !p.rest.has(dt) &&
          ++count > +p.maxWork
        )
          return false;
      }
    }
    return true;
  }
  const fieldText = (name, label, type = "date", attrs = "") =>
    field(
      label,
      `<input name="${name}" type="${type}" value="${esc(prefs[name])}" ${attrs}>`,
    );
  function mount() {
    const box = $("#planner");
    box.innerHTML = `<summary>Планировщик отпуска${prefs.windows ? " · фильтр включён" : ""}</summary>
    <p>Все даты включительно. Возвращение рассчитано по числу ночей, без времени дороги. Настройки действуют на этой странице.</p>
    <form id="leave"><div class="mt-window">
    ${fieldText("startA", "Начало отпуска")}${fieldText("endA", "Конец отпуска")}
    ${fieldText("startB", "Или выезд с")}${fieldText("endB", "Возвращение до")}
    ${fieldText("maxWork", "Максимум рабочих дней (пн–пт)", "number", "min=0 max=91")}
    ${field("Сезон выезда", `<select name="season">${["Любой", "Зима", "Весна", "Лето", "Осень"].map((s, i) => option(i || "", s, prefs.season || "")).join("")}</select>`)}
    ${fieldText("daysOff", "Мои выходные через пробел", "text", 'maxlength=1200 placeholder="2027-05-03"')}
    ${fieldText("exclude", "Исключить дни через пробел", "text", 'maxlength=1200 placeholder="2027-05-06"')}
    ${fieldText("eventDate", "Дата события")}${fieldText("city", "Подтверждённый город на эту дату", "text", "maxlength=80")}
    ${fieldText("children", "Детей в группе для одного семейного номера", "number", "min=0 max=11")}
    <label><input type=checkbox name=metrics ${prefs.metrics ? "checked" : ""}> При пустой выдаче передать дату и состав группы без имён в статистику на 90 дней</label>
    ${fieldText("pet", "Вид питомца, как в условиях отеля", "text", "maxlength=48")}
    ${fieldText("pets", "Число питомцев", "number", "min=1 max=1000")}
    ${fieldText("mass", "Вес самого тяжёлого, кг", "number", "min=0.1 max=1000 step=0.1")}
    </div><p class="mt-note">Поиск события учитывает подтверждённый город дня. С детьми в одном номере показываются варианты с проверенными пределами размещения.</p>
    <div role="alert"></div><div class="buttons"><button class="primary">Применить</button><button type="reset" class="text">Очистить календарь</button></div></form>`;
    const form = $("#leave");
    form.onsubmit = (e) => {
      e.preventDefault();
      try {
        prefs = parse(Object.fromEntries(new FormData(form)));
      } catch (err) {
        form.querySelector("[role=alert]").textContent = err.message;
        return;
      }
      box.open = false;
      mount();
      renderResults();
    };
    form.onreset = (e) => {
      e.preventDefault();
      prefs = {};
      mount();
      renderResults();
    };
  }
  function suggest(list) {
    const el = $("#leaveHint");
    el.textContent = "";
    if (!list.length && valid(filters.date)) {
      for (const delta of [-1, 1]) {
        const d = shift(filters.date, delta);
        const count = data.tours.filter(
          (t) => matchesTrip(t) && avail(t, d).length,
        ).length;
        if (!count) continue;
        const b = document.createElement("button");
        b.className = "chip";
        b.textContent = `${dateLabel(d, true)} · вариантов ${count}`;
        b.onclick = () => {
          filters.date = d;
          catalog();
        };
        el.append(b);
      }
    }
  }
  function compare(list) {
    const panel = $("#compareServices");
    const common = (t, fn) => list.every((x) => fn(x.t) === fn(t));
    const services = [
      ...new Set(
        list.flatMap(({ t }) =>
          t.includes
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
        ),
      ),
    ];
    panel.innerHTML = `<summary>Сравнить услуги и остановки</summary>
      <label><input type="checkbox" id="diffOnly"> Скрыть общие условия</label>
      <p>Отметьте обязательные услуги. Отсутствие строки в описании означает, что условие нужно уточнить.</p>
      <div class="mt-window">${services.map((s, i) => `<label><input type="checkbox" value="${i}"> ${esc(s)}</label>`).join("")}</div><div id="serviceRows"></div>`;
    function draw() {
      const required = $$("#compareServices .mt-window input:checked").map(
        (b) => services[+b.value],
      );
      const diff = $("#diffOnly").checked;
      const rows = $$("#dialog .mc-table tr");
      for (let i = 1; i < 5; i++) {
        const hide =
          diff &&
          new Set(rows.slice(1).map((r) => r.cells[i].textContent)).size === 1;
        for (const r of rows) r.cells[i].hidden = hide;
      }
      $("#bf-pin[open] select")?.dispatchEvent(new Event("change"));
      const includes = (t) => t.includes.split("\n").map((s) => s.trim());
      const show = (t, s) =>
        !diff || !common(t, (other) => includes(other).includes(s));
      $("#serviceRows").innerHTML =
        WalkGuide.compare(list, diff) +
        list
          .map(({ t }) => {
            const missing = required.filter((s) => !includes(t).includes(s));
            const stops = (t.points || [])
              .map((pt) => {
                const all = common(
                  t,
                  (other) =>
                    other.points?.some(
                      (p) => p.lat === pt.lat && p.lon === pt.lon,
                    ) === true,
                );
                return diff && all
                  ? ""
                  : esc(pt.label) + (all ? " (общая)" : " (различается)");
              })
              .filter(Boolean);
            const meals = t.family?.mealPlan || "Нет сведений";
            return `<article><h3>${esc(t.title)}</h3>
          ${required.length ? `<p>${missing.length ? "Уточнить · " + esc(missing.join(", ")) : "Все выбранные услуги перечислены"}</p>` : ""}
          <p>${
            esc(
              includes(t)
                .filter((s) => s && show(t, s))
                .join(" · "),
            ) || "—"
          }</p>
          ${
            diff && common(t, (o) => o.family?.mealPlan || "Нет сведений")
              ? ""
              : `<p>Питание · ${esc(meals)}</p>`
          }
          <p>${stops.join(" → ") || (!t.points?.length ? "Остановки не указаны" : "")}</p></article>`;
          })
          .join("");
    }
    panel.onchange = draw;
    draw();
  }
  return {
    fits,
    mount,
    suggest,
    shortage,
    accommodation,
    compare,
    parse,
    reset: () => {
      prefs = {};
    },
    chronological: () => !!prefs.season,
  };
})();
