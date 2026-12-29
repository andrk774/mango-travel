// In-app notices are rendered for the owner only. Count a reminder once it is visible.
const opsObserver =
  window.IntersectionObserver &&
  new IntersectionObserver((entries) => {
    for (const item of entries) {
      if (!item.isIntersecting || document.hidden || !item.target.isConnected)
        continue;
      opsObserver.unobserve(item.target);
      const code = item.target.dataset.notice;
      api("orders/" + code + "/followup", { action: "seen" }).catch(() => {});
    }
  });

function opsReminders(o) {
  const v = o.ops;
  if (!v) return "";
  if (v.remind)
    requestAnimationFrame(() => {
      const notice = document.querySelector(
        '[data-notice="' + CSS.escape(o.code) + '"]',
      );
      if (notice && opsObserver) opsObserver.observe(notice);
    });
  return `<section class="trip-notice" aria-label="Подготовка к поездке">
    ${
      v.memo
        ? `<h3>${ic("CheckCircle2", 18)} Памятка перед выездом</h3>
      <p>${esc(o.route)} · ${dateLabel(o.start, true)} · ${people(o.people)}.
      Скачайте путёвку и сверьте время встречи с организатором.
      ${o.paid ? "Оплата получена." : "Уточните порядок оплаты у менеджера."}
      ${o.policy?.status === "pending" ? "Запросите подтверждение полиса." : ""}
      ${esc(data.support)}</p>`
        : ""
    }
    ${
      v.requested
        ? `<div${v.remind ? ' data-notice="' + esc(o.code) + '"' : ""}>
       ${v.remind ? "<strong>Напоминание о талоне</strong>" : ""}
       <p>Менеджер запросил талон на трансфер. Передайте только фрагмент с маршрутом без личных данных.</p>
       <button class="soft" data-a="opsUpload" data-id="${o.code}">Прикрепить талон</button></div>`
        : ""
    }
    ${
      v.uploaded
        ? v.checked
          ? "<p>Талон проверен, снимок удалён.</p>"
          : v.stored
            ? `<p>Талон отправлен на проверку. <button class="text" data-a="opsFollow" data-id="${o.code}" data-act="remove" data-ref="${v.revision}">Удалить снимок</button></p>`
            : "<p>Срок хранения снимка истёк. При необходимости менеджер запросит новый талон.</p>"
        : ""
    }
    <button class="text" data-a="opsFollow" data-id="${o.code}" data-act="${v.muted ? "resume" : "mute"}">
      ${v.muted ? "Включить" : "Выключить"} напоминания в кабинете по этой поездке</button>
  </section>`;
}

function opsRequest(o) {
  if (["completed", "cancelled"].includes(o.state) || o.start < data.today)
    return "";
  const label = {
    requested: "Талон запрошен",
    stored: "Талон получен, откройте «Выезды и контроль»",
    checked: "Талон проверен",
  }[o.ticket];
  if (label) return `<p>${label}</p>`;
  return `<p><button class="soft" data-a="opsAsk" data-id="${o.code}">Запросить талон трансфера</button>
    <small>Статус и проверка в разделе «Выезды и контроль».</small></p>`;
}

const opsButton = (action, id, label) =>
  `<button type="button" class="text" data-a="${action}" data-id="${esc(id)}">${esc(label)}</button>`;
const opsShare = (n, all) =>
  all
    ? ((100 * n) / all).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) +
      "%"
    : "—";
const opsSources = {
  direct: "Напрямую",
  email: "Почта",
  telegram: "Telegram",
  social: "Соцсети",
  agency: "Агентство",
  search: "Поиск",
  other: "Прочее",
};

