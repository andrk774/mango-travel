const fare = (t, d) => t.rates?.[d]?.price ?? t.price;
const lowFare = (t) => {
  const ds = avail(t);
  return ds.length ? Math.min(...ds.map((d) => fare(t, d))) : t.price;
};
const tsNow = () => Math.floor(Date.now() / 1000);
function holdText(o) {
  if (!["new", "contact"].includes(o.state)) return "";
  if (o.supplier)
    return (
      '<p class="mt-note">Наличие проверяет ' +
      esc(o.supplier) +
      ". Подтверждение появится после ответа оператора.</p>"
    );
  if (!o.hold_until) return "";
  return `<p class="mt-note" data-expiry="${o.hold_until}">${o.hold_until > tsNow() ? "Места в резерве до " + stamp(o.hold_until) : "Срок резерва истёк. Менеджер повторно проверит места."}</p>`;
}
setInterval(
  () =>
    $$("[data-expiry]").forEach((p) => {
      if (+p.dataset.expiry <= tsNow()) {
        p.textContent = "Срок резерва истёк. Менеджер повторно проверит места.";
        p.removeAttribute("data-expiry");
      }
    }),
  5000,
);
function filesFor(o, staff = false) {
  const ok = ["completed", "confirmed"].includes(o.state);
  const file = (kind, label) =>
    `<a class="text" download href="/api/orders/${o.code}/file/${kind}">${ic("Download", 16)} ${label}</a>`;
  if (!ok && (!staff || o.state === "cancelled")) return "";
  return `<div class="mt-files">${file("contract", "Проект договора · PDF")}${ok ? file("voucher", "Путёвка · PDF") + file("calendar", "В календарь") : ""}</div>`;
}
function landmarks(t) {
  if (!t.points?.length) return "";
  return `<section class="mt-route"><h2>Маршрут на карте</h2>
 <div id="route-map" aria-label="Схема маршрута"></div>
 <small>Линии показывают порядок остановок. Координаты ориентировочные. ${data.tiles ? "Карта загружается с OpenStreetMap по вашему запросу." : ""}</small>
 <div class="mt-stops">${t.points.map((pt, i) => `<button data-a="pin" data-id="${i}" aria-pressed="false"><b>${i + 1}</b> ${esc(pt.label)}</button>`).join("")}</div>
 <div class="buttons"><button class="soft" data-a="allPins">Весь маршрут</button>
 ${data.tiles ? '<button class="soft" data-a="layers">Показать улицы</button>' : ""}
 <a class="text" target="_blank" rel="noreferrer" id="mt-coords">Открыть точку в OpenStreetMap</a>
 <a class="text" id="mt-geo">В приложении карт</a></div>
 <p id="mt-location" role="status"></p>
 <details class="mt-planner"><summary>Сверить координаты с маршрутом</summary>
 <form id="check-coords"><div class="mt-window">
 <label>Широта<input type="number" required name="lat" min="-90" max="90" step="any"></label>
 <label>Долгота<input type="number" required name="lon" min="-180" max="180" step="any"></label></div>
 <button class="soft">Проверить</button><output role="status"></output></form></details></section>`;
}
let routeMap, markers, pointsBounds;
function initRoute(t) {
  if (!$("#route-map")) return;
  const coords = RouteChecks.unroll(t.points);
  const map = (routeMap = L.map("route-map", {
    scrollWheelZoom: false,
    attributionControl: false,
    maxZoom: 18,
    minZoom: 1,
  }));
  L.control.attribution({ prefix: false }).addTo(map);
  L.polyline(coords, { weight: 6, color: "#fff" }).addTo(map);
  L.polyline(coords, { weight: 3, color: "#00796f", dashArray: "6 6" }).addTo(
    map,
  );
  markers = coords.map((latlng, i) => {
    const label = document.createElement("strong");
    label.textContent = t.points[i].label;
    const mark = L.marker(latlng, {
      icon: L.divIcon({
        className: "mt-pin",
        html: String(i + 1),
        iconSize: [29, 29],
      }),
      title: t.points[i].label,
    })
      .addTo(map)
      .bindPopup(label);
    if (coords.length <= 6) {
      const tt = document.createElement("span");
      tt.textContent = t.points[i].label;
      mark.bindTooltip(tt, {
        permanent: true,
        direction: "auto",
        offset: [13, 0],
        className: "mt-tip",
      });
    }
    mark.on("click", () => selectPoint(i));
    return mark;
  });
  pointsBounds = L.latLngBounds(coords);
  actions.allPins();
  selectPoint(0, false);
}
function selectPoint(i, focus = true) {
  const pt = cardTour.points[i];
  $$(".mt-stops button").forEach((b, n) =>
    b.setAttribute("aria-pressed", String(i === n)),
  );
  $("#mt-coords").href =
    `https://www.openstreetmap.org/?mlat=${pt.lat}&mlon=${pt.lon}#map=13/${pt.lat}/${pt.lon}`;
  $("#mt-geo").href = "geo:"+pt.lat+","+pt.lon;
  const previous=cardTour.points[i-1];
  $("#mt-location").textContent="№ "+(i+1)+" · "+pt.label+" · "+pt.lat+", "+pt.lon+
    (previous?" · от предыдущей по прямой "+RouteChecks.distance(previous,pt).toFixed(2)+" км":"");
  if (focus) {
    routeMap.setView(markers[i].getLatLng(), Math.max(routeMap.getZoom(), 10), {
      animate: false,
    });
    markers[i].openPopup();
  }
}
Object.assign(actions, {
  pin: (b) => selectPoint(+b.dataset.id),
  allPins: () => {
    routeMap.closePopup();
    routeMap.fitBounds(pointsBounds, {
      padding: [47, 48],
      maxZoom: 13,
      animate: false,
    });
  },
  layers: (b) => {
    if (!data.tiles) return;
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution:
        '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 18,
    }).addTo(routeMap);
    b.remove();
  },
});
async function initMini() {
  const app = window.Telegram?.WebApp;
  if (!app?.initData)
    return toast("Откройте Mini App из личного чата с ботом.");
  app.ready();
  app.expand();
  await api("mini", { raw: app.initData });
  location.replace(params.get("section") === "service" ? "/account?section=service" : "/catalog");
}
function smarterMatch() {
  const form = $("#match"), output = $("#shortlist");
  const excluded = new Set();
  try {
    const raw = JSON.parse(localStorage.mtIgnoredPlaces || "[]");
    for (const pair of raw.slice(0,30))
      if (Array.isArray(pair) && pair.length === 2 && pair.every(v => typeof v === "string" && v.length <= 80))
        excluded.add(JSON.stringify(pair));
  } catch { /* Session only in private mode. */ }
  const panel = document.createElement("div");
  form.before(panel);
  function render() {
    panel.replaceChildren();
    for (const key of excluded) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "soft";
      b.textContent = "Вернуть · " + JSON.parse(key).join(" / ");
      b.onclick = () => {excluded.delete(key); update()};
      panel.append(b);
    }
  }
  function update() {
    try {localStorage.mtIgnoredPlaces = JSON.stringify(Array.from(excluded, JSON.parse))}
    catch {toast("Изменение действует до закрытия подбора.")}
    render();
    output.replaceChildren();
    form.requestSubmit();
  }
  render();
  return async (v) => {
    const selected = JSON.stringify([...excluded]);
    const {items, correction} = await api("recommend/detail", {
      ...v, excluded: Array.from(excluded, JSON.parse),
      budget: +v.budget || 0, min_nights: +v.min_nights || 1,
    });
    if (selected !== JSON.stringify([...excluded])) {
      setTimeout(() => { if(form.isConnected) form.requestSubmit() },0);
      return;
    }
    output.innerHTML = items.map((t, i) => {
      const target = "/tour/" + t.id + "?people=" + Number(v.people) + "&start=" + t.best_date;
      const info = [t.place, t.district, t.region, t.country, dateLabel(t.best_date), nights(t.nights)].filter(Boolean).join(" · ");
      const title = '<span>' + esc(t.title) + '<small>' + esc(info) + '</small></span><b>' + money(t.price) + '</b>';
      const offer = link(target, title, "suggestion mt-match");
      return '<div>' + t.hints.map(h => '<small>' + esc(h) + '</small>').join(" ") +
        (t.confirm_country ? '<details><summary>Показать другую страну · ' + esc(t.country) + '</summary>' + offer + '</details>' : offer) +
        '<button class="soft" data-exclude="' + i + '">Исключить · ' + esc(t.place) + '</button></div>';
    }).join("") || "<p>По этим условиям туров нет. Попробуйте другие даты или пожелания.</p>";
    if (correction) {
      const b = document.createElement("button");
      b.className = "soft";
      b.textContent = "Искать «" + correction + "» вместо «" + v.query + "»";
      b.onclick = () => {form.elements.query.value = correction; form.requestSubmit()};
      output.prepend(b);
    }
    for (const b of output.querySelectorAll("[data-exclude]")) b.onclick = () => {
      if (excluded.size >= 30) return toast("Верните одно из 30 исключённых мест.");
      const t = items[Number(b.dataset.exclude)];
      excluded.add(JSON.stringify([t.country, t.place]));
      update();
    };
  };
}
const numOrNull = (v) => (v === "" ? null : +v);
function dateTimeInput(ts) {
  if (!ts) return "";
  const local = new Date(ts * 1000);
  return new Date(local.getTime() - local.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
function dueLabel(o) {
  return o.follow_up && ["new", "contact", "confirmed"].includes(o.state)
    ? `<small class="${o.follow_up < tsNow() ? "mt-late" : ""}">Связаться · ${stamp(o.follow_up)}</small>`
    : "";
}
function extraCRM(o) {
  const ages = JSON.parse(o.ages);
  return `${ages.length ? "<p>Дети · возраст на дату тура — " + ages.join(", ") + "</p>" : ""}
  ${holdText(o)}
  ${o.supplier ? "<p>Поставщик · " + esc(o.supplier) + "</p>" : ""}
  <div class="two">${field("Ответственный", '<select name="manager">' + ["", ...desk.contacts].map((s) => option(s, s || "Не назначен", o.manager)).join("") + "</select>")}
  ${input("Следующий контакт", "follow_up", dateTimeInput(o.follow_up), 'type="datetime-local"')}</div>
  ${o.supplier ? input("Номер брони у поставщика", "reference", o.reference, "maxlength=100 " + (o.reference && ["confirmed", "completed"].includes(o.state) ? "readonly" : "")) : ["new", "contact"].includes(o.state) ? `<label class="check"><input type="checkbox" name="reserve"> Держать места ${data.hold_minutes} мин. с момента сохранения</label>` : ""}
  <div class="two">${input("Себестоимость группы, ₽", "cost", o.cost, 'type=number min=0 max=500000000 placeholder="Не указана"')}
  ${input("Прочие расходы, ₽", "expense", o.expense, "type=number min=0 max=500000000")}</div>`;
}
const fiscalText = (v) =>
  ({
    pending: "чек в обработке",
    succeeded: "чек зарегистрирован",
    canceled: "чек отклонён",
  })[v] || "";
function balance(o) {
  const refunds = desk.refunds.filter((r) => r.code === o.code);
  const waiting = refunds.some((r) =>
    ["pending", "unknown"].includes(r.status),
  );
  return `${filesFor(o, true)}
 <h3>Расчёты</h3>
 <p>${o.paid ? "Оплачено " + money(o.total) : o.paying ? "Требуется сверка платежа" : "Оплата не получена"} ${fiscalText(o.fiscal)}</p>
 ${refunds.map((r) => `<p>${stamp(r.created)} · ${money(r.amount)} · ${esc(r.note)} · ${{ unknown: "требует сверки", pending: "возврат в работе", succeeded: "возвращено", canceled: "отменено" }[r.status]} ${fiscalText(r.fiscal)}</p>`).join("")}
 ${
   waiting
     ? `<button class="soft" data-a="refundCheck" data-id="${o.code}">Сверить возврат</button>`
     : data.payment && o.paid && o.total > o.refunded
       ? `<details><summary>Оформить возврат</summary>
 <form id="refund">${input("Сумма возврата, ₽", "amount", o.total - o.refunded, "required type=number min=1 max=" + (o.total - o.refunded))}${input("Причина", "note", "", "required minlength=3 maxlength=150")}
 <p>Возврат не отменяет бронь у поставщика.</p>${errorBlock}<button type="submit" class="primary">Вернуть средства</button></form></details>`
       : ""
 }
 <p><small>Согласие на обработку данных · версия ${esc(o.consent_version)}</small></p>
 ${desk.activity
   .filter((a) => a.code === o.code)
   .map((a) => `<small>${stamp(a.stamp)} · ${esc(a.detail)}</small><br>`)
   .join("")}`;
}
function refundForm(o) {
  if ($("#refund"))
    submit("#refund", async (v) => {
      if (!confirm("Вернуть " + money(v.amount) + " по заявке " + o.code + "?"))
        return;
      try {
        await api("admin/refund/" + o.code, { ...v, version: o.version });
        await refreshOrder(o.code);
      } catch (err) {
        await refreshOrder(o.code);
        alert(err.message);
      }
    });
}
async function refreshOrder(code) {
  dlg.close();
  await office();
  await openOrder(orders.find((o) => o.code === code));
}
function costs() {
  const settled = orders.filter((o) =>
    ["confirmed", "completed"].includes(o.state),
  );
  const known = settled.filter((o) => o.cost != null);
  const delta = known.reduce(
    (v, o) => v + o.total - o.refunded - o.cost - o.expense,
    0,
  );
  const cash = orders.reduce(
    (v, o) => v + (o.paid ? o.total : 0) - o.refunded,
    0,
  );
  const returns = orders.reduce((v, o) => v + o.refunded, 0);
  return `<section class="mt-money"><div><span>Расчётная маржа по броням</span><h2>${known.length ? money(delta) : "Нет расчёта"}</h2>
  <p>Учтено ${known.length} из ${settled.length} броней с известной себестоимостью. Из суммы вычтены возвраты, себестоимость и расходы. Налоги и затраты по отменённым заказам отдельно.</p></div>
  <div><small>Платежи за вычетом возвратов</small><h3>${money(cash)}</h3><small>Возвращено</small><h3>${money(returns)}</h3></div></section>`;
}
function itineraryFields(t) {
  const points = (t.points || [])
    .map((p) => [p.label, p.lat, p.lon].join(" | "))
    .join("\n");
  const rates = Object.entries(t.rates || {})
    .map(([d, r]) => [d, r.price, r.capacity].join(" | "))
    .join("\n");
  return `<details class="mt-fields" ${t.supplier ? "open" : ""}><summary>Тарифы, поставщик и карта</summary>
 <div class="two">${input("Поставщик", "supplier", t.supplier, 'maxlength=120 placeholder="Собственные места"')}${input("Код тура в прайсе", "feed_key", t.feed_key, 'maxlength=96 placeholder="Например, altai-01"')}</div>
 ${input("Код общей квоты на дату", "quota_pool", t.quota_pool || "", 'maxlength=48 placeholder="hotel-1-room-2"')}
 <small>Для своих туров укажите одинаковый код и число мест. Остаток на дату общий для всех туров с этим кодом. Оставьте пустым для отдельного учёта.</small>
 <small>Для тура с кодом прайса продажи начнутся после импорта. При подтверждении партнёрского тура потребуется номер брони.</small>
 ${field("Даты с особой ценой и квотой", `<textarea name="rates" rows="3" placeholder="2027-07-10 | 82000 | 8" ${t.feed_key ? "readonly" : ""}>${esc(rates)}</textarea>`)}
 <small>Дата | ₽ за человека | мест. Одна дата из списка заездов на строку. Ноль закрывает продажи.</small>
 ${field("Остановки на карте", `<textarea name="points" rows="4" placeholder="Кремль | 55.798 | 49.106">${esc(points)}</textarea>`)}
 <small>Название | широта | долгота. Каждая точка с новой строки в порядке посещения.</small></details>${editAccess(t)}${Family.editor(t)}`;
}
function parseTrip(v) {
  function lines(s) {
    return s
      .split("\n")
      .filter((x) => x.trim())
      .map((l) => {
        const c = l.split("|").map((x) => x.trim());
        if (
          c.length !== 3 ||
          c.some((x) => !x) ||
          !Number.isFinite(+c[1]) ||
          !Number.isFinite(+c[2])
        )
          throw Error(
            "Укажите три значения через | в каждой строке тарифа и карты.",
          );
        return c;
      });
  }
  const dates = lines(v.rates);
  const rates = Object.fromEntries(
    dates.map(([d, p, n]) => [d, { price: +p, capacity: +n }]),
  );
  if (Object.keys(rates).length !== dates.length)
    throw Error("Проверьте повторяющиеся даты тарифов.");
  return {
    rates,
    points: lines(v.points).map(([label, lat, lon]) => ({
      label,
      lat: +lat,
      lon: +lon,
    })),
  };
}
function controlRoom() {
  const jobs = desk.workers;
  const name = {
    finance: "Сверка с ЮKassa",
    backup: "Резервная копия",
    feed: "Обновление прайса",
    brief: "Напоминания по поездкам",
    purge: "Удаление вложений по сроку",
  };
  const tasks = jobs.configured
    .map((n) => {
      const item = jobs.tasks.find((x) => x.name === n);
      return `<div class="mt-job"><div><b>${name[n]}</b><small>${item?.running ? "Выполняется" : item?.error ? esc(item.error) : item?.last_ok ? "Успешно · " + stamp(item.last_ok) : "Первый запуск ожидается"}</small></div><button class="soft" data-a="runJob" data-id="${n}" ${item?.running ? "disabled" : ""}>Запустить</button></div>`;
    })
    .join("");
  $("#desk").innerHTML = `${TripDesk.panel(true)}<div class="mt-ops">
 <section class="box"><h2>Прайс поставщика</h2>
 <p>Свяжите тур с кодом в редакторе. Загружайте полный список дат для каждого указанного кода. Пропущенные даты закроются для новых заявок.</p>
 <form id="feed-import"><label>Прайс JSON · до 4 МБ<input type="file" required accept="application/json,.json" id="feed-file"></label>
 ${errorBlock}<button class="primary" type="submit">Предпросмотр прайса</button>
 <button type="button" class="text" data-a="sample">Скачать пример</button></form>
 <p>${desk.feed ? "Автозагрузка включена" : "Для автозагрузки укажите TRAVEL_FEED_URL на сервере."}</p></section>
 <section class="box"><h2>Обслуживание</h2>${tasks || "Нет включённых задач"}
 <h3>Уведомления</h3><p>В очереди · ${jobs.pending} &nbsp; Требуют внимания · ${jobs.failed.length}</p>
 ${jobs.failed.map((r) => `<div class="mt-job">${r.code} · ${r.channel} <button class="soft" data-a="retry" data-id="${r.id}">Повторить</button></div>`).join("")}</section>
 <section class="box"><h2>Поиск САМО-тур</h2>${desk.samo ? samoSearch() : "<p>Доступно по договору с оператором. Для поиска настройте SAMO_API_URL и SAMO_TOKEN в рабочем режиме.</p>"}</section>
 </div>`;
  TripDesk.bind(true);
  submit("#feed-import", async () => {
    const f = $("#feed-file").files[0];
    if (f.size > 4000000) throw Error("Файл больше 4 МБ.");
    let value;
    try {
      value = JSON.parse(await f.text());
    } catch {
      throw Error("Проверьте формат JSON.");
    }
    await inspectFeed(value);
  });
  let queryRevision=0;
  if (desk.samo)
    submit("#samo", async (v) => {
      const serial=++queryRevision;
      $("#samo-results").textContent = "";
      if (v.ages && !/^\s*\d{1,2}(\s*,\s*\d{1,2})*\s*$/.test(v.ages))
        throw Error("Проверьте возраст детей.");
      const original = {
        ...v,
        ages: v.ages ? v.ages.split(",").map((s) => +s) : [],
      };
      const box = $("#samo-results");
      const show = async (page, previous) => {
        const results = await api("admin/samo", { ...original, page });
        if (!box.isConnected || serial !== queryRevision) return;
        if (page > 1 && (!results.length || JSON.stringify(results) === previous))
          throw Error("Дополнительных предложений поставщик не вернул.");
        box.innerHTML = results.map((t) =>
          `<div class="summary"><b>${esc(t.tour)} · ${esc(t.hotel)}</b><p>${esc([t.checkIn, t.town, t.meal, t.room, t.price, t.currency, t.convertedPrice].join(" "))}</p><small>${esc(t.id)}</small></div>`
        ).join("") || "<p>Предложений нет.</p>";
        const info = document.createElement("p");
        info.textContent = "Страница " + page + " · взрослых " + original.adults +
          " · детей " + original.ages.length +
          (original.ages.length ? " · возраст " + original.ages.join(", ") : "");
        box.prepend(info);
        const controls = document.createElement("div");
        const navigate = (target, label) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "soft";
          btn.textContent = label;
          btn.onclick = async () => {
            const buttons = controls.querySelectorAll("button");
            buttons.forEach(b => b.disabled = true);
            try {
              await show(target, JSON.stringify(results));
            } catch (e) {
              if (controls.isConnected && serial === queryRevision) toast(e.message);
            } finally {
              buttons.forEach(b => b.disabled = false);
            }
          };
          controls.append(btn);
        };
        if (page > 1) navigate(page - 1, "Предыдущая страница");
        if (results.length && page < 100) navigate(page + 1, "Следующая страница");
        box.append(controls);
      };
      await show(1);
    });
}
function samoSearch() {
  return `<form id="samo"><div class="two">${input("Код страны", "country", "", "required type=number min=1")}${input("Код города вылета", "origin", "", "required type=number min=1")}${input("Вылет", "start", "", "required type=date min=" + data.today)}${input("Ночи", "nights", 7, "required type=number min=1 max=90")}${input("Взрослые", "adults", 2, "required type=number min=1 max=10")}${input("Возраст детей через запятую", "ages", "", 'placeholder="4, 7"')}</div>
 ${errorBlock}<button type="submit" class="primary">Найти предложения</button></form>
 <small>До 50 предложений на страницу. Постраничный поиск зависит от поставщика. Цены и места подтвердите у поставщика перед бронированием.</small><div id="samo-results"></div>`;
}
Object.assign(actions, {
  runJob: async (b) => {
    await api("admin/jobs/" + b.dataset.id, {});
    await office();
    toast("Задача выполнена");
  },
  retry: async (b) => {
    await api("admin/retry/" + b.dataset.id, {});
    await office();
    toast("Повтор поставлен в очередь");
  },
  refundCheck: (b) =>
    api("admin/refund/" + b.dataset.id + "/check", {}).then(() =>
      refreshOrder(b.dataset.id),
    ),
  sample: () => {
    const key = "example-01";
    const start = new Date(Date.now() + 30 * 86400000)
      .toISOString()
      .slice(0, 10);
    const content = JSON.stringify(
      {
        generated_at: tsNow(),
        currency: "RUB",
        offers: [{ key, rates: { [start]: { price: 54900, capacity: 8 } } }],
      },
      null,
      2,
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([content], { type: "application/json" }),
    );
    a.download = "price.example.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  },
});

const accessSections = {
  arrival: "От высадки до отеля", entrance: "Вход в здание", lift: "Лифт или путь до этажа",
  corridor: "Коридор", room: "Вход в номер", deck: "Настил на пляже",
  water: "Спуск в воду", chair: "Специальное кресло на пляже",
};
const accessStatus = {
  unknown: "Нет сведений", level: "Без ступеней", steps: "Есть ступени",
  ramp: "Есть пандус", lift: "Есть подъёмник", barrier: "Недоступно",
  available: "В наличии",
};
function editAccess(t) {
  return '<details class="mt-fields"><summary>Доступность маршрута и пляжа</summary>' +
    '<p>Каждый участок проверяется отдельно. Укажите публичный источник, без личных контактов.</p>' +
    Object.entries(accessSections).map(([key,label])=>{
      const pref = "access_"+key+"_", v = t.access_route?.[key] || {};
      return '<details><summary>'+label+'</summary>' +
        field("Условия", '<select name="'+pref+'status">'+Object.entries(accessStatus)
          .filter(([id])=>key==="chair"?["available","barrier","unknown"].includes(id):id!=="available")
          .map(([id,name])=>option(id,name,v.status || "unknown")).join("")+"</select>") +
        input("Ширина в см",pref+"width",v.width || "",'type="number" min="15" max="1000"') +
        input("Источник",pref+"source",v.source || "",'maxlength="90"') +
        input("Дата проверки",pref+"checked",v.checked || "",'type="date"') +
        input("Уклон участка, %",pref+"slope",v.slope ?? "",'type="number" min="1" max="100"') +
        input("Уклон обхода, %",pref+"detourSlope",v.detourSlope ?? "",'type="number" min="0" max="100"') +
        input("Обход препятствия",pref+"detour",v.detour || "",'maxlength="160"') +
        input("Дополнительные минуты",pref+"minutes",v.minutes || "",'type="number" min="1" max="720"') +
        "</details>";
    }).join("")+"</details>";
}
function readAccess(values) {
  const route={};
  for(const section of Object.keys(accessSections)){
    const v={};
    for(const key of ["status","width","source","checked","detour","minutes","slope","detourSlope"]){
      const k="access_"+section+"_"+key;
      const value=String(values[k]||"").trim();
      delete values[k];
      if(value && (key!=="status" || value!=="unknown"))
        v[key]=["width","minutes","slope","detourSlope"].includes(key)?Number(value):value;
    }
    if(Object.keys(v).length) route[section]=v;
  }
  return route;
}
function routeAccess(t){
  return '<details class="mt-fields" id="accessRoute"><summary>Путь до номера и доступность пляжа</summary>' +
    '<p>Неизвестные участки стоит уточнить до бронирования. Ширина сама по себе не гарантирует проезд.</p>' +
    input("Ширина кресла в см для сравнения","chairWidth","","type=number min=1 max=1000") +
    Object.entries(accessSections).map(([key,label])=>{
      const row=t.access_route?.[key] || {};
      return '<p><strong>'+label+'</strong> · '+esc(accessStatus[row.status] || accessStatus.unknown)+
        (row.width?' · '+esc(row.width)+' см <output data-width="'+esc(row.width)+'"></output>':'')+
        (row.slope!=null?'<br>Уклон '+esc(row.slope)+'% → '+esc(row.detourSlope)+'% по обходу':'')+(row.detour?'<br>Обход · '+esc(row.detour)+' (+'+esc(row.minutes)+' мин)':'')+
        (row.source?'<br><small>'+esc(row.source)+' · '+esc(row.checked)+'</small>':'')+'</p>';
    }).join('')+'</details>';
}
function bindWidths(){
  const chair=$("#accessRoute input");
  if(!chair)return;
  chair.oninput=()=>{
    const cm=chair.valueAsNumber;
    for(const out of document.querySelectorAll("#accessRoute output")){
      const space=Number(out.dataset.width)-cm;
      out.textContent=!chair.validity.valid || !cm ? "" :
        space<=0 ? " · нет запаса ширины" : " · запас "+space+" см";
    }
  };
}
function waitForTour(t) {
  const panel=document.createElement("details");
  panel.className="mt-planner";
  panel.innerHTML='<summary>Лист ожидания на заезд</summary><p>В порядке записи для целой группы. Проверяйте статус здесь. При наличии мест окно ответа действует 15 минут. Места не блокируются до оформления брони. Уступка перемещает в конец.</p>'+
    '<label>Дата<select>'+Object.keys(t.slots).sort().map(d=>option(d,dateLabel(d,true),"")).join("")+
    '</select></label><label>Человек'+countSelect(1)+'</label>'+
    '<label class="check"><input type="checkbox" name="linked">Взаимозаменяемая дата. При бронировании другой отмеченной даты этого тура запись снимается.</label>'+
    '<div class="buttons"><button class="soft" data-wait="status">Обновить</button><button class="primary" data-wait="join">Встать в очередь</button>'+
    '<button class="soft" data-wait="yield">Уступить</button><button class="soft" data-wait="leave">Снять запись</button></div><output aria-live="polite"></output>';
  $("#route-checks").before(panel);
  const out=panel.querySelector("output"), [day,count]=panel.querySelectorAll("select");
  panel.onchange=()=>out.replaceChildren();
  panel.onclick=async e=>{
    const action=e.target.dataset.wait;
    if(!action)return;
    const controls=panel.querySelectorAll("select,button,input");
    controls.forEach(c=>c.disabled=true);
    try {
      const v=await api("tours/"+t.id+"/wait",{action,departure:day.value,people:Number(count.value),linked:panel.querySelector('[name=linked]').checked});
      out.replaceChildren();
      if(v.stats)out.textContent="За 7 дней на эту дату принято "+v.stats.accepted+", истекло "+v.stats.expired+". ";
      if(!v.ticket){out.append("На эту дату нет активной записи.");return}
      panel.querySelector('[name=linked]').checked=v.linked;
      count.value=v.people;
      out.textContent+="Запись № "+v.ticket+" · позиция "+v.position+" · группа "+v.people+
        " · не хватает мест "+v.missing+" · цена при записи "+money(v.previous)+" · сейчас "+money(v.current);
      if(v.until){
        const a=document.createElement("a");
        a.className="text";
        a.href="/tour/"+t.id+"?start="+day.value+"&people="+v.people;
        a.textContent=" Перейти к оформлению до "+new Date(v.until*1000).toLocaleString("ru-RU");
        out.append(a);
      }
    }catch(err){out.textContent=err.message}
    finally{controls.forEach(c=>c.disabled=false)}
  };
}
