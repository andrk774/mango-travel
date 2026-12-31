// Staff-only diagnostics. No order codes, payment IDs or contact fields.
async function travelMetrics() {
  const root = $("#desk");
  const tableOf = (headers, rows, missing = "Пока нет данных") =>
    rows.length
      ? `<div class="mtm-table"><table><thead><tr>${headers.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}</tr></thead>
       <tbody>${rows.map((row) => `<tr>${row.map((v, i) => `<td data-label="${esc(headers[i])}">${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
      : `<p class="mtm-zero">${esc(missing)}</p>`;
  const heading = (title, note) => `<h3>${esc(title)}</h3><p>${esc(note)}</p>`;
  const tile = (label, amount) =>
    `<div><small>${esc(label)}</small><strong>${esc(amount)}</strong></div>`;
  const src = (s) =>
    ({
      direct: "Без метки",
      email: "Почта",
      telegram: "Telegram",
      social: "Соцсети",
      search: "Поиск",
      agency: "Агентство",
      other: "Другое",
      unattributed: "Нет данных об источнике",
    })[s] || "Акция № " + s;
  const delta = (n) => (n > 0 ? "+" : "") + money(n);
  const monthLabel = (v) =>
    v === "any"
      ? "Любой"
      : day(v + "-01").toLocaleDateString("ru-RU", {
          month: "long",
          year: "numeric",
        });
  const budget = {
    any: "Любой",
    low: "До 50 тыс.",
    mid: "Свыше 50 до 100 тыс.",
    high: "Свыше 100 до 200 тыс.",
    premium: "Свыше 200 тыс.",
  };

  function visits(report) {
    const q = report.quotes;
    const funnel = [
      ["Запрос", q.requested],
      ["Ответ с ценами", q.received],
      ["Просмотр", q.seen],
      ["Выбор", q.chosen],
      ["Заявка со страховкой", q.completed],
    ];
    const badges = report.badges;
    return `<div class="mtm-cols">
    <section class="mtm-card">${heading("Выбор страховки", "Только после согласия. Единица подсчёта — запрос расчёта. Потери показаны относительно предыдущего шага.")}
      ${funnel
        .map(
          ([label, num], i) => `<div class="mtm-band">
        <span>${label}</span><b>${num}</b>
        <small>${i ? "Потери " + (funnel[i - 1][1] - num) : "Начало"}</small>
        <progress max="${q.requested || 1}" value="${num}" aria-label="${label}"></progress></div>`,
        )
        .join("")}
        ${q.saved > q.completed ? `<p>Ещё ${q.saved - q.completed} сохранено без отметки о выборе в браузере.</p>` : ""}
        <small>Неполная передача событий браузером может занижать показатели. Один заказ учитывается один раз.</small>
    </section>
    <section class="mtm-card">${heading("Изменение цены", "Одна вкладка и один тур учитываются один раз. Сравниваем показы новой суммы в карточке тура с подтверждением изменения в заявке.")}
     <div class="mtm-tiles"><div><small>Видели новую цену</small><strong>${badges.seen}</strong></div>${tile("Подтвердили в заявке", badges.booked)}</div>
     ${heading("Спрос без доступных туров", "До 100 самых частых комбинаций. Один набор диапазонов за вкладку. Текст поиска не хранится.")}
     <div class="mtm-scroll">${tableOf(
       ["Месяц", "Бюджет, ₽/чел.", "Группа", "Вкладки"],
       report.searches.map((r) => [
         monthLabel(r.month),
         budget[r.budget],
         r.party,
         r.n,
       ]),
       "Нет групповых поисков без результатов",
     )}</div>
     <h3>По датам с согласия посетителя</h3><p>Нехватка семейных номеров учитывается, когда все подходящие предложения исключены только из-за проверенных ограничений размещения. Пропуски данных не считаются отказами.</p>
     <div class="mtm-scroll">${tableOf(["Дата","Группа","Дети","Запросы","Не хватает номеров"],(report.dates||[]).map(r=>[r.departure,r.people,r.children,r.n,r.shortage]),"Нет согласованных запросов")}</div>
    </section></div>
    <section class="mtm-card">${heading("Где прерывается оформление", "Единица подсчёта — открытая форма заявки. В число форм без ответа входят и те, которые туристы ещё заполняют. Нажатие кнопки отказа учитывается отдельно от выхода через крестик или Esc.")}
     ${tableOf(
       [
         "Цена",
         "Открыто",
         "Заявки",
         "Явный отказ",
         "Согласились, без заявки",
         "Без ответа",
         "Итого без заявки",
       ],
       report.prices.map((r) => [
         r.changed ? "Изменилась" : "Без изменения",
         r.started,
         r.booked,
         r.changed ? r.declined : "—",
         r.changed ? r.agreed : "—",
         r.changed ? r.unanswered : "—",
         r.started - r.booked,
       ]),
     )}
    </section>
    <section class="mtm-card">${heading("Календарь и список", "Наблюдение — одна вкладка и один тур. При смене вида сохраняется исходная группа. Каждое событие считается один раз, разные ошибки могут произойти в одной вкладке. Выходом считается закрытие формы без отправки и без явного отказа от цены.")}
     ${tableOf(
       [
         "Исходный вид",
         "Открытия",
         "Нет такой даты",
         "Мало мест",
         "Добровольный выход",
       ],
       report.variants.map((r) => [
         r.variant === "list" ? "Список" : "Календарь",
         r.opened,
         r.invalid_date,
         r.capacity,
         r.exits,
       ]),
     )}
    </section>`;
  }

  function forecast(d) {
    const ready = d.rows.filter((r) => r.weeks);
    return `<section class="mtm-card">${heading("Спрос с " + dateLabel(d.week, true), "Прогноз числа заявок на неделю по направлениям. Для каждой прошедшей недели обе модели использовали только более ранние данные. Средняя абсолютная ошибка измеряется в заявках. Меньше — точнее.")}
      ${tableOf(
        [
          "Направление",
          "Недель проверки",
          "Модель",
          "Ошибка среднего",
          "Ошибка модели",
          "Среднее за 28 дней",
          "Прогноз модели",
        ],
        ready.map((r) => [
          r.route,
          r.weeks,
          r.seasonal ? "Год назад" : "Тренд",
          ...r.mae.map((x) => x.toLocaleString("ru-RU")),
          ...r.next,
        ]),
        "Недостаточно истории для проверки прогноза.",
      )}
      <p>Базовый прогноз равен четверти числа заявок за предыдущие 28 дней с округлением. Модель «Тренд» учитывает изменение между двумя двухнедельными периодами. После 53 полных недель для сравнения используется число заявок 52 недели назад.</p>
      <small>Проверка охватывает до 12 завершённых недель. Все даты расчёта в UTC. Первая неделя каждого направления исключена из-за возможной неполноты данных.</small>
      ${
        d.rows.length > ready.length
          ? `<details><summary>Менее пяти полных недель истории · ${d.rows.length - ready.length}</summary>${d.rows
              .filter((r) => !r.weeks)
              .map((r) => `<p>${esc(r.route)}</p>`)
              .join("")}</details>`
          : ""
      }
    </section>`;
  }

  function ledger(f) {
    const p = f.plan;
    return `<section class="mtm-card"><form id="mtm-period" class="mtm-form">
      ${input("Месяц создания заявок", "month", f.month, 'type="month" min="2000-01" max="2099-12" required pattern="20[0-9]{2}-(0[1-9]|1[0-2])"')}
      <button type="submit" class="soft">Показать месяц</button>${errorBlock}</form>
      ${heading("Выручка за " + monthLabel(f.month), "Учтены оплаченные заявки по месяцу создания в UTC, с возвратами на сегодня. Один заказ — одна оплата. Стоимость учебной страховки сюда не входит.")}
      <div class="mtm-tiles">${tile("Оплаченные поездки", f.count)}${tile("Оплаты", money(f.gross))}${tile("Возвращено", money(f.refunds))}${tile("После возвратов", money(f.net))}</div></section>
      <section class="mtm-card">${heading("План и факт", "План на тот же месяц. Отклонение по сумме учитывает фактическое число поездок. Вклад возвратов положителен, когда вернули меньше запланированного.")}
      <form id="mtm-plan" class="mtm-form">
      ${input("Число поездок", "trips", p?.trips ?? "", 'type="number" min="0" max="1000000" required')}
      ${input("Средняя оплата, ₽", "average", p?.average ?? "", 'type="number" min="0" max="120000000" required')}
      ${input("Возвраты, ₽", "refunds", p?.refunds ?? 0, 'type="number" min="0" max="120000000000000" required')}
      <button type="submit" class="primary">Сохранить план</button>${errorBlock}</form>
      ${
        p
          ? `<div class="mtm-tiles">${tile("План после возвратов", money(f.target))}${tile("Выполнение", f.target ? ((100 * f.net) / f.target).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + " %" : "Нет базы")}${tile("Отклонение", delta(f.net - f.target))}</div>
      ${tableOf(
        ["Фактор", "Вклад в отклонение"],
        [
          ["Количество поездок", delta(f.effects.volume)],
          ["Средняя оплата", delta(f.effects.average)],
          ["Возвраты", delta(f.effects.refunds)],
        ],
      )}`
          : "<p>За этот месяц ещё нет плана.</p>"
      }</section>
      <section class="mtm-card">${heading("Сверка по источникам", "Раскройте строку, чтобы проверить суммы. Для выручки используется итог возвратов из заявки. В журнале перечислены отдельные успешные возвраты. Названия источников зависят от данных, переданных браузером.")}
      ${
        Object.entries(f.sources)
          .map(
            ([
              key,
              r,
            ]) => `<details><summary>${esc(src(key))} · ${r.payments.length} · ${money(r.gross - r.returned)}</summary>
        ${tableOf(
          [
            "№",
            "Оплата",
            "Журнал возвратов, ₽",
            "Возвращено",
            "Остаток",
            "Сверка",
          ],
          r.payments.map((v, i) => [
            i + 1,
            money(v.amount),
            v.refunds.map((x) => x.toLocaleString("ru-RU")).join(" + ") || "—",
            money(v.refunded),
            money(v.amount - v.refunded),
            v.refunds.reduce((a, b) => a + b, 0) === v.refunded
              ? "Сходится"
              : "Расхождение",
          ]),
        )}
        </details>`,
          )
          .join("") || "<p>Нет оплаченных заявок за месяц.</p>"
      }</section>`;
  }
  root.innerHTML = '<p role="status">Собираем отчёт…</p>';
  let report;
  try {
    report = await api("admin/compare-metrics");
  } catch (e) {
    if (root.isConnected && tab === "metrics") {
      root.innerHTML = `<p role="alert">${esc(e.message)}</p><button data-a="reload" class="soft">Обновить</button>`;
    }
    return;
  }
  if (!root.isConnected || tab !== "metrics") return;
  root.innerHTML = `<div class="mtm">
    <div class="mtm-title"><div><h2>Спрос и доход</h2><p id="mtm-context"></p></div>
    <div class="mtm-switch">${["Путь к заявке", "Выручка и план", "Прогноз спроса"].map((t, i) => `<button class="chip" type="button" data-metric="${i}">${t}</button>`).join("")}</div></div>
    <div id="mtm-body"></div></div>`;
  const box = root.querySelector("#mtm-body");
  const context = root.querySelector("#mtm-context");
  function show(index) {
    root
      .querySelectorAll("[data-metric]")
      .forEach((b, i) => b.setAttribute("aria-pressed", i === index));
    context.textContent = [
      "Вкладки с активностью и запросы за 90 дней",
      "По оплаченным заявкам за выбранный месяц",
      "Сравнение на завершённых неделях",
    ][index];
    box.innerHTML =
      index === 0
        ? visits(report)
        : index === 1
          ? ledger(report.finance)
          : forecast(report.demand);
    if (index === 1) {
      const month = report.finance.month;
      const revision = report.finance.plan?.revision || 0;
      submit("#mtm-period", async ({ month }, form) => {
        const next = await api(
          "admin/compare-metrics?month=" + encodeURIComponent(month),
        );
        if (!form.isConnected) return;
        Object.assign(report, next);
        show(1);
      });
      submit("#mtm-plan", async (v, form) => {
        if ($("#mtm-period").elements.month.value !== month)
          throw Error(
            "Сначала нажмите «Показать месяц» и проверьте план за выбранный период.",
          );
        const trips = Number(v.trips),
          average = Number(v.average),
          refunds = Number(v.refunds);
        if ((trips && !average) || refunds > trips * average)
          throw Error("Проверьте среднюю оплату и сумму возвратов.");
        const next = await api("admin/compare-plan", {
          month,
          revision,
          trips,
          average,
          refunds,
        });
        if (!form.isConnected) return;
        report.finance = next;
        show(1);
        toast("План сохранён");
      });
    }
  }
  root
    .querySelectorAll("[data-metric]")
    .forEach((b, i) => (b.onclick = () => show(i)));
  show(0);
}
