let desk,
  officeRevision = 0,
  tab = "orders",
  needle = "",
  stage = "";
const stages = {
  new: ["contact", "confirmed", "cancelled"],
  contact: ["confirmed", "cancelled"],
  confirmed: ["completed", "cancelled"],
  cancelled: [],
  completed: [],
};
const adminTabs = {
  orders: ["ClipboardList", "Заявки"],
  tours: ["Luggage", "Туры"],
  clients: ["Users", "Клиенты"],
  ops: ["RotateCcw", "Поставщики и сервисы"],
  stats: ["ChartNoAxesCombined", "Аналитика"],
  metrics: ["ChartNoAxesCombined", "Спрос и доход"],
  agency: ["ShieldCheck", "Выезды и контроль"],
  checks: ["Clock3", "Сверка и прогноз"],
};
const stamp = (ts) =>
  new Date(ts * 1000).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
async function office() {
  const revision = ++officeRevision;
  if (data.role !== "staff") {
    main.innerHTML = wrap(
      noResult(
        "LockKeyhole",
        "Панель сотрудников",
        "Для доступа к заявкам и каталогу войдите с учётной записью сотрудника.",
        data.role
          ? '<button data-a="logout" class="primary">Выйти из кабинета клиента</button>'
          : '<button class="primary" data-a="staff">Войти в панель</button>',
      ),
    );
    if (!data.role) login(false, true);
    return;
  }
  const updated = await api("admin");
  if (revision !== officeRevision || data.role !== "staff") return;
  desk = updated;
  orders = desk.orders;
  if (await tripSection("/admin")) return;
  main.innerHTML =
    wrap(`<div class="row title"><h1>Управление турами</h1><button class="soft" data-a="logout">${ic("LogOut", 17)} Выйти</button></div>
 ${desk.returning?.length?`<section class="mt-note"><h2>Возврат номеров в ближайшие сутки</h2>${desk.returning.map(v=>`<p><a href="/admin?section=brief&trip=${v.id}-${v.day}">${esc(v.title)} · ${v.day}</a> · договор ${esc(v.contract)} · ${v.rooms} номеров по данным от ${esc(v.checked)} · возврат ${esc(new Date(v.release).toLocaleString("ru-RU"))}</p>`).join("")}</section>`:""}
 ${tripNavigation("/admin")}
 <details id="feedRecord" class="mt-planner"></details>
 ${window.roomSwap.entry(true)}
 <div class="filters admin-tabs">${Object.entries(adminTabs)
   .map(
     ([key, [i, label]]) =>
       `<button class="chip" data-a="tab" aria-pressed="${tab === key}" data-id="${key}">${ic(i, 18)} ${label}</button>`,
   )
   .join("")}${iconButton("reload", "RotateCcw", "Обновить")}</div>
 <div id="desk"></div>`);
  feedRecords($("#feedRecord"),desk.tours);
  if (tab === "ops") return controlRoom();
  if (tab === "stats") return statistics();
  if (tab === "metrics") return travelMetrics();
  if (tab === "agency") return agency();
  if (tab === "checks") return operationalChecks();
  $("#desk").innerHTML =
    `<div class="admin-filter"><input type="search" placeholder="Поиск" value="${esc(needle)}" id="filter" aria-label="Поиск">
 ${
   tab === "orders"
     ? `<select id="stage" aria-label="Статус">${Object.entries({
         "": "Все статусы",
         ...statusNames,
         overdue: "Срок контакта прошёл",
         mine: "Мои заявки",
         held: "В резерве",
         unpaid: "Ожидают оплаты",
       })
         .map(([k, v]) => option(k, v, stage))
         .join("")}</select>`
     : ""
 }
 ${tab === "tours" ? '<button class="primary" data-a="newTour">+ Добавить тур</button>' : '<button class="soft" data-a="export">' + ic("Download", 17) + " Скачать CSV</button>"}</div><div id="list"></div>`;
  $("#filter").oninput = (e) => {
    needle = e.target.value;
    officeList();
  };
  if ($("#stage"))
    $("#stage").onchange = (e) => {
      stage = e.target.value;
      officeList();
    };
  officeList();
}
function clients() {
  const list = new Map();
  for (const o of orders) {
    const phone =
      o.phone.replace(/\D/g, "").replace(/^8(?=\d{10}$)/, "7") +
      "|" +
      norm(o.name) +
      "|" +
      norm(o.email);
    if (!list.has(phone))
      list.set(phone, {
        name: o.name,
        phone: o.phone,
        email: o.email,
        total: 0,
        count: 0,
        last: o.created,
      });
    const r = list.get(phone);
    r.count++;
    if (["confirmed", "completed"].includes(o.state))
      r.total += o.total - o.refunded;
  }
  return [...list.values()];
}
function availablePrice(t) {
  const prices = Object.keys(t.slots)
    .filter((d) => t.slots[d] > 0)
    .map((d) => fare(t, d));
  if (!prices.length) return "Нет мест";
  return (new Set(prices).size > 1 ? "от " : "") + money(Math.min(...prices));
}
function current() {
  const list =
    tab === "orders" ? orders : tab === "tours" ? desk.tours : clients();
  return list.filter(
    (o) =>
      (tab !== "orders" ||
        !stage ||
        o.state === stage ||
        (stage === "overdue" &&
          o.follow_up &&
          o.follow_up < tsNow() &&
          ["new", "contact", "confirmed"].includes(o.state)) ||
        (stage === "mine" && o.manager === data.email) ||
        (stage === "held" && o.hold_until > tsNow()) ||
        (stage === "unpaid" && o.state === "confirmed" && !o.paid && !o.hold?.settled)) &&
      norm(
        [
          o.name,
          o.title,
          o.country,
          o.email,
          o.phone,
          o.code,
          o.place,
          o.manager,
          o.supplier,
          o.reference,
        ].join(" "),
      ).includes(norm(needle)),
  );
}
const table = (names, body) =>
  `<div class="table-wrap"><table><thead><tr>${names.map((n) => `<th>${n}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`;
function officeList() {
  const list = current();
  if (!list.length) {
    $("#list").innerHTML =
      '<p class="empty">Пока нет записей по этому запросу.</p>';
    return;
  }
  if (tab === "orders")
    $("#list").innerHTML = table(
      ["Номер", "Клиент", "Тур", "Сумма", "Статус", ""],
      list
        .map(
          (o) =>
            `<tr><td><b>${o.code}</b><small>${stamp(o.created)}</small>${dueLabel(o)}</td><td>${esc(o.name)}<small>${esc(o.phone)}</small></td><td>${esc(o.title)}<small>${dateLabel(o.start)} · ${people(o.people)}</small></td><td>${money(o.total)}</td><td>${badge(o)}<small>${esc(o.manager || "Без менеджера")}</small>${o.hold_until > tsNow() ? "<small>Резерв до " + stamp(o.hold_until) + "</small>" : ""}</td><td><button class="text" data-a="order" data-id="${o.code}">Открыть</button></td></tr>`,
        )
        .join(""),
    );
  if (tab === "clients")
    $("#list").innerHTML = table(
      ["Имя", "Телефон", "Почта", "Заявок", "Сумма броней", "Последняя заявка"],
      list
        .map(
          (o) =>
            `<tr><td>${esc(o.name)}</td><td>${esc(o.phone)}</td><td>${esc(o.email)}</td><td>${o.count}</td><td>${money(o.total)}</td><td>${stamp(o.last)}</td></tr>`,
        )
        .join(""),
    );
  if (tab === "tours")
    $("#list").innerHTML = table(
      ["Название", "Направление", "Цена", "Дат впереди", "Публикация", ""],
      list
        .map(
          (t) =>
            `<tr><td><b>${esc(t.title)}</b><small>${esc(t.category)}</small></td><td>${esc(t.country)} · ${esc(t.place)}</td><td>${availablePrice(t)}</td><td>${Object.keys(t.slots).length}</td><td>${t.expired ? "Нет свежего прайса" : t.active ? "В каталоге" : "Скрыт"}<small>${esc(t.supplier)} ${t.synced_at ? stamp(t.synced_at) : ""}</small></td><td><button class="text" data-a="editTour" data-id="${t.id}">Изменить</button></td></tr>`,
        )
        .join(""),
    );
}
async function openOrder(o) {
  const history = await api("admin/history/" + o.code);
  modal(
    o.code,
    `<div class="summary"><h3>${esc(o.title)}</h3><p>${dateLabel(o.start, true)} · ${people(o.people)} · ${money(o.total)}</p>${badge(o)}</div>
 <p><b>${esc(o.name)}</b> · <a class="text" href="tel:${esc(o.phone.replace(/[^+\d]/g, ""))}">${esc(o.phone)}</a><br>${esc(o.email)}<br>${esc(o.message)}</p>
 <form id="process">${field("Статус", '<select name="state">' + [o.state, ...stages[o.state]].map((s) => option(s, statusNames[s], o.state)).join("") + "</select>")}
 ${["new","contact"].includes(o.state) ? field("Причина отмены подбора (необязательно)", '<select name="outcome">' + ["","Цена","Сроки","Маршрут","Нет ответа","Другое"].map(r=>option(r,r||"Без причины","")).join("") + "</select>") : ""}
 ${extraCRM(o)}${field("Заметка для сотрудников", `<textarea name="memo" maxlength="3000">${esc(o.memo)}</textarea>`)}
 ${errorBlock}<button class="primary full" type="submit">Сохранить</button></form>
 <div class="buttons space">${chatEntry(o,true)}<button class="text" data-a="document" data-id="${o.code}">Заявка и маршрут</button>
 ${o.paying && !o.paid ? `<button class="soft" data-a="checkPay" data-id="${o.code}">Проверить платёж</button>` : ""}</div>
 <details id="dialog-todo"><summary>Обещание в ответ на заявку</summary><form id="dialog-promise">
 ${input("Что обещали туристу","task","","required maxlength=100")}${input("Ответить до, по часам устройства","due","","required type=datetime-local")}${input("Служебный контакт","contact","","required maxlength=100")}
 ${errorBlock}<button class="soft" type=submit>Добавить к задачам смены</button><output role=status></output></form>
 <a href="/admin?section=journey&trip=${encodeURIComponent(o.code)}">Просроченные ответы и задачи заказа</a></details>
 ${balance(o)}${opsRequest(o)}<h3>История статусов</h3>${history.map((h) => `<p>${stamp(h.stamp)} · ${statusNames[h.state]} · ${esc(h.email || "Клиент")}</p>`).join("")}`,
    true,
  );
  submit("#dialog-promise",async v=>{
    const path="journey/"+encodeURIComponent(o.code),current=await api(path);
    await api(path,{rev:current.rev,data:{kind:"promise",task:v.task,due:Date.parse(v.due)/1000,contact:v.contact}});
    const form=$("#dialog-promise");
    if(form){form.reset();form.querySelector("output").textContent="Обещание записано.";}
  });
  if(!data.mango_demo) refundForm(o);
  if (data.mango_demo && o.issued && o.paying && !o.paid && o.state === "confirmed") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "soft";
    button.textContent = "Отозвать счёт перед заменой тура";
    $("#process").after(button);
    button.onclick = async () => {
      if (!confirm("Остановить оплату этой заявки? Другой маршрут требует новой заявки. Изменение цены нужно согласовать с туристом. Бронь останется до отдельной отмены.")) return;
      button.disabled = true;
      try {
        await api("admin/orders/" + o.code + "/requote", {version:o.version});
        dlg.close();
        await office();
        toast("Счёт отозван. Отмените старую бронь после согласования замены.");
      } catch (e) {
        button.disabled = false;
        toast(e.message);
      }
    };
  }
  if(data.mango_demo&&o.requote&&!o.paying&&!o.paid&&!o.supplier&&o.state==="confirmed"){
    const f=document.createElement("form");f.id="new-price";
    f.innerHTML=`<h3>Пересмотр учебной цены</h3>${o.price_offer?"<p>"+money(o.price_offer.after)+" · "+esc(o.price_offer.state)+"</p>":""}
    ${input("Новый итог, ₽","amount","","type=number required min=1 max=1000000")}
    <label>Причина<select name="reason"><option>тариф</option><option>дата</option><option>скидка</option><option>другое</option></select></label>
    ${input("Пояснение для туриста","comment","","maxlength=240")}
    ${errorBlock}<button class="soft" type="submit">Предложить цену без списания</button>`;
    $("#process").after(f);
    submit("#new-price",async v=>{await api("admin/orders/"+o.code+"/price",{version:o.version,reason:v.reason,amount:+v.amount,comment:v.comment});dlg.close();await office()})
  }
  const form = $("#process");
  if (form.elements.reserve)
    form.elements.state.onchange = () => {
      const b = form.elements.reserve;
      b.disabled = !["new", "contact"].includes(form.elements.state.value);
      if (b.disabled) b.checked = false;
    };
  submit("#process", async (v) => {
    v.reserve = !!v.reserve;
    v.cost = numOrNull(v.cost);
    v.expense = +v.expense;
    v.follow_up = v.follow_up
      ? Math.floor(new Date(v.follow_up).getTime() / 1000)
      : null;
    await api("orders/" + o.code + "/change", { ...v, version: o.version });
    dlg.close();
    await office();
    toast("Заявка обновлена");
  });
}
function statistics() {
  const wins = orders.filter((o) =>
      ["confirmed", "completed"].includes(o.state),
    ),
    paid = orders.filter((o) => o.paid);
  const sum = (l) => l.reduce((s, o) => s + o.total, 0);
  const recent = orders.filter(
    (o) => Date.now() / 1000 - o.created < 28 * 86400,
  );
  const counts = new Map();
  for (const o of orders) counts.set(o.title, (counts.get(o.title) || 0) + 1);
  const series = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
  const forecast = orders.some(
    (o) => Date.now() / 1000 - o.created >= 28 * 86400,
  )
    ? Math.round(recent.length / 4)
    : null;
  $("#desk").innerHTML = `<div class="metrics">${[
    ["Новые заявки", orders.filter((o) => o.state === "new").length],
    [
      "Конверсия в бронь",
      (orders.length ? Math.round((wins.length / orders.length) * 100) : 0) +
        "%",
    ],
    ["Сумма броней", money(sum(wins))],
    ["Получено онлайн", money(sum(paid))],
  ]
    .map(([k, v]) => `<div class="box"><small>${k}</small><h2>${v}</h2></div>`)
    .join("")}</div>
 ${costs()}<div class="box"><h2>Спрос по турам</h2>${series.map(([name, n]) => `<p>${esc(name)} · ${n}</p><progress value="${n}" max="${series[0][1]}"></progress>`).join("") || "<p>Заявок пока нет.</p>"}<p>Прогноз заявок на 7 дней — ${forecast === null ? "появится через 28 дней после первой заявки" : forecast + " по среднему числу заявок за 4 недели"}.</p></div>`;
}
function editTour(t = {}) {
  const f = (l, k, a = "") => input(l, k, t[k], a + " required");
  const text = (l, k, max) =>
    field(
      l,
      `<textarea name="${k}" rows="4" maxlength="${max}" required>${esc(t[k])}</textarea>`,
    );
  modal(
    t.id ? "Редактирование тура" : "Новый тур",
    `<form id="tourForm">
 ${f("Название", "title", 'maxlength="96" minlength="3"')}
 <div class="two">${f("Страна", "country", 'maxlength="60" minlength="2"')}${f("Место", "place", 'maxlength="60" minlength="2"')}
 <label>Область или край<input name="region" maxlength="64" value="${esc(t.region||"")}"></label><label>Район<input name="district" maxlength="64" value="${esc(t.district||"")}"></label>
 ${field("Категория", '<select name="category">' + data.categories.map((c) => option(c, c, t.category)).join("") + "</select>")}
 ${f("Стоимость на человека, ₽", "price", "type=number min=1 max=10000000")}
 ${f("Количество ночей", "nights", "type=number min=1 max=90")}${f("Мест на каждый заезд", "capacity", "type=number min=1 max=1000")}</div>
 ${input("Даты через запятую в формате ГГГГ-ММ-ДД", "dates", t.dates?.join(", ") || "", 'placeholder="2027-07-10, 2027-07-20"')}
 <label>Загрузить фото в общую галерею · до 4 МБ<input type="file" id="upload" accept="image/jpeg,image/png,image/webp"></label><small>Используйте только фотографии, которые можно публиковать. Файл добавится в галерею сразу.</small><div class="gallery">${desk.images.map((i) => `<label><input type="radio" name="image" required value="${i}" ${i === t.image ? "checked" : ""}><img src="${photo(i)}" alt="${i}"></label>`).join("")}</div>
 ${field("Условия отмены для аналитики", '<select name="cancel_rule">'+Object.entries(cancellationRules).map(([k,v])=>option(k,v,t.cancel_rule||"unknown")).join("")+"</select>")}
 <small>Укажите группу по договору. Изменения касаются только аналитики будущих заявок.</small>
 ${itineraryFields(t)}${text("Программа, каждый день с новой строки", "program", 12000)}
 ${text("Что включено, каждый пункт с новой строки", "includes", 2500)}
 ${data.ai ? '<button type="button" data-a="draft" class="text">Предложить описание с ИИ</button>' : ""}
 ${text("Описание", "description", 3000)}
 <details><summary>Предпросмотр карточки</summary><div id="publication-view"></div></details>
 <div id="publication-conflict" role="status"></div>
 <label class="check"><input type="checkbox" name="active" ${t.active ? "checked" : ""}> Опубликовать в каталоге</label>
 <label class="check"><input type="checkbox" name="featured" ${t.featured ? "checked" : ""}> Приоритет на главной странице</label>
 ${errorBlock}<button class="primary full" type="submit">Сохранить тур</button></form>`,
    true,
  );
  const publication=$("#tourForm");
  function previewText(){
    const values = new FormData(publication);
    const summary = values.get("description") || "";
    const title = values.get("title") || "";
    const estimate = s => Math.ceil(s.trim().split(/\s+/).filter(Boolean).length * 60 / 180);
    const excerpt = (s,n) => {
      const chars=Array.from(s);
      return esc(chars.slice(0,n).join(""))+(chars.length>n?"… <s>"+esc(chars.slice(n).join(""))+"</s>":"");
    };
    const conditions = values.get("includes") || "";
    const program=values.get("program")||"";
    const channels = [["Телефон",34],["Каталог",64]].map(([label,n])=>
      "<p>"+label+" · "+n+" знака · "+excerpt(title,n)+"<br>"+excerpt(conditions,n*2)+"</p>");
    const sections={title:"Название",description:"Описание",program:"Программа",includes:"Что включено"};
    const changes = Object.entries(sections).filter(([k])=>String(t[k]||"")!==values.get(k));
    const lines = Object.keys(sections).map(k=>values.get(k)||"").join(" ");
    const dates=[...lines.matchAll(/\b(20\d\d-\d\d-\d\d)\b/g)].map(m=>m[1]);
    const old=dates.filter(d=>d<new Date().toISOString().slice(0,10));
    const preview=$("#publication-view");
    preview.innerHTML=channels.join("")+
      "<p>Чтение при 180 словах в минуту · обзор "+estimate(summary)+" с · полностью "+
      estimate(summary+" "+program+" "+conditions)+" с</p>"+
      program.split("\n").filter(s=>s.trim()).map((s,i)=>"<span>День "+(i+1)+" · "+estimate(s)+" с </span>").join(" · ")+
      (old.length?"<p>Проверьте прошедшие даты · "+esc(old.join(", "))+"</p>":"")+
      (t.id?changes.map(([k,label])=>"<details><summary>Изменено · "+label+"</summary><p><s>"+esc(t[k]||"")+"</s></p><p>"+esc(values.get(k))+"</p></details>").join(""):"");
    terms(preview,lines);
  }
  const terms=TourEditor.rules(publication,previewText);
  publication.addEventListener("input",previewText);
  previewText();
  $("#upload").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const alert = $("#tourForm [role=alert]"),
      save = $("#tourForm button[type=submit]");
    alert.textContent = "";
    save.disabled = e.target.disabled = true;
    try {
      if (file.size > 4194304) throw Error("Выберите фото до 4 МБ.");
      const response = await fetch("/api/admin/photo", {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream", "X-Mango": "1" },
        body: file,
      });
      const r = await response.json();
      if (!response.ok) throw Error(r.detail);
      if (!desk.images.includes(r.image)) {
        desk.images.unshift(r.image);
        $(".gallery").insertAdjacentHTML(
          "afterbegin",
          '<label><input type="radio" name="image" value="' +
            r.image +
            '"><img alt="Обложка" src="' +
            photo(r.image) +
            '"></label>',
        );
      }
      $("#tourForm").elements.image.value = r.image;
    } catch (err) {
      alert.textContent = err.message;
    } finally {
      save.disabled = e.target.disabled = false;
    }
  };
  submit("#tourForm", async (v) => {
    const access_route = readAccess(v), family = Family.read(v);
    const dates = v.dates
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (dates.some((s) => !/^\d{4}-\d\d-\d\d$/.test(s)))
      throw Error("Проверьте формат дат.");
    await api("admin/tours/" + (t.id || 0), {
      ...v,
      dates,
      ...parseTrip(v),
      access_route, family,
      active: !!v.active,
      featured: !!v.featured,
      version: t.version || 0,
    }).catch(err=>{
      if(err.status===409 && err.current && publication.isConnected){
        const box=$("#publication-conflict");
        box.replaceChildren();
        for(const [key,label] of Object.entries({title:"Название",description:"Описание",program:"Программа",includes:"Состав цены"})){
          if(v[key]===err.current[key])continue;
          const group=document.createElement("section");
          group.innerHTML="<h3>"+label+"</h3><p>Ваша редакция</p><pre></pre><p>На сервере</p><pre></pre>";
          const [mine,theirs]=group.querySelectorAll("pre");
          mine.textContent=v[key];theirs.textContent=err.current[key];
          box.append(group);
        }
      }
      throw err;
    });
    dlg.close();
    await office();
    toast("Тур сохранён");
  });
}
async function csv() {
  const labels =
    tab === "orders"
      ? [
          "Заявка",
          "Статус",
          "Имя",
          "Телефон",
          "Почта",
          "Тур",
          "Дата",
          "Туристов",
          "Сумма",
        ]
      : ["Имя", "Телефон", "Почта", "Заявки", "Сумма броней"];
  const rows = current().map((o) =>
    tab === "orders"
      ? [
          o.code,
          statusNames[o.state],
          o.name,
          o.phone,
          o.email,
          o.title,
          o.start,
          o.people,
          o.total,
        ]
      : [o.name, o.phone, o.email, o.count, o.total],
  );
  const cell = (v) =>
    '"' +
    String(v)
      .replace(/^[\s\u0000-\u001f]*[=+\-@]/, (m) => "'" + m)
      .replaceAll('"', '""') +
    '"';
  const blob = new Blob(
    [
      "\ufeff" +
        [labels, ...rows].map((r) => r.map(cell).join(";")).join("\r\n"),
    ],
    { type: "text/csv;charset=utf-8" },
  );
  const file = "mango-" + tab + ".csv";
  await api("admin/agency/export", { kind: tab, records: rows.length });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
Object.assign(actions, {
  tab: (b) => {
    tab = b.dataset.id;
    needle = stage = "";
    return office();
  },
  reload: office,
  order: (b) => openOrder(orders.find((o) => o.code === b.dataset.id)),
  newTour: () => editTour(),
  editTour: (b) => editTour(desk.tours.find((t) => t.id === +b.dataset.id)),
  export: csv,
  draft: async () => {
    const f = $("#tourForm"),
      v = Object.fromEntries(new FormData(f));
    if (v.description && !confirm("Заменить текущее описание черновиком?"))
      return;
    f.elements.description.value = (
      await api("assistant", {
        draft: true,
        query: [v.title, v.place, v.program, v.includes]
          .join(" ")
          .slice(0, 500),
      })
    ).text;
  },
  checkPay: async (b) => {
    const r = await api("orders/" + b.dataset.id + "/payment", {});
    dlg.close();
    await office();
    toast((data.mango_demo?"Учебный счёт · ":"")+(r.paid ? "Оплачено" : "Оплата не завершена"));
  },
});
