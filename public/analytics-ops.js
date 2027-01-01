"use strict";

const cancellationRules = {
  unknown: "Условия не отмечены",
  flexible: "Гибкие",
  limited: "Частичный возврат",
  strict: "Строгие",
};

const checkSeconds = (seconds) => {
  if (seconds === null) return "—";
  if (seconds < 60) return seconds + " с";
  if (seconds < 3600) return Math.floor(seconds / 60) + " мин";
  const hours = Math.floor(seconds / 3600);
  return hours < 24
    ? hours + " ч"
    : Math.floor(hours / 24) + " д " + (hours % 24) + " ч";
};

function queueSection(review) {
  const reasons = {
    amount: "Итог отличается от суммы проведённых возвратов",
    unpaid: "Не найдена подтверждённая оплата",
    unverified: "Платёжный сервис не подтвердил возврат",
    late_payment: "Оплата поступила без подтверждённой брони. Сверьте платёж и возврат.",
    balance: "После отмены остался невозвращённый платёж",
    pending: "Нужно проверить учебный полис",
  };
  const summary = review.stats
    .map(
      (s) => `<div class="verify-kpi">
    <small>${s.kind === "refund" ? "Возвраты" : "Полисы"} · закрыто ${s.closed}</small>
    <b>${checkSeconds(s.median)} <span>медиана</span></b>
    <small>90-й процентиль · ${checkSeconds(s.p90)}</small>
    <small>Открыты снова · ${s.decided ? Math.round((s.reopened * 100) / s.decided) + "% (" + s.reopened + " из " + s.decided + ")" : "нет закрытых"}</small>
  </div>`,
    )
    .join("");
  const waiting = review.pending
    .map(
      (r) => `<div class="verify-row">
    <div><button class="text" data-a="order" data-id="${esc(r.code)}">${esc(r.code)}</button>
    <b>${reasons[r.reason]}</b>
    <small>Ожидание · ${checkSeconds(r.age)}${r.reopened ? " · повторно" : ""}</small></div>
    ${r.decided ? "<small>Передано на сверку</small>" : `<button class="soft" data-a="escalateReview" data-id="${r.id}" data-revision="${r.revision}">Передать на сверку</button>`}
  </div>`,
    )
    .join("");
  return `<section class="box" id="review-queue">
    <h2>Ручная сверка · ${review.pending.length}</h2>
    <div class="verify-kpis">${summary}</div>
    <p>Время до первого решения по закрытым случаям. Доля повторных открытий считается среди всех хотя бы раз закрытых случаев.</p>
    <p>Нажмите на номер заявки для проверки. Передача на сверку фиксирует решение в журнале без списаний и блокировки. После устранения расхождения случай закроется сам.</p>
    ${waiting || "<small>Текущих расхождений и ожидающих полисов нет.</small>"}
    ${review.issued.length ? `<details><summary>Проверенные полисы · ${review.issued.length}</summary>${review.issued.map((p) => `<div class="verify-row"><b>${esc(p.code)}</b><button class="soft" data-a="repeatPolicy" data-id="${p.id}" data-revision="${p.revision}">Перепроверить</button></div>`).join("")}</details>` : ""}
    <button class="text" data-a="tab" data-id="agency">К проверке полисов и поставщиков</button>
  </section>`;
}

function projectionSection(r) {
  return `<section class="box">
    <h2>Ожидаемые возвраты</h2>
    <p>По подтверждённым оплаченным поездкам. Учитываются сроки до выезда и условия отмены в момент заявки.</p>
    ${
      r.refunds
        .map(
          (b) => `<div class="verify-row">
      <div><b>${cancellationRules[b.rule]} · ${b.band} дн.</b>
      <small>Броней · ${b.orders} на ${money(b.total)}. В истории · ${b.n}.</small></div>
      <strong>${b.low === null ? "Нет оценки" : money(b.low) + " – " + money(b.high)}</strong>
    </div>`,
        )
        .join("") || "<small>Нет предстоящих оплаченных поездок.</small>"
    }
    <details><summary>Как читать диапазон</summary>
      <p>Нужны известные условия и хотя бы ${r.minimum} прошлых броней. Берём 10-й и 90-й процентили доли будущих возвратов в сопоставимой группе и умножаем на текущий остаток. Это сценарий для планирования. Он не определяет сумму к выплате.</p>
    </details>
  </section>`;
}

