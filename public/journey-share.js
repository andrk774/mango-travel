"use strict";
const journeyShare = function (root, o, snapshot, tab) {
  const host = document.createElement("section");
  host.className = "hub-card";
  const title = {
    agent: "Агент поставщика",
    passenger: "Попутчик",
    boarding: "Посадка группы",
  };
  const shares = snapshot.shares || [];
  const list = (obj) =>
    Object.entries(obj || {})
      .map(([k, v]) => `<p>${esc(k)} · ${esc(v)}</p>`)
      .join("");
  const options = (a, b) =>
    Array.from({ length: b }, (_, i) => `<option>${i + a}</option>`).join("");
  const id = (x) => `mango-seat-${x.id}-${x.until}`;
  const label = (x) =>
    `${title[x.scope]} · ${esc(x.title || x.supplier)} · ${esc(x.start || "")}`;
  const documents = {
    ticket: "Билет",
    insurance: "Полис",
    permit: "Разрешение",
  };
  let body = "";
  if (!snapshot.staff && tab === "docs") {
    body =
      `<details><summary>Принять персональный доступ</summary><form data-share=join><label>Одноразовый код<input name=token required maxlength=90 autocomplete=off></label><button class=soft>Принять на сутки</button></form></details>` +
      shares
        .map((x) => {
          let text = "";
          if (x.scope === "boarding") {
            let saved = [];
            try {
              saved = JSON.parse(sessionStorage.getItem(id(x)) || "[]");
            } catch {}
            text = `<p>В этой вкладке отметки сохраняются без сети. После подключения нажмите «Синхронизировать».</p><form data-share="board" data-id="${x.id}">${Array.from({ length: x.people }, (_, i) => `<label><input type=checkbox name=seat value="${i + 1}" ${saved.includes(i + 1) || x.boarded.includes(i + 1) ? "checked" : ""} ${x.boarded.includes(i + 1) ? "disabled" : ""}> Место ${i + 1}</label>`).join("")}<button class=soft>Синхронизировать</button></form>`;
          }
          if (x.scope === "passenger") {
            const p = x.packet,
              v = x.voucher;
            text =
              `<p>Ваше место · ${x.seat}</p>` +
              (v
                ? list({
                    Отель: v.hotel,
                    Контакты: v.contact,
                    Адрес: v.address,
                    Встреча: v.meeting,
                  })
                : "<p>Без ваучера</p>") +
              (p
                ? list({
                    Отмечены:
                      [
                        p.ticket ? "Билет" : "",
                        p.insurance ? "Полис" : "",
                        p.permit ? "Разрешение" : "",
                      ]
                        .filter(Boolean)
                        .join(", ") || "—",
                    Срок: p.due,
                  })
                : "<p>Комплект ожидается</p>");
            for (const part of p?.files || []) {
              text += `<p><a download href="/api/journey-share/${x.id}/packet/${p.event}/${part}">Скачать · ${documents[part]} (JPEG)</a></p>`;
            }
          }
          if (x.scope === "agent") {
            text =
              "<p>Итоги завершённых поездок с расчётом по всему поставщику, ₽</p>" +
              list({
                Вознаграждение: x.balance[0],
                Авансы: x.balance[1],
                Переселение: x.balance[2],
                "К перечислению": x.balance[3],
              });
          }
          return `<h3>${label(x)}</h3>${text}`;
        })
        .join("");
  }
  if (snapshot.staff && o && tab === "docs") {
    body += `<details><summary>Выдать или отозвать персональный доступ</summary><p>Код действует 15 минут. Получатель входит в свой кабинет, открывает «Поездка» и получает доступ на сутки. Агент видит суммы всех завершённых заказов поставщика ${esc(o.supplier || "—")}. Проверьте адресата перед передачей кода.</p>${o.grants.map((x) => `<p>${title[x.scope]} ${x.seat || ""} · ${x.used ? "принят" : "ожидает"}</p>`).join("")}
  <form data-share=grant><label>Роль<select name=scope>${Object.keys(title)
    .filter((k) => k !== "agent" || o.supplier)
    .map((k) => `<option value="${k}">${title[k]}</option>`)
    .join(
      "",
    )}</select></label><label>Место для попутчика<select name=seat>${options(1, o.people)}</select></label><label><input type=checkbox name=revoke> Только отозвать</label><button class=soft>Заменить доступ</button></form></details>`;
  }
  if (
    snapshot.staff &&
    o &&
    tab === "docs" &&
    ["confirmed", "completed"].includes(o.state)
  ) {
    const latest = new Map(
      o.events.filter((e) => e.kind === "documents").map((e) => [e.seat, e]),
    );
    if (latest.size)
      body += `<details><summary>Выдать файлы по месту</summary><p>Один файл JPEG или PNG до 4 МБ на документ. Перед сохранением проверьте номер места и уберите персональные данные. Только вымышленные примеры. Файлы доступны по персональному коду до смены комплекта, максимум семь дней.</p>${Array.from(
        latest.values(),
      )
        .map(
          (e) =>
            `<h3>Место ${e.seat}</h3>` +
            Object.keys(documents)
              .filter((k) => e[k])
              .map(
                (k) =>
                  `<form data-share="packet" data-id="${e.id}" data-part="${k}"><label>${documents[k]}<input type=file accept="image/jpeg,image/png" required name=file></label><button class=soft>${e.files.includes(k) ? "Заменить" : "Выдать"}</button></form>${e.files.includes(k) ? `<form data-share="retract" data-id="${e.id}" data-part="${k}"><button class=soft>Удалить · ${documents[k]}</button></form>` : ""}`,
              )
              .join(""),
        )
        .join("")}</details>`;
  }
  if (o && ["docs", "cases"].includes(tab)) {
    const docs = o.events.filter((e) =>
      tab === "cases"
        ? e.kind === "luggage"
        : e.kind === "documents" && e.until,
    );
    if (docs.length)
      body +=
        `<details><summary>Подтверждающие снимки</summary><p>Загрузите копию без медицинских и паспортных данных. Только JPEG или PNG до 4 МБ. Снимки доступны владельцу заказа и сотрудникам до семи суток. Демо — только вымышленные данные.</p>` +
        docs
          .map(
            (e) =>
              `<h3>${e.kind === "luggage" ? "Багаж · " + esc(e.search) : "Справка · место " + e.seat + " до " + esc(e.until)}</h3>${o.photos
                .filter((p) => p.event === e.id)
                .map(
                  (p) =>
                    `<a target="_blank" rel=noopener href="/api/journey-scan/${p.id}">Снимок № ${p.id}</a><form data-share="remove" data-id="${p.id}"><button class=soft>Удалить копию</button></form>`,
                )
                .join(
                  "",
                )}<form data-share="scan" data-id="${e.id}"><input type=file name=file accept="image/jpeg,image/png" required><button class=soft>Сохранить снимок</button></form>`,
          )
          .join("") +
        "</details>";
  }
  if (!body) return;
  host.innerHTML = body + '<output role="alert"></output>';
  root.append(host);
  const alert = host.querySelector("output");
  function cache(f) {
    const x = shares.find((g) => g.id === +f.dataset.id);
    const seats = new FormData(f).getAll("seat").map(Number);
    sessionStorage.setItem(id(x), JSON.stringify(seats));
    return { x, seats };
  }
  host.onchange = (e) => {
    const f = e.target.form;
    if (f?.dataset.share === "board")
      try {
        cache(f);
      } catch {
        alert.textContent = "Браузер не сохранил отметки.";
      }
  };
  host.onsubmit = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const f = e.target,
      d = Object.fromEntries(new FormData(f)),
      k = f.dataset.share,
      b = f.querySelector("button");
    b.disabled = true;
    try {
      if (k === "board") {
        const { x, seats } = cache(f);
        if (!navigator.onLine)
          throw Error("Без сети. Синхронизируйте позже в этой вкладке.");
        if (!seats.length) throw Error("Нет новых отметок");
        await api("journey-share/" + x.id, { seats });
        sessionStorage.removeItem(id(x));
      }
      if (k === "join") await api("journey-share", { token: d.token.trim() });
      if (k === "grant") {
        const result = await api("journey/" + o.code + "/grant", {
          scope: d.scope,
          seat: +d.seat,
          revoke: !!d.revoke,
        });
        if (result.token) {
          alert.textContent = "Скопируйте код · " + result.token;
          return;
        }
      }
      if (k === "remove") {
        if (!confirm("Удалить этот снимок?")) return;
        await api("journey-scan/" + f.dataset.id + "/remove", {});
      }
      if (k === "retract") {
        if (!confirm("Удалить файл для этого места?")) return;
        await api(
          `journey/${o.code}/packet/${f.dataset.id}/${f.dataset.part}/remove`,
          {},
        );
      }
      if (k === "scan" || k === "packet") {
        const result = await fetch(
          "/api/journey/" +
            o.code +
            (k === "scan"
              ? "/scan/" + f.dataset.id
              : `/packet/${f.dataset.id}/${f.dataset.part}`),
          {
            method: "POST",
            headers: { "X-Mango": "1" },
            body: new FormData(f),
          },
        );
        if (!result.ok)
          throw Error("Проверьте разрешение, размер и формат снимка.");
      }
      location.reload();
    } catch (err) {
      alert.textContent = err.message;
    } finally {
      b.disabled = false;
    }
  };
};