function opsInsights(r) {
  const x = r.requests,
    other = x.asked - x.reminded;
  return `<section class="box" id="agency-funnel" tabindex="-1">
    <h2>Источники заявок</h2>
    <p>По одному показу и переходу на тур за посещение. Суммы учитывают поступления и последующие возвраты.</p>
    ${
      r.results.sources.length
        ? table(
            [
              "Источник",
              "Тур",
              "Показы",
              "Переходы",
              "Заявки",
              "Подтверждены",
              "Оплачены",
              "За вычетом возвратов",
            ],
            r.results.sources
              .map(
                (s) => `<tr>
        <td>${esc(opsSources[s.source] || "Акция №" + s.source)}</td><td>${esc(s.title)}</td>
        <td>${s.views}</td><td>${s.clicks}</td><td>${s.orders}</td><td>${s.confirmed}</td>
        <td>${s.paid}</td><td>${money(s.net)}</td></tr>`,
              )
              .join(""),
          )
        : "<p>Показов ещё нет.</p>"
    }
    <details class="agency-dates"><summary>Спрос по датам выезда</summary>
      ${
        r.results.dates?.length
          ? table(
              ["Заезд", "Тур", "Просмотры даты", "Заявки", "Подтверждены"],
              r.results.dates
                .map(
                  (
                    s,
                  ) => `<tr><td>${dateLabel(s.start, true)}</td><td>${esc(s.title)}</td>
        <td>${s.views}</td><td>${s.orders}</td><td>${s.confirmed}</td></tr>`,
                )
                .join(""),
            )
          : "<p>Туристы пока не выбирали дату.</p>"
      }
    </details>
    <h3>Как выбирают дату</h3>
    ${table(
      ["Способ", "Открытия", "Ошибки выбора", "До заявки", "До брони"],
      ["calendar", "list"]
        .map((v) => {
          const a = r.results.variants.find((z) => z.variant === v) || {
            clicks: 0,
            converted: 0,
            accepted: 0,
            errors: 0,
          };
          return `<tr><td>${v === "calendar" ? "Календарь" : "Список"}</td><td>${a.clicks}</td>
        <td>${a.errors} · ${opsShare(a.errors, a.clicks)}</td><td>${a.converted} · ${opsShare(a.converted, a.clicks)}</td>
        <td>${a.accepted} · ${opsShare(a.accepted, a.clicks)}</td></tr>`;
        })
        .join(""),
    )}
    <small>Показаны доли открытий тура с ошибкой даты, с заявкой и с подтверждённой или завершённой поездкой. Повторные заявки за посещение учитываются один раз.</small>
    <h3>Талоны и напоминания</h3>
    <p>Загрузили после показа напоминания — <b>${x.after_notice} из ${x.reminded} · ${opsShare(x.after_notice, x.reminded)}</b>.
    Без показа — <b>${x.without_notice} из ${other} · ${opsShare(x.without_notice, other)}</b>.
    Отключали напоминания — <b>${x.opt_out} из ${x.asked} · ${opsShare(x.opt_out, x.asked)}</b>.</p>
    <small>Считаются заявки с запросом талона. Наблюдение не доказывает эффект рассылки.</small>
  </section>`;
}

function opsChecklist() {
  const pending = [];
  desk.tours.forEach((t) => {
    const misses = [];
    if (!t.active) misses.push("опубликовать");
    if (t.expired) misses.push("обновить прайс");
    else if (!Object.keys(t.slots).length) misses.push("добавить будущие даты");
    else if (!Object.values(t.slots).some((n) => n > 0))
      misses.push("нет свободных мест");
    if (misses.length)
      pending.push(`<div class="agency-row"><span>${esc(t.title)}<small>${misses.join(" • ")}</small></span>
      ${opsButton("editTour", t.id, "Открыть")}</div>`);
  });
  return `<section class="box"><h2>Готовность к продаже</h2>
    <p>${desk.tours.length ? `В продаже с местами · ${desk.tours.length - pending.length} из ${desk.tours.length}` : "Создайте первый тур, укажите программу, стоимость, обложку, дату и вместимость. Отметьте публикацию."}</p>
    ${pending.join("")}<button class="soft" data-a="newTour">Добавить тур</button>
  </section>`;
}

function opsSupplier(items) {
  const names = {
    manual: "Нужна ручная проверка",
    feed_failed: "Ошибка загрузки общего прайса",
    stale: "Нет свежего прайса",
    available: "Места есть",
    empty: "Свободных мест нет",
    disabled: "Подключение не настроено",
    unknown: "Запросов ещё не было",
    offers: "Есть предложения",
    no_offers: "По запросу нет предложений",
    offline: "Нет связи",
    invalid: "Ошибка ответа",
  };
  return `<section class="box"><h2>Состояние поставщиков</h2>
    ${items
      .map(
        (
          s,
        ) => `<div class="agency-row"><span>${esc(s.supplier)}<small>${esc(s.title)}
      ${s.stamp ? " • " + stamp(s.stamp) : ""}</small>
      ${s.missing_since ? `<strong class="mt-late">В прайсе нет направления с ${stamp(s.missing_since)}. Показан последний полученный остаток.</strong>` : ""}</span><strong>${esc(names[s.state])}</strong></div>`,
      )
      .join("")}
    <small>Показаны последние наблюдения. При ошибке обновления наличие нужно уточнить.</small>
    <button data-a="tab" data-id="ops" class="text">Проверить прайс и подключение</button>
  </section>`;
}