function marginSection() {
  const choices = desk.tours.filter(
    (t) => t.active && !t.expired && Object.values(t.slots).some((n) => n > 0),
  );
  return `<section class="box">
    <h2>Маржа свободных мест</h2>
    <p>Сколько останется при продаже всех доступных мест по текущим ценам за вычетом закупки. Для расчёта в рублях укажите оба курса равными 1.</p>
    ${
      choices.length
        ? `<form id="margin-test">
      ${field("Тур", '<select name="tour_id">' + choices.map((t) => option(t.id, t.title, "")).join("") + "</select>")}
      <div class="verify-inputs">
      ${input("Закупка за место в валюте", "unit", "", 'type="number" required min=".01" max="10000000" step=".01"')}
      ${input("Изменение закупки, %", "change", "0", 'type="number" required min="-100" max="500" step=".01"')}
      ${input("Текущий курс, ₽", "base_fx", "1", 'type="number" required min=".0001" max="1000" step=".0001"')}
      ${input("Новый курс, ₽", "next_fx", "1", 'type="number" required min=".0001" max="1000" step=".0001"')}
      </div>
      ${errorBlock}<button type="submit" class="primary">Рассчитать сценарий</button>
      <div role="status" id="margin-summary"></div>
    </form>`
        : "<small>Свободных мест пока нет.</small>"
    }
  </section>`;
}

async function operationalChecks() {
  const container = $("#desk");
  const r = await api("admin/checks");
  if (!container.isConnected || tab !== "checks") return;
  const passed = r.checks.cases.filter((c) => c.passed).length;
  container.innerHTML = `<div class="verify-grid">
    <div>${queueSection(r.review)}${projectionSection(r)}</div>
    <div>${marginSection()}
    <section class="box"><h2>Проверка ответов помощника</h2>
      <p>Пройдено ${passed} из ${r.checks.cases.length}. Синтетические ответы по фиксированному каталогу ${esc(r.checks.version)}. Проверяется фильтр ответов без вызова внешней модели.</p>
      ${r.checks.cases.map((c) => `<div class="verify-row"><span>${esc(c.label)}</span><strong>${c.passed ? "Пройдено" : "Ошибка"}</strong></div>`).join("")}
      <small>Проверка набора · ${r.checks.elapsed_ms} мс</small>
      <button class="text" data-a="reload">Проверить заново</button>
    </section></div>
  </div>`;
  if ($("#margin-test")) {
    const summary = $("#margin-summary");
    const form = $("#margin-test");
    let revision = 0;
    form.oninput = () => {
      revision++;
      summary.replaceChildren();
    };
    submit("#margin-test", async (v) => {
      const token = revision;
      const tour = desk.tours.find((t) => t.id === +v.tour_id);
      const r = await api("admin/checks/margin", {
        ...v,
        tour_id: tour.id,
        version: tour.version,
      });
      if (token !== revision) return;
      summary.innerHTML = `<div class="verify-kpi"><small>Свободно мест · ${r.seats}. Потенциальная выручка · ${money(r.sales)}</small>
        <b>${money(r.base)} → ${money(r.scenario)}</b>
        <small>Изменение маржи · ${money(r.delta)}. Цены и брони сохранены без изменений.</small></div>`;
    });
  }
}

actions.repeatPolicy = async (b) => {
  if (
    !confirm(
      "Вернуть учебный полис на проверку? В кабинете снова появится ожидание подтверждения.",
    )
  )
    return;
  await api("admin/checks/" + b.dataset.id + "/reopen", {
    revision: +b.dataset.revision,
  });
  await office();
  toast("Проверка полиса открыта повторно");
};

actions.escalateReview = async (b) => {
  await api("admin/checks/" + b.dataset.id + "/decision", {
    revision: +b.dataset.revision,
  });
  await office();
  toast("Случай передан на сверку");
};

