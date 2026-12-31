"use strict";
// Client-initiated handoff. Build new objects exclusively from selected fields.
const travelBudget = (() => {
  const limits = 'type="number" min="0" max="10000000" step="1"';
  const check = (key, label, checked = false) =>
    `<label class="check"><input name="${key}" type="checkbox" ${checked ? "checked" : ""}>${esc(label)}</label>`;
  function download(obj) {
    const a = document.createElement("a");
    a.download = "mango-travel-" + obj.kind + ".json";
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(obj)], { type: "application/json" }),
    );
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  function show(title, fields, build) {
    modal(
      title,
      `<form id="trip-export">
      <p>Учебная сверка. Файл останется на вашем устройстве. Откройте его в Mango Bank → Финансы → Импорт из Travel. Заявка и платежи не изменятся.</p>
      ${fields}
      <p><strong>Все поля файла</strong></p>
      <output aria-live="polite"></output>
      <small>Маршрут, номер заявки, имена и контакты в файл не попадают. Проверьте суммы перед передачей.</small>
      <p role="alert"></p><button type="submit" class="primary">Скачать JSON для Mango Bank</button>
    </form>`,
    );
    const form = $("#trip-export"),
      output = form.querySelector("output");
    const pack = (v) => ({ format: "MangoTravel/1", ...build(v) });
    const preview = () => {
      const info = pack(Object.fromEntries(new FormData(form)));
      output.replaceChildren(
        ...Object.entries(info).map(([k, v]) => {
          const row = document.createElement("div");
          row.textContent =
            k + " · " + (typeof v === "object" ? JSON.stringify(v) : v);
          return row;
        }),
      );
    };
    form.oninput = preview;
    preview();
    submit("#trip-export", async (v) => {
      const obj = pack(v);
      if (!Object.values(obj).some((n) => Number.isSafeInteger(n) && n > 0))
        throw Error("Выберите хотя бы одну сумму.");
      download(obj);
    });
  }
  actions.tripBudget = (b) => {
    const o = orders.find((v) => v.code === b.dataset.id);
    if (!o) return;
    show(
      "Смета для Mango Bank",
      check("tour", "Тур после корректировок · " + money(o.net), true) +
        check("date", "Дата выезда · " + o.start + " для плана накоплений") +
        "<p>Необязательно. Укажите дополнительные расходы в целых единицах, без сумм, уже включённых в тур. Пустые поля исключаются.</p>" +
        input("Обязательные местные сборы, ₽", "fee", "", limits) +
        input("Расходы на месте, EUR", "EUR", "", limits) +
        input("Расходы на месте, USD", "USD", "", limits),
      (v) => {
        const obj = { kind: "budget" };
        if (v.tour && o.net > 0) obj.RUB = o.net;
        if (v.date) obj.start = o.start;
        for (const key of ["fee", "EUR", "USD"])
          if (+v[key] > 0) obj[key] = +v[key];
        return obj;
      },
    );
  };
  actions.replyPrice = async (b) => {
    const o = orders.find((x) => x.code === b.dataset.id);
    await api("orders/" + o.code + "/price", {
      version: o.version,
      offer: o.price_offer.id,
      choice: b.dataset.choice,
    });
    await account();
  };
  actions.tripCompany = (b) => {
    const company = Number(b.dataset.sum);
    show(
      "Командировка · учебный авансовый отчёт",
      check(
        "business",
        "Только одобренная сумма компании · " + money(company),
      ) +
        "<p>Или укажите только рабочие услуги в пределах согласованного. Личные улучшения и доплаты исключены.</p>" +
        [
          ["hotel", "Гостиница"],
          ["transport", "Проезд"],
          ["expo", "Деловые мероприятия"],
        ]
          .map(
            ([key, label]) =>
              check("pick" + key, label) + input("Сумма, ₽", key, "", limits),
          )
          .join(""),
      (v) => {
        const parts = Object.fromEntries(
          ["hotel", "transport", "expo"]
            .filter((k) => v["pick" + k])
            .map((k) => [k, +v[k]]),
        );
        const values = Object.values(parts),
          sum = values.reduce((a, x) => a + x, 0);
        if (values.length)
          return !v.business &&
            sum <= company &&
            values.every((n) => Number.isSafeInteger(n) && n > 0)
            ? { kind: "business", company: sum, services: parts }
            : {
                kind: "business",
                issue:
                  "Выберите либо всю долю, либо только услуги с положительной суммой в пределах доли",
              };
        return v.business
          ? { kind: "business", company }
          : { kind: "business" };
      },
    );
  };
  actions.tripRefund = (b) => {
    const refund = Number(b.dataset.sum),
      doc = Number(b.dataset.doc),
      parts = JSON.parse(b.dataset.parts || "[]");
    show(
      "Сверка отменённой услуги",
      check("include", "Корректировка № " + doc + " · " + money(refund)) +
        (parts.length
          ? check(
              "parts",
              "Приложить суммы и номера учебных возвратов · " +
                money(parts.reduce((n, p) => p.amount + n, 0)),
            )
          : "") +
        "<p>Сопоставьте документ с суммой, которую уже получили. Корректировка сама по себе не подтверждает возврат.</p>",
      (v) =>
        v.include
          ? {
              kind: "refund",
              doc,
              refund,
              ...(v.parts && parts.length ? { parts } : {}),
            }
          : { kind: "refund" },
    );
  };
  actions.tripCover = (b) => {
    const proposed = b.dataset.day;
    showCover(proposed);
  };
  function showCover(proposed) {
    modal(
      "Mango Compare · сверка покрытия",
      `<form id="trip-cover">
      <p>Новое время вылета по местной дате ${esc(proposed)}. Если это обратный рейс, укажите день прибытия с учётом ночных пересадок и срок покрытия включительно.</p>
      ${input("Прибытие домой", "arrival", proposed, 'required type="date"')}
      ${input("Покрытие действует до", "until", "", 'required type="date"')}
      <button class="primary" type="submit">Сравнить даты</button><p role="alert"></p>
      <output aria-live="polite"></output>
      <small>Проверяется только календарная дата. Сверьте время, часовой пояс и условия у страховщика. Полис не изменяется.</small>
    </form>`,
    );
    const out = $("#trip-cover output");
    $("#trip-cover").oninput = () => (out.textContent = "");
    submit("#trip-cover", async (v) => {
      const delta =
        ($("#trip-cover [name=arrival]").valueAsNumber -
          $("#trip-cover [name=until]").valueAsNumber) /
        86400000;
      out.textContent =
        delta > 0
          ? "Прибытие позже окончания покрытия на " +
            delta +
            " дн. Перепроверьте продление в Mango Compare."
          : "Дата прибытия не позже указанной даты окончания покрытия.";
    });
  }
  return {
    link: (o) =>
      o.state !== "cancelled"
        ? `<button class="soft" data-a="tripBudget" data-id="${esc(o.code)}">Смета для Mango Bank</button>`
        : "",
    documents: (o) =>
      (o.allocation?.approved_company
        ? `<button type="button" class="soft" data-a="tripCompany" data-sum="${o.allocation.company}">Доля компании для Bank</button>`
        : "") +
      o.documents
        .filter((d) => d.kind === "adjust" && d.amount < 0)
        .map(
          (d) =>
            `<button type="button" class="soft" data-a="tripRefund" data-parts="${esc(JSON.stringify(d.parts || []))}" data-sum="${-d.amount}" data-doc="${d.id}">Сверить возврат № ${d.id} в Bank</button>`,
        )
        .join(""),
    coverage: (f) =>
      ["proposed", "accepted"].includes(f.status)
        ? `<p>Если это обратный рейс, перепроверьте срок страховки.</p><button type="button" class="soft" data-a="tripCover" data-day="${esc(f.proposed.slice(0, 10))}">Сравнить даты в Mango Compare</button>`
        : "",
  };
})();