function opsCampaigns(r) {
  const active = desk.tours.filter(
    (t) => t.active && !t.expired && Object.values(t.slots).some((n) => n > 0),
  );
  return `<section class="box" id="agency-offers" tabindex="-1">
    <h2>Акции отелей</h2>
    <p>Акция действует до конца указанного дня. Изменение тура снимает одобрение.</p>
    ${
      active.length
        ? `<form id="ops-campaign">
      ${field("Тур", '<select name="tour_id">' + active.map((t) => option(t.id, t.title, 0)).join("") + "</select>")}
      ${input("Текст на карточке", "title", "", 'required minlength="3" maxlength="100"')}
      ${input("Дата окончания", "until", "", 'type="date" min="' + data.today + '" required')}
      ${errorBlock}<button type="submit" class="primary">Одобрить и опубликовать</button></form>`
        : "<p>Сначала подготовьте тур к продаже.</p>"
    }
    ${r.campaigns
      .map(
        (c) => `<div class="agency-row"><span><b>№${c.id} · ${esc(c.title)}</b>
      <small>${esc(c.tour)} · до ${dateLabel(c.until_day, true)}</small>
      <small>Согласовано · ${esc(c.approver)} · ${stamp(c.approved_at)}</small>
      <small>${c.active ? "На витрине" : c.closed_at ? "Закрыта" : "Снята, закройте перед новой публикацией"}</small></span>
      ${c.closed_at ? "" : opsButton("opsClose", c.id, "Закрыть")}</div>`,
      )
      .join("")}
  </section>`;
}

function opsAudit(r) {
  const labels = {
    csv_orders: "Выгрузка заявок",
    csv_clients: "Выгрузка клиентов",
    review: "Просмотр талона",
    staff_added: "Выданы права сотрудника",
    staff_removed: "Сняты права сотрудника",
    bulk: "Массовое чтение заявок",
  };
  return `<section class="box" id="agency-audit" tabindex="-1">
    <h2>Контроль доступа</h2>
    <p>В журнале и счётчике выгрузок учтены последние 100 событий. Массовая выгрузка начинается с 50 записей.</p>
    <div class="agency-log">${
      r.events
        .map(
          (e) => `<div class="agency-row"><span>${esc(labels[e.event])}
      <small>${stamp(e.stamp)} • учётная запись №${e.subject}</small></span>
      ${
        e.records >= 50
          ? '<strong class="agency-alert">Массовая · ' + e.records + "</strong>"
          : e.records
            ? "<b>" + e.records + "</b>"
            : ""
      }</div>`,
        )
        .join("") || "Нет событий."
    }</div></section>`;
}

function opsInbox(r) {
  const pending = r.policies
    .map((p) => {
      const ready =
        orders.find((o) => o.code === p.code)?.state === "confirmed" &&
        p.start >= data.today;
      return `<div class="agency-row"><span>${opsButton("order", p.code, p.code)} · ${esc(p.provider)}
      <small>${esc(p.title)} • ${dateLabel(p.start, true)} • ${money(p.amount)}</small></span>
      ${ready ? opsButton("opsIssued", p.code, "Отметить проверку полиса") : p.start < data.today ? "Дата прошла" : "Ждём бронь"}</div>`;
    })
    .join("");
  const files = r.files
    .map(
      (
        f,
      ) => `<div class="agency-row"><span>${opsButton("order", f.code, f.code)}
    <small>${dateLabel(f.start, true)} • Запрошено ${stamp(f.requested)}</small></span>
    ${
      f.start < data.today
        ? "Дата прошла"
        : f.expires
          ? opsButton("opsReview", f.code + "." + f.revision, "Проверить талон")
          : f.uploaded
            ? opsButton("opsAsk", f.code, "Запросить заново")
            : "Ждём загрузку"
    }</div>`,
    )
    .join("");
  return `<section class="box" id="agency-inbox" tabindex="-1"><h2>Ожидают полиса · ${r.policies.length}</h2>
    <p>Учебные расчёты. Отметка сотрудника не оформляет страховку.</p>${pending || "<small>Нет незавершённых проверок.</small>"}
    <h3>Талоны на трансфер · ${r.files.length}</h3>${files || "<small>Чтобы запросить талон, откройте заявку.</small>"}</section>`;
}