async function inspectFeed(value) {
  const r = await api("admin/feed/preview", value);
  if (tab !== "ops") return;
  const price = (item) =>
    item ? money(item.price) + " · мест " + item.capacity : "нет заезда";
  modal(
    "Проверка прайса",
    `<div id="feed-review">
    <p>Совпало кодов · ${r.matched}. Ошибки · ${r.bad}. Пропусков · ${r.ignored}. Изменения по датам · ${r.changed}.</p>
    ${r.partial?"<p>Частичный прайс. Другие коды не проверяются. Даты перечисленных туров заменятся целиком.</p>":""}
    ${r.remap.map(f=>`<label>Привязать ${esc(f.key)} на этот импорт<select data-remap="${f.row}"><option value="">Пропустить</option>${desk.tours.filter(t=>t.feed_key&&!value.offers.some(v=>v.key===t.feed_key)).map(t=>`<option value="${esc(t.feed_key)}">${esc(t.title)} · ${esc(t.feed_key)}</option>`).join("")}</select></label>`).join("")}
    ${r.remap.length?'<button type="button" class="soft" id="feed-remap">Пересчитать привязки</button>':""}
    ${r.changed?'<button type="button" class="soft" id="feed-export">Все отличия JSON</button>':""}
    ${r.alarms.length?`<p class="mt-late">Падение цены в десять раз за час. Проверьте все строки до подтверждения.</p><details><summary>Аномальные тарифы · ${r.alarms.length}</summary>${r.alarms.map(x=>"<p>"+esc(x.key)+" · "+esc(x.day)+"</p>").join("")}</details>`:""}
    ${r.faults.map((f) => `<p class="mt-late">Строка ${f.row} — ${esc(f.reason)}</p>${f.example?"<code>"+esc(JSON.stringify(f.example))+"</code>":""}`).join("")}
    ${r.missing.length ? '<p class="mt-late">Пропущены ранее загруженные направления — ' + r.missing.map(esc).join(", ") + ". До истечения срока останутся прежние цены.</p>" : ""}
    ${r.changes
      .map(
        (c) => `<div class="verify-row"><b>${esc(c.key)} · ${esc(c.day)}</b>
      <span>${price(c.before)} → ${price(c.after)}</span></div>`,
      )
      .join("")}
    ${r.changed > r.changes.length ? "<small>Показаны первые 250 изменений.</small>" : ""}
    ${r.token ? `<form id="feed-commit">${r.alarms.length?'<label class="check"><input type="checkbox" name="approve" required>Сверил падение цен с поставщиком</label>':""}${errorBlock}<button type="submit" class="primary">Применить прайс</button></form>` : "<p>Импорт недоступен. Проверьте коды и исправьте ошибки.</p>"}
  </div>`,
    true,
  );
  const remap=$("#feed-remap"), download=$("#feed-export");
  if(remap) remap.onclick=async()=>{
    const copy=structuredClone(value);
    for(const item of document.querySelectorAll("#feed-review [data-remap]"))
      if(item.value)copy.offers[Number(item.dataset.remap)-1].key=item.value;
    try{await inspectFeed(copy)}catch(err){toast(err.message)}
  };
  if(download)download.onclick=async()=>{
    download.disabled=true;
    try {
      const full=await api("admin/feed/preview?full=true",value);
      if (full.token!==r.token||full.changed!==r.changed) throw Error("Каталог изменился. Проверьте прайс заново.");
      const a=document.createElement("a");
      a.href=URL.createObjectURL(new Blob([JSON.stringify(full.changes)],{type:"application/json"}));
      a.download="travel-price-changes.json";a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    }catch(err){toast(err.message)}finally{download.disabled=false}
  }
  if (r.token)
    submit("#feed-commit", async (v) => {
      const form = $("#feed-commit");
      const result = await api("admin/feed?revision=" + r.token + (v.approve?"&approve=true":""), value);
      if (form.isConnected) dlg.close();
      await office();
      toast("Изменено туров · " + result.changed);
    });
}

function bindRouteAssistant() {
  const form = $("#ask");
  const fallback = $("#fallback-match");
  const search = $("#match");
  const answer = $("#answer");
  fallback.onclick = () => {
    search.requestSubmit();
    $("#shortlist").scrollIntoView({ block: "nearest" });
  };
  submit("#ask", async (v) => {
    const options = Object.fromEntries(new FormData(search));
    const started = performance.now();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    const elapsed = () =>
      ((performance.now() - started) / 1000).toFixed(1).replace(".", ",") +
      " с";
    answer.textContent = "Подбираем маршруты…";
    fallback.hidden = true;
    try {
      const reply = await api(
        "assistant",
        {
          query: v.query,
          category: options.category,
          start: options.start,
          people: +options.people,
          min_nights: +options.min_nights || 1,
          budget: +options.budget || 0,
        },
        controller.signal,
      );
      answer.textContent = reply.text + "\n\nВремя ответа · " + elapsed();
    } catch (err) {
      const msg =
        err.name === "AbortError"
          ? "Истекло время ожидания."
          : "Помощник не вернул проверенный маршрут.";
      answer.textContent =
        msg + " " + elapsed() + " Параметры поиска сохранены.";
      fallback.hidden = false;
    } finally {
      clearTimeout(timer);
    }
  });
}
