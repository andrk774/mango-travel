"use strict";
window.renderBriefing = async function (root) {
  const name = (k, v) => `<option value="${esc(k)}">${esc(v)}</option>`,
    input = (k, label, value, type = "text", extra = "") =>
      `<label>${esc(label)}<input name="${k}" type="${type}" value="${esc(value)}" ${type === "number" ? 'min="0"' : 'maxlength="240"'} ${extra}></label>`,
    select = (k, label, value, opts) =>
      `<label>${esc(label)}<select name="${k}">${opts.map((v) => `<option ${v === value ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>`,
    button = (label, attr) =>
      `<button type="button" class="soft" ${attr}>${esc(label)}</button>`,
    card = (label, body) =>
      `<section class="hub-card"><h2>${esc(label)}</h2>${body}</section>`,
    fields = (o, m) =>
      `<div class="bf-grid">${Object.entries(m)
        .map(([k, l]) => {
          const [label, type = "text", extra = ""] = l.split("|");
          return input(k, label, o[k], type, extra);
        })
        .join("")}</div>`,
    collect = (f) =>
      Object.fromEntries(
        [...f.querySelectorAll("[name]")].map((x) => [
          x.name,
          x.type === "checkbox"
            ? x.checked
            : x.type === "number"
              ? x.value === ""
                ? null
                : +x.value
              : ["time", "date", "datetime-local"].includes(x.type)
                ? x.value || null
                : x.value.trim(),
        ]),
      ),
    submit = (title) =>
      `<button class="primary" type="submit">${esc(title)}</button><p role="alert"></p>`,
    id = (r) => r.id + "-" + r.day,
    label = (r) => r.title + " · " + r.day,
    fullLink = (r) =>
      `/tour/${r.id}?start=${r.day}&people=${r.details.people || 1}`,
    chosen = (k, v) => (v ? `<p><strong>${esc(k)}</strong> ${esc(v)}</p>` : ""),
    dateAt = (str, n) =>
      new Date(Date.parse(str) + n * 86400000).toISOString().slice(0, 10),
    age = (d, zone) =>
      new Intl.DateTimeFormat("sv-SE", {
        timeZone: zone,
        dateStyle: "short",
        timeStyle: "short",
        hour12: false,
      }).format(d),
    selected = (x) => (x ? "checked" : ""),
    titles = {
      source: "Источник для публикации|text|required",
      checked: "Дата проверки|date|required",
      zone: "Часовой пояс программы IANA, например Europe/Moscow|text|required",
      depart: "Отправление по этому поясу|time",
      arrival: "Дата прибытия домой|date",
      checkout: "Выселение в последний день|time",
      transfer: "Обратный трансфер",
      exit: "Станция → выход → ориентир → встреча (через >)",
      airport: "Аэропорт и тип пересадки",
      minimum: "Минимум на пересадку, мин|number",
      airportSource: "Источник минимума",
      beach: 'Пляж за день, ч|number|max="24"',
    },
    accommodation = {
      region: "Регион отеля",
      hotel: "Гостиница",
      address: "Адрес",
      lat: "Широта|text",
      lon: "Долгота|text",
      block: "Корпус",
      entry: "До входа, м|number",
      canteen: "До столовой, м|number",
      windows: "Окна и источники шума",
      road: "Окна на дорогу · номера или секции",
      yard: "Окна во двор · номера или секции",
      stage: "Окна к сцене · номера или секции",
    },
    vehicle = {
      vehicle: "Машина",
      width: "Ширина платформы, см|number",
      length: "Длина платформы, см|number",
      anchor: "Стандарт креплений",
    },
    quota = {
      contract: "Номер договора",
      release: "Возврат квоты, UTC|datetime-local",
      rooms: "Свободных номеров на дату проверки|number",
      twin: "Из них с раздельными кроватями|number",
    },
    stop = {
      day: "День|number|required",
      title: "Программа|text|required",
      first: "Первая встреча и время",
      city: "Посещаемый город|text|maxlength=80",
      local: "Местное название",
      phrase: "Как спросить дорогу",
      task: "Задание ребёнку",
      transcript: "Точная расшифровка рассказа",
      lat: "Широта остановки",
      lon: "Долгота остановки",
      back: "Возвращение|time",
      bring: "Что взять",
      parallel: "Параллельная группа",
      reunion: "Общая встреча",
      bus: 'Дорога, ч|number|max="24"',
      visits: 'Экскурсии, ч|number|max="24"',
      free: 'Свободное время, ч|number|max="24"',
      indoors: "Под крышей рядом с остановкой",
      replacement: "Замена подтверждена",
      when: "Новое время|time",
      address: "Новый адрес",
    },
    pic = {
      day: "День|number|required",
      alt: "Что видно, ступени, покрытие и вход|text|required",
      angle: "Ракурс",
      threshold: "Порог, мм|number",
      rails: "Поручни",
      turning: "Диаметр разворота, см|number",
    },
    mobility = {
      width: "Ширина кресла, см|number|required",
      length: "Длина кресла, см|number|required",
      anchor: "Стандарт креплений|text|required",
    },
    seat = {
      infant: "Люльки|number|required",
      child: "Кресла|number|required",
      booster: "Бустеры|number|required",
    };
  let state,
    key = params.get("trip"),
    active;
  function record(type, x = {}) {
    if (type === "venues")
      return `<fieldset class="bf-venues"><legend>Место для прогулки</legend>${select("kind", "Тип", x.kind, ["музей", "парк", "крытый переход", "питьевой фонтанчик", "в помещении", "кафе"])}${fields(x, { day: "День|number|required", name: "Место|text|required", area: "Район|text|required", lat: "Широта|text|required", lon: "Долгота|text|required", work: "Дни работы подряд (12345 = пн–пт)", opens: "Открыто с|time", closes: "До|time", holidays: "Закрыто дополнительно, ГГГГ-ММ-ДД через запятую", source: "Источник расписания|text|required", checked: "Проверено|date|required" })}${button("Убрать", "data-drop")}</fieldset>`;
    return `<fieldset class="bf-${type}"><legend>${type === "days" ? "Остановка" : "Снимок"}</legend>${type === "days" ? fields(x, stop) : select("media", "Разрешённые фото", x.media, state.pictures) + select("kind", "Содержание", x.kind, ["маршрут", "пример номера", "номер", "панорама", "санузел"]) + select("season", "Сезон", x.season, ["другое", "лето", "зима"]) + fields(x, pic)}${button("Убрать", "data-drop")}</fieldset>`;
  }
  function editor(r) {
    const d = r.doc,
      basic = {
        ...d,
        release: d.release
          ? new Date(d.release).toISOString().slice(0, 16)
          : "",
      };
    return card(
      "Подтверждённые сведения",
      `<p>Публикуйте только проверенные сведения. Оставьте неизвестные поля пустыми. Зона отправления должна соответствовать времени программы.</p><form id="bf-editor"><section>${fields(d, titles)}${fields(d, accommodation)}${fields(d, vehicle)}<h3>Только для сотрудников</h3>${fields(basic, quota)}</section>${["days", "pictures", "venues"].map((k) => `<div id="bf-${k}">${(d[k] || []).map((x) => record(k, x)).join("")}</div>` + button(k === "venues" ? "Добавить место" : k === "days" ? "Добавить день" : "Добавить фото", `data-add="${k}" ${k === "pictures" && !state.pictures.length ? "disabled" : ""}`)).join("")}${submit("Сохранить сведения")}</form>`,
    );
  }
  function requests() {
    if (!state.bookings.length) return "";
    return card(
      "Семейные пожелания",
      state.bookings
        .map(
          (b) =>
            `<form data-ride="${esc(b.code)}" data-rev="${b.rev}"><h3>${esc(label(b))} · ${esc(b.code)}</h3>${chosen("Статус", b.state)}${state.staff ? `<p>${b.details.adjacent ? "Соседние номера · " : ""}Люльки ${b.details.infant || 0} · кресла ${b.details.child || 0} · бустеры ${b.details.booster || 0}</p>${b.state === "запрошено" ? select("state", "Решение по запросу", null, ["подтверждено", "отказано"]) + submit("Принять решение") : ""}` : `<label><input type="checkbox" name="adjacent" ${selected(b.details.adjacent)}> Соседние номера</label>${fields({ infant: 0, child: 0, booster: 0, ...b.details }, seat)}<p>Пожелания по одной машине и номерам рассматриваются вместе. Изменение потребует нового подтверждения.</p>${submit("Запросить у менеджера")}`}</form>`,
        )
        .join(""),
    );
  }
  const description = (p) =>
    [
      p.kind,
      p.angle,
      p.alt,
      p.threshold != null ? "порог " + p.threshold + " мм" : "",
      p.rails,
      p.turning != null ? "поворот " + p.turning + " см" : "",
    ]
      .filter(Boolean)
      .join(" · ");
  function image(p, r, save = true) {
    return `<figure data-day="${p.day}" data-season="${p.season}"><button data-zoom="${id(r)}" data-index="${r.doc.pictures.indexOf(p)}" type="button"><img loading="lazy" src="/api/brief-thumb/${p.media}" alt="${esc(description(p))}"></button><figcaption>День ${p.day} · ${esc(description(p))}</figcaption>${save ? `<label><input type="checkbox" data-pick="${p.media}" ${selected(r.details.photos?.includes(p.media))}> Отметить</label>` : `<a href="${fullLink(r)}">${esc(r.title)}</a>`}</figure>`;
  }
  async function viewPhoto(btn) {
    const r = state.results.find((x) => id(x) === btn.dataset.zoom),
      p = r.doc.pictures[+btn.dataset.index],
      dialog = document.createElement("dialog");
    if (
      p.kind === "панорама" &&
      (await WalkGuide.panorama(photo(p.media), p.alt, btn))
    )
      return;
    const group =
      p.angle && p.kind === "номер"
        ? r.doc.pictures.filter((v) => v.angle === p.angle && v.kind === p.kind)
        : [p];
    let i = group.indexOf(p),
      z = p.kind === "панорама" ? 3 : 1;
    const top = scrollY;
    dialog.className = "bf-dialog";
    dialog.innerHTML =
      button("Закрыть", "data-close") +
      button("Увеличить", "data-plus") +
      button("Уменьшить", "data-minus") +
      (group.length > 1 ? button("Другой номер", "data-toggle") : "") +
      '<p aria-live="polite"></p><div tabindex="0" aria-label="Осмотр стрелками"><img></div>';
    document.body.append(dialog);
    const holder = dialog.querySelector("div"),
      img = holder.querySelector("img");
    const show = () => {
      img.src = photo(group[i].media);
      img.alt = description(group[i]);
      img.width = Math.round(holder.clientWidth * z);
      dialog.querySelector("p").textContent =
        img.alt + " · " + Math.round(z * 100) + "%";
    };
    dialog.onclick = (e) => {
      const b = e.target.dataset;
      if ("close" in b) return dialog.close();
      if ("toggle" in b) i = (i + 1) % group.length;
      if ("plus" in b) z = Math.min(8, z + 1);
      if ("minus" in b) z = Math.max(1, z - 1);
      show();
      holder.focus();
    };
    dialog.onclose = () => {
      dialog.remove();
      btn.focus({ preventScroll: true });
      scrollTo(0, top);
    };
    dialog.showModal();
    show();
    holder.focus();
  }
  function advice(r) {
    const d = r.doc,
      p = r.details;
    if (!d.zone) return "";
    const [today, clock] = age(new Date(), d.zone).split(" "),
      n = Math.round((Date.parse(today) - Date.parse(r.day)) / 86400000) + 1,
      current = d.days.find((s) => s.day === n);
    return [
      today === d.arrival ? chosen("Парковка", p.parking) : "",
      p.watch && clock >= "06:00" && current
        ? chosen(
            "Сегодня",
            [current.title, current.first, current.bring]
              .filter(Boolean)
              .join(" · "),
          )
        : "",
      p.watch && n === r.nights && clock >= "18:00" && d.checkout
        ? chosen(
            "Завтра выселение",
            [d.checkout, d.transfer].filter(Boolean).join(" · "),
          )
        : "",
    ].join("");
  }
  function client(r) {
    const d = r.doc,
      p = r.details;
    return card(
      "Моя поездка",
      `<form id="bf-watch"><section><label><input name="watch" type="checkbox" ${selected(p.watch)}> Следить за местами и программой</label>${input("people", "Мест нужно", p.people || 1, "number", 'required max="12"')}${input("note", "Личная пометка, например причина отказа", p.note)}${input("parking", "Сектор стоянки на обратный путь", p.parking)}${input("quiet", "Не показывать уведомления браузера с 21 часа до", p.quiet, "time")}${input("landingZone", "Часовой пояс прилёта IANA для тихих часов", p.landingZone)}${select("browser", "Дополнительно в браузере", p.browser, ["нет", "рейс", "программа", "всё"])}<p>Подробности доступны только в кабинете. Сводка утром и напоминание о выселении вечером поступают в кабинет. Браузер проверяет их в открытом разделе. Тихие часы по поясу прилёта или программы. Включите разрешение отдельно.</p>${button("Разрешить уведомления", "data-permission")}</section>
 <details><summary>Мои записи по дням</summary>${Array.from({ length: r.nights + 1 }, (_, i) => input("day" + (i + 1), "День " + (i + 1), p.journal?.[i + 1])).join("")}</details>
 ${d.pictures?.length ? `<h3>Кадры программы</h3>${select("season", "Сезон", "все", ["все", "зима", "лето", "другое"])}${input("day", "Номер дня", "", "number")}<div class="bf-grid" id="bf-images">${d.pictures.map((pic) => image(pic, r)).join("")}</div><p>Загружаем миниатюры. Для открытия оригинала нажмите на снимок.</p>` : ""}
 ${submit("Сохранить выбор")}${p.people ? button("Стереть записи и подписку", "data-remove") : ""}</form>${button("Сообщить о прибытии", "data-share")}<output aria-live="polite"></output>`,
    );
  }
  function program(r) {
    const d = r.doc;
    if (!d.source)
      return "<p>По этому заезду пока нет дополнительных сведений.</p>";
    return card(
      "Памятка по заезду",
      `${chosen("Проверено", d.checked + " · " + d.source)}${chosen("Местное время", d.zone)}${chosen("Выезд", d.depart)}${chosen("Прибытие домой", d.arrival)}${chosen("Выход к встрече", d.exit)}${d.exit ? button("Скачать путь к встрече", "data-exit") : ""}${chosen("Отель", [d.hotel, d.address, d.block].filter(Boolean).join(" · "))}${chosen("От корпуса", [d.entry != null ? "вход " + d.entry + " м" : "", d.canteen != null ? "столовая " + d.canteen + " м" : ""].filter(Boolean).join(" · "))}${chosen("Окна", d.windows)}${d.days
        .sort((a, b) => a.day - b.day)
        .map(
          (x) =>
            `<article><h3>День ${x.day} · ${esc(x.title)}</h3>${chosen("Встреча", x.first)}${chosen("Взять", x.bring)}${chosen("Параллельно", x.parallel)}${chosen("Затем вместе", x.reunion)}${chosen("Замена", [x.replacement, x.when, x.address].filter(Boolean).join(" · "))}${chosen(
              "Время",
              [
                ["bus", "Дорога"],
                ["visits", "Экскурсии"],
                ["free", "Свободно"],
              ]
                .filter(([k]) => x[k] != null)
                .map(([k, s]) => s + " " + x[k] + " ч")
                .join(" · "),
            )}${x.indoors ? `<details><summary>Если дождь</summary>${esc(x.indoors)}</details>` : ""}</article>`,
        )
        .join(
          "",
        )}${d.days.length ? button("Детский маршрут", "data-kids") : ""}${chosen("Автомобиль", d.vehicle)}${d.vehicle && d.anchor && d.width && d.length ? `<form id="bf-mobility">${fields({}, mobility)}${submit("Сверить с платформой")}<output></output></form>` : ""}`,
    );
  }
  function kids() {
    const dialog = document.createElement("dialog");
    dialog.className = "bf-dialog";
    dialog.innerHTML =
      button("Закрыть", "data-close") +
      active.doc.days
        .map((s) => {
          const p = active.doc.pictures.find(
            (p) => p.kind === "маршрут" && p.day === s.day,
          );
          return (
            `<h2>День ${s.day}</h2><p>${esc(s.title)}</p>` +
            (p
              ? `<img src="/api/brief-thumb/${p.media}" alt="${esc(p.alt)}">`
              : "")
          );
        })
        .join("");
    document.body.append(dialog);
    dialog.querySelector("button").onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
  }
  function quotaBoard(r) {
    let d = r.doc;
    const now = Date.now(),
      list = state.results.filter(
        (v) =>
          v.doc.release &&
          Date.parse(v.doc.release) >= now &&
          Date.parse(v.doc.release) <= now + 86400000 &&
          v.doc.rooms > 0,
      );
    const similar = d.hotel
      ? state.results.filter(
          (v) =>
            v.id !== r.id &&
            v.doc.hotel?.toLowerCase() === d.hotel.toLowerCase(),
        )
      : [];
    const address = (d) =>
      [d.address, d.lat, d.lon]
        .filter((x) => x != null && x !== "")
        .join(" · ") || "нет данных";
    return card(
      "Контроль договоров",
      `<h3>Возврат квоты в ближайшие сутки</h3>${list.map((v) => chosen(label(v), v.doc.contract + " · " + v.doc.rooms + " номеров по сведениям от " + v.doc.checked + " · " + v.doc.release)).join("") || "Нет отмеченных договоров"}${d.twin != null ? `<form id="bf-beds"><p>Свободно ${d.rooms} номеров, из них ${d.twin} с раздельными кроватями.</p>${input("need", "Требуется номеров с раздельными кроватями", 1, "number", "required")}${submit("Проверить квоту")}<output></output></form>` : ""}${
        similar.length
          ? `<h3>Сверьте одноимённые отели</h3>${[r, ...similar].map((v) => chosen(label(v), address(v.doc))).join("")}
        <p>Сначала проверьте адрес, координаты и источник. Можно объединить сведения о местоположении в текущей карточке. Заезды и брони останутся отдельными.</p>
        ${similar
          .filter((v) => v.doc.lat != null && v.doc.address)
          .map((v) =>
            button(
              "Взять адрес и координаты · " + label(v),
              "data-address=" + id(v),
            ),
          )
          .join("")}`
          : ""
      }`,
    );
  }
  function alerts() {
    return state.results
      .filter((r) => r.alerts.length || advice(r))
      .map((r) =>
        card(
          label(r),
          `<a href="${fullLink(r)}">К заезду</a>${r.alerts.map((a) => chosen(a.kind, a.text)).join("")}${advice(r)}${r.alerts.length ? button("Прочитано", `data-ack="${id(r)}"`) : ""}`,
        ),
      )
      .join("");
  }
  function notify() {
    if (!("Notification" in window) || Notification.permission !== "granted")
      return;
    for (const r of state.results) {
      const p = r.details;
      if (
        !p.watch ||
        p.browser === "нет" ||
        !r.alerts.some(
          (a) =>
            a.kind !== "рейс" && (p.browser === "всё" || p.browser === a.kind),
        )
      )
        continue;
      if (p.quiet) {
        if (!r.doc.zone) continue;
        const time = age(new Date(), p.landingZone || r.doc.zone).split(" ")[1];
        if (time >= "21:00" || time < p.quiet) continue;
      }
      try {
        new Notification("Обновление в Mango Travel", {
          body: "Подробности в личном кабинете",
          tag: "mango-travel",
        });
      } catch {}
      break;
    }
  }
  function ordered(items) {
    const school = root.querySelector("#bf-school"),
      filters = school ? collect(school) : {};
    return items
      .filter(
        (r) =>
          (!filters.time || r.doc.depart >= filters.time) &&
          (!filters.date || r.day === filters.date) &&
          (!filters.watching || r.details.watch),
      )
      .map((r) => {
        const days = r.doc.days || [],
          complete = days.length === r.nights + 1,
          full =
            complete && days.every((d) => d.bus != null)
              ? days.filter((d) => !d.bus && d.day > 1 && d.day <= r.nights)
                  .length
              : null;
        const points = [
          ["beach", "пляж", r.doc.beach],
          [
            "bus",
            "дорога",
            complete && days.every((d) => d.bus != null)
              ? 24 - days.reduce((a, d) => a + d.bus, 0) / days.length
              : null,
          ],
          [
            "visits",
            "экскурсии",
            complete && days.every((d) => d.visits != null)
              ? days.reduce((a, d) => a + d.visits, 0) / days.length
              : null,
          ],
        ].filter(([k]) => filters[k] > 0);
        const scores = points.every(([, l, x]) => x != null)
          ? points.map(([k, l, x]) => [l, Math.round(filters[k] * x)])
          : [];
        return {
          r,
          full,
          score: scores.length ? scores.reduce((s, [l, n]) => s + n, 0) : -1,
          text: scores.length
            ? scores.map(([l, n]) => l + " +" + n).join(" · ")
            : "",
        };
      })
      .sort(
        (a, b) =>
          b.score - a.score ||
          (filters.full ? (b.full ?? -1) - (a.full ?? -1) : 0),
      );
  }
  function choose() {
    const options = ordered(state.results),
      sel = root.querySelector("#bf-trip");
    sel.innerHTML = options
      .map(({ r, full, text, score }) =>
        name(
          id(r),
          [
            label(r),
            r.doc.depart,
            r.reason,
            full != null ? "полных дней " + full : "",
            score >= 0 ? score + " (" + text + ")" : "",
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      )
      .join("");
    if (options.some((o) => id(o.r) === key)) sel.value = key;
    active = options.find((o) => id(o.r) === sel.value)?.r;
    key = sel.value;
    body();
  }
  function body() {
    const r = active;
    root.querySelector("#bf-body").innerHTML = r
      ? card(
          label(r),
          `<p>Мест в каталоге — ${r.available}</p><a href="${fullLink(r)}">Открыть тур</a>`,
        ) +
        shortlist.nearby(r, state.results) +
        program(r) +
        (state.staff ? quotaBoard(r) + editor(r) : client(r))
      : "Заездов с такими условиями нет.";
    if (r?.doc?.zone) WalkGuide.attach(root.querySelector("#bf-body"), r);
  }
  async function refresh(msg = "", announce = false) {
    state = await api("brief");
    const shots = state.results.flatMap((r) =>
      (r.doc.pictures || [])
        .filter((p) => r.details.photos?.includes(p.media))
        .map((p) => image(p, r, false)),
    );
    root.innerHTML = `<div class="bf jd"><output role="status">${esc(msg)}</output><section id="bf-inbox"></section>${alerts()}${requests()}
 ${card(
   "Подбор заезда",
   `<details><summary>Отправление и приоритеты</summary><div id="bf-school">
 ${input("date", "Дата отправления", "", "date")}${input("time", "После уроков, не раньше", "", "time")}
 <label><input type="checkbox" name="full"> Сначала больше полных дней без дороги</label>
 <label><input type="checkbox" name="watching"> Только подписки</label>
 <p>Вес от 0 до 5 умножаем на средние часы в день. Для дороги считаем часы вне транспорта. При пропусках баллы не начисляем.</p>
 ${["beach", "bus", "visits"].map((k, i) => input(k, ["Пляж", "Короткая дорога", "Экскурсии"][i], 0, "number", 'max="5"')).join("")}
 </div></details><label>Заезд<select id="bf-trip"></select></label>`,
 )}
 ${shots.length ? card("Отмеченные снимки", '<div class="bf-grid">' + shots.join("") + "</div>") : ""}
 <div class="jd" id="bf-body"></div></div>`;
    choose();
    if (announce) notify();
  }
  root.onchange = (e) => {
    const x = e.target;
    if (x.closest("#bf-school")) choose();
    if (x.id === "bf-trip") {
      key = x.value;
      active = state.results.find((r) => id(r) === key);
      body();
    }
    if (x.closest("#bf-watch") && ["day", "season"].includes(x.name)) {
      const f = x.form;
      f.querySelectorAll("figure").forEach(
        (pic) =>
          (pic.hidden = !!(
            (f.day.value && pic.dataset.day !== f.day.value) ||
            (f.season.value !== "все" && pic.dataset.season !== f.season.value)
          )),
      );
    }
  };
  root.onclick = async (e) => {
    const b = e.target.closest("button[type=button]");
    if (!b) return;
    const a = b.dataset;
    try {
      if (a.address) {
        const src = state.results.find((v) => id(v) === a.address),
          f = root.querySelector("#bf-editor");
        if (
          !src ||
          !f ||
          !confirm(
            "Заменить местоположение в черновике на " +
              src.doc.address +
              " · " +
              src.doc.lat +
              ", " +
              src.doc.lon +
              "? Источник · " +
              src.doc.source,
          )
        )
          return;
        for (const k of ["lat", "lon", "address"])
          f.querySelector("section [name=" + k + "]").value = src.doc[k];
        f.querySelector("[role=alert]").textContent =
          "Сверьте данные и источник, затем сохраните карточку.";
        f.querySelector("section [name=address]").focus();
      }
      if (a.drop !== undefined) b.closest("fieldset").remove();
      if (a.add)
        root
          .querySelector("#bf-" + a.add)
          .insertAdjacentHTML("beforeend", record(a.add));
      if (a.zoom) await viewPhoto(b);
      if ("kids" in a) kids();
      if ("exit" in a) {
        const l = document.createElement("a");
        l.download = "exit.txt";
        l.href = URL.createObjectURL(
          new Blob([active.doc.exit], { type: "text/plain" }),
        );
        l.click();
        setTimeout(() => URL.revokeObjectURL(l.href), 5000);
      }
      if ("permission" in a)
        b.textContent =
          "Notification" in window &&
          (await Notification.requestPermission()) === "granted"
            ? "Разрешение получено"
            : "Оповещения браузера недоступны";
      if ("share" in a) {
        const text = "Я на месте. Со мной всё хорошо.";
        if (navigator.share) await navigator.share({ text });
        else {
          await navigator.clipboard.writeText(text);
          b.nextElementSibling.textContent =
            "Текст скопирован. Выберите получателя в мессенджере.";
        }
      }
      if (a.ack || "remove" in a) {
        const r = a.ack ? state.results.find((x) => id(x) === a.ack) : active;
        if (!a.ack && !confirm("Удалить записи и подписку на заезд?")) return;
        await api("brief/" + r.id + "/" + r.day, {
          ...r.details,
          acknowledge: !!a.ack,
          remove: !a.ack,
        });
        await refresh("Готово");
      }
    } catch (error) {
      if (error.name !== "AbortError")
        root.querySelector("[role=status]").textContent = error.message;
    }
  };
  root.onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target,
      r = active,
      k = f.id,
      d = r?.doc;
    try {
      if (k === "bf-editor") {
        const v = collect(f.querySelector("section"));
        if (v.release) v.release += "Z";
        for (const q of ["lat", "lon"]) if (!v[q]) v[q] = null;
        await api("admin/brief/" + r.id + "/" + r.day, {
          ...v,
          rev: d.rev || 0,
          days: Array.from(f.querySelectorAll(".bf-days"), (x) => {
            const d = collect(x);
            return { ...d, lat: d.lat || null, lon: d.lon || null };
          }),
          venues: Array.from(f.querySelectorAll(".bf-venues"), collect),
          pictures: Array.from(f.querySelectorAll(".bf-pictures"), collect),
        });
      } else if (k === "bf-watch") {
        let journal = {};
        f.querySelectorAll("[name^=day]").forEach((x) => {
          if (x.value.trim() && x.name !== "day")
            journal[x.name.slice(3)] = x.value.trim();
        });
        const photos = Array.from(
          f.querySelectorAll("[data-pick]:checked"),
          (x) => x.dataset.pick,
        );
        await api("brief/" + r.id + "/" + r.day, {
          ...collect(f.querySelector("section")),
          photos,
          journal,
        });
      } else if (k === "bf-beds") {
        const n = collect(f).need;
        f.querySelector("output").textContent =
          "Не подходят по кроватям — " +
          Math.max(0, Math.min(n, d.rooms) - d.twin) +
          ". Сверх общего остатка — " +
          Math.max(0, n - d.rooms);
        return;
      } else if (k === "bf-mobility") {
        const q = collect(f);
        f.querySelector("output").textContent =
          (q.width > 0 &&
          q.length > 0 &&
          q.width <= d.width &&
          q.length <= d.length &&
          q.anchor.toLowerCase() === d.anchor.toLowerCase()
            ? "Совпадает по двум размерам и креплениям."
            : "Нет совпадения.") +
          " Уточните грузоподъёмность и возможность посадки у перевозчика.";
        return;
      } else if (f.dataset.ride)
        await api(
          (state.staff ? "admin/" : "") +
            "ride/" +
            encodeURIComponent(f.dataset.ride),
          { ...collect(f), rev: +f.dataset.rev },
        );
      else return;
      await refresh("Сохранено");
    } catch (error) {
      f.querySelector("[role=alert]").textContent = error.message;
    }
  };
  const seen = new Set();
  async function inbox() {
    if (!root.isConnected || !root.querySelector("#bf-inbox")) return;
    try {
      const panel = root.querySelector("#bf-inbox"),
        events = await api("brief/inbox");
      if (!panel.isConnected) return;
      panel.innerHTML = events.length
        ? card(
            "Напоминания",
            events
              .map((e) => chosen(e.title + " · " + e.departure, e.body))
              .join(""),
          )
        : "";
      const current = new Set();
      for (const e of events) {
        const key = JSON.stringify([e.tour_id, e.departure, e.kind, e.body]);
        if (
          !e.browser ||
          !("Notification" in window) ||
          Notification.permission !== "granted"
        )
          continue;
        current.add(key);
        if (!seen.has(key))
          try {
            new Notification("Mango Travel · " + e.kind, {
              body: "Подробности в кабинете",
              tag: "mango-" + e.tour_id + "-" + e.departure + "-" + e.kind,
            });
          } catch {}
      }
      seen.clear();
      current.forEach((k) => seen.add(k));
    } catch {}
    setTimeout(inbox, 60000);
  }
  await refresh("", true);
  if (!state.staff) inbox();
};