async function agency() {
  const target = $("#desk");
  target.innerHTML = '<p role="status">Загружаем отчёт…</p>';
  let r;
  try {
    r = await api("admin/agency");
  } catch (err) {
    if (target.isConnected)
      target.innerHTML = `<p role="alert">${esc(err.message)}</p><button class="soft" data-a="reload">Повторить</button>`;
    return;
  }
  if (!target.isConnected || tab !== "agency") return;
  target.innerHTML = `<div class="agency">
    <div class="agency-head"><div><small>Mango Compare</small><h2>Выезды и контроль</h2></div>
    <button class="soft" data-a="reload">Обновить данные</button></div>
    <div class="agency-kpis">
       <a href="#agency-inbox"><small>Талоны и полисы</small><b>${r.policies.length + r.files.length}</b></a>
       <a href="#agency-offers"><small>Активные акции</small><b>${r.campaigns.filter((c) => c.active).length}</b></a>
       <a href="#agency-audit"><small>Выгрузки от 50 строк</small><b>${r.events.filter((e) => e.event.startsWith("csv_") && e.records >= 50).length}</b></a>
       <a href="#agency-funnel"><small>Визиты на туры</small><b>${r.results.sources.reduce((n, x) => n + x.views, 0)}</b></a>
    </div>
    <div class="agency-grid"><div>${opsInbox(r)}${opsChecklist()}${opsSupplier(r.suppliers)}</div>
      <div>${opsCampaigns(r)}${opsAudit(r)}</div></div>
    ${opsInsights(r)}</div>`;
  if ($("#ops-campaign"))
    submit("#ops-campaign", async (v) => {
      const t = desk.tours.find((t) => t.id === +v.tour_id);
      await api("admin/agency/campaign", {
        ...v,
        tour_id: t.id,
        version: t.version,
      });
      await office();
      toast("Акция опубликована");
    });
}
Object.assign(actions, {
  opsClose: async (b) => {
    if (!confirm("Закрыть акцию?")) return;
    await api("admin/agency/campaign/" + b.dataset.id + "/close", {});
    await office();
  },
  opsIssued: async (b) => {
    if (!confirm("Учебное подтверждение проверено? Полис не выпускается."))
      return;
    await api("admin/agency/" + b.dataset.id + "/issued", {});
    await office();
  },
  opsAsk: async (b) => {
    await api("admin/agency/" + b.dataset.id + "/request", {});
    if (dlg.open) {
      b.textContent = "Талон запрошен";
      b.disabled = true;
      const order = orders.find((o) => o.code === b.dataset.id);
      if (order) order.ticket = "requested";
    } else await office();
  },
  opsReview: (b) => {
    const [code, revision] = b.dataset.id.split(".");
    modal(
      "Талон " + code,
      `<img class="agency-photo" alt="Талон трансфера" src="/api/admin/agency/${code}/attachment?revision=${revision}">
    <button class="primary" data-a="opsDone" data-id="${code}" data-ref="${revision}" disabled>Проверено, удалить снимок</button>`,
    );
    const image = $(".agency-photo");
    image.onload = () => {
      if (image.isConnected) image.nextElementSibling.disabled = false;
    };
    image.onerror = () => {
      if (image.isConnected)
        image.replaceWith("Снимок недоступен. Обновите список.");
    };
  },
  opsDone: async (b) => {
    await api("admin/agency/" + b.dataset.id + "/checked", {
      revision: +b.dataset.ref,
    });
    dlg.close();
    await office();
  },
  opsFollow: async (b) => {
    if (b.dataset.act === "remove" && !confirm("Удалить снимок из заявки?"))
      return;
    await api("orders/" + b.dataset.id + "/followup", {
      action: b.dataset.act,
      revision: b.dataset.ref ? +b.dataset.ref : null,
    });
    await account();
  },
  opsUpload: (b) => {
    const code = b.dataset.id;
    modal(
      "Талон на трансфер",
      `<p>Нужен фрагмент с маршрутом. Обрежьте фото и закройте имена, номера документов, QR-коды и платёжные данные. ${data.demo ? "В деморежиме используйте вымышленный пример." : ""}</p>
      <form id="ops-upload"><label>Один файл JPEG или PNG до 4 МБ и 8 Мп<input name="ticket" type="file" accept="image/jpeg,image/png" required></label>
      <label class="check"><input type="checkbox" required> Передаю снимок сотрудникам для проверки. Доступ закрывается после проверки, отмены или через 7 суток.</label>
      ${errorBlock}<button type="submit" class="primary">Передать талон</button></form>`,
    );
    submit("#ops-upload", async (v) => {
      if (!v.ticket.size || v.ticket.size > 4194304)
        throw Error("Проверьте размер снимка.");
      const response = await fetch("/api/orders/" + code + "/attachment", {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream", "X-Mango": "1" },
        body: v.ticket,
      });
      if (!response.ok) throw Error((await response.json()).detail);
      dlg.close();
      await account();
      toast("Талон отправлен на проверку");
    });
  },
});
