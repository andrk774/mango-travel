"use strict";

window.renderSupplierSafety = async function renderSupplierSafety(root) {
  const {
    staff,
    orders,
    partners = [],
    hotels = [],
    demo,
  } = await api("suppliers");
  const partnerByKey = new Map(partners.map((p) => [p.partner, p]));
  const forms = [];
  const stamp = (t) => new Date(t * 1000).toLocaleString("ru-RU");
  const text = (label, name, value = "", attrs = "") =>
    `<label>${label}<input name="${name}" value="${esc(value)}" required ${attrs}></label>`;
  const number = (label, name, value = "", min = 1, max = 120000000) =>
    text(label, name, value, `type="number" min="${min}" max="${max}"`);
  const form = (
    action,
    fields,
    label,
    initial = {},
    done = "Данные обновлены",
    style = "primary",
  ) => {
    const i = forms.push({ action, initial, done }) - 1;
    return `<form data-supplier="${i}" data-operation="${esc(action.split("/").pop())}">${fields}
      <button type="submit" class="${style}">${label}</button><div role="alert"></div></form>`;
  };
  const panel = (title, body, expanded = false) =>
    `<details ${expanded ? "open" : ""}><summary>${esc(title)}</summary>${body}</details>`;
  const admin = "admin/suppliers/";
  function followUp(p){
    const q=p.quality, c=q.comparison;
    const post=(action,body,label,fields={})=>form(admin+"follow-up",body,label,{supplier:p.supplier,action,...fields});
    return panel("План проверки · осталось "+q.open,
      "<p>Дежурный · "+esc(p.passport.contact)+" · "+(q.contact_at?stamp(q.contact_at):"Связь не проверялась")+"</p>"+
      post("ping","","Связь состоялась")+
      post("trial",number("Пробный лимит активных заявок · 0 снимает ограничение","amount",q.trial,0,10000),"Сохранить решение")+
      q.tasks.map(t=>"<p>"+esc(t.due)+" · "+esc(t.title)+"</p>"+(t.done?"Закрыто · "+stamp(t.done):post("done","","Отметить выполнение",{amount:t.id}))).join("")+
      post("task",text("Действие","title","","maxlength=120")+text("Проверить до","day","","type=date"),"Добавить задачу")+
      post("transfer",text("Прежний поставщик","title","","maxlength=120")+text("Дата передачи","day","","type=date"),"Сравнить одинаковые услуги")+
      (c?"<p>"+esc(c.from)+" → "+esc(p.supplier)+" · с "+esc(c.start)+" · по "+c.days+" дн.</p>"+
      (c.details.map(d=>panel(d.service+" · "+d.before+"% → "+d.after+"%",d.records.map(r=>"<p>"+esc(r.date)+" · "+(r.kind==="complete"?"оказано":"срыв")+"</p>").join(""))).join("")||"Нет общих услуг"):""));
  }
  const supplierCard = (p) => {
    const { supplier, passport: v, contract: k } = p;
    const agreement = { supplier, revision: k?.revision || 0 };
    const current = { supplier, revision: v?.revision || 0 };
    return `<article class="hub-card">
      <h3>${esc(supplier)}</h3>${v ? followUp(p) : ""}
      ${v ? panel("Исполнение по журналу сотрудника",
         "<p>Оказано · "+p.quality.delivered+" · срывов поставщика · "+p.quality.missed+
         " · "+(p.quality.rating==null?"вне рейтинга":p.quality.rating+"% исполнения")+
         (p.quality.p90==null?"":" · 90% ответов до "+p.quality.p90+" мин")+"</p>"+
         p.quality.events.map(e=>"<p>"+esc(e.departure)+" · "+esc(e.service)+" · "+({complete:"оказано",supplier:"срыв",customer:"отмена туристом"})[e.kind]+" · "+e.minutes+" мин</p>").join("")+
         form(admin+"outcome",text("Уникальный код рейса или услуги","service","","maxlength=80")+
           text("Дата оказания","departure","","type=date")+
           '<label>Итог<select name="kind"><option value="complete">Оказано</option><option value="supplier">Отказ поставщика</option><option value="customer">Отмена туристом</option></select></label>'+
           number("Минут до ответа","minutes",2,0,525600),"Зафиксировать итог",{supplier})) : ""}
      <p>${v?.checked ? "Проверка отмены пройдена" : "Доступен только поиск"}</p>
      ${v ? `<p class="hub-muted">Паспорт № ${v.revision} · ${esc(v.email)} / ${esc(v.contact)}<br>Авансы ${money(p.reserved)} из ${money(v.ceiling)}</p>` : ""}
      ${panel(
        v ? "Изменить паспорт" : "Создать паспорт",
        form(
          admin + "passport",
          text("Версия бронирования", "booking", v?.booking, "maxlength=40") +
            text(
              "Версия отмены",
              "cancellation",
              v?.cancellation,
              "maxlength=40",
            ) +
            text("Версия возврата", "refund", v?.refund, "maxlength=40") +
            text(
              "Ответственный у поставщика",
              "contact",
              v?.contact,
              "minlength=2 maxlength=100",
            ) +
            number(
              "Лимит авансов, ₽",
              "ceiling",
              v?.ceiling ?? 0,
              0,
              1000000000,
            ) +
            "<small>Вы будете ответственным со стороны агентства. После сохранения нужна новая проверка отмены.</small>",
          "Сохранить паспорт",
          current,
        ),
        !v,
      )}
      ${
        v && !v.checked
          ? form(
              admin + "check",
              demo
                ? ""
                : text(
                    "Номер протокола внешнего теста",
                    "evidence",
                    "",
                    "minlength=5 maxlength=80",
                  ),
              demo ? "Проверить учебную отмену" : "Зарегистрировать протокол",
              current,
              "Проверка отмены зарегистрирована",
            )
          : ""
      }
      ${
        k
          ? `<h4>Договор № ${esc(k.agreement)} · ред. ${k.revision}</h4>
          <p>${esc(k.recipient)}</p><p>${k.approved_at ? "Подтверждено " + stamp(k.approved_at) : "Нужно согласование второго сотрудника"}</p>
          ${k.may_approve ? form(admin + "approve", "", "Подтвердить реквизиты", agreement) : ""}`
          : ""
      }
      ${
        v
          ? panel(
              "Новая редакция договора",
              form(
                admin + "contracts",
                text(
                  "Номер договора",
                  "agreement",
                  k?.agreement,
                  "minlength=2 maxlength=80",
                ) +
                  text(
                    "Получатель и код реквизитов",
                    "recipient",
                    k?.recipient,
                    "minlength=3 maxlength=120",
                  ) +
                  "<small>Используйте внутренний код. Не указывайте номера банковских карт.</small>",
                "Отправить на согласование",
                agreement,
              ),
            )
          : ""
      }
    </article>`;
  };
  const card = (o) => {
    const base = admin + o.code + "/",
      partner = partnerByKey.get(o.partner);
    const revision =
      o.revision ||
      (partner?.contract?.approved_at ? partner.contract.revision : null);
    const extras = (o.extras || [])
      .map(
        (x) => `
      <p><strong>${money(x.amount)} · ${esc(x.reason)}</strong><br>
        Сотрудник № ${x.actor} · ${x.invoice ? "Учебный счёт " + esc(x.invoice) : "До " + stamp(x.until)}
        ${x.status === "reversed" ? "<br>Учебная доплата возвращена · " + stamp(x.reversed_at) : x.status === "paid" ? "<br>Учебная доплата оплачена" : ""}</p>
      ${
        !staff && !x.invoice && demo
          ? form(
              "suppliers/" + o.code + "/confirm",
              '<label><input type="checkbox" required> Я сверил сумму и инициатора</label>',
              "Подтвердить учебную доплату",
              { id: x.id, amount: x.amount },
              "Учебный счёт оплачен без списания",
            )
          : ""
      }`,
      )
      .join("");
    const controls = [];
    if (staff) {
      if (o.reference)
        controls.push(`<p>Бронь поставщика · ${esc(o.reference)}</p>`);
      if (o.recipient)
        controls.push(
          `<p>Получатель · ${esc(o.recipient)}<br>Договор № ${esc(o.agreement)} · ред. ${o.revision}</p>`,
        );
      if (o.issued) controls.push(`<p>Ваучер выдан ${stamp(o.issued)}</p>`);
      if (o.proof)
        controls.push(
          `<a class="soft" download="${esc(o.code)}-proof.json" href="/api/${esc(base)}proof">Скачать подтверждение услуги</a>`,
        );
      if (
        demo &&
        o.supplier &&
        !o.reference &&
        ["new", "contact"].includes(o.state)
      ) {
        if (o.delivery === "unknown") {
          controls.push(
            `<p>Ответ потерян. Запрос ${esc(o.request_id)}. Новую бронь не отправляем.</p>`,
            form(
              base + "dispatch",
              "",
              "Сверить исходный запрос",
              { mode: "check" },
              "Ответ поставщика получен",
            ),
          );
        } else {
          if (o.delivery === "ready")
            controls.push("<p>Ошибка до отправки. Повтор безопасен.</p>");
          controls.push(
            form(
              base + "dispatch",
              '<label>Ответ учебного поставщика<select name="mode"><option value="send">Обычная отправка</option><option value="before">Сбой перед отправкой</option><option value="lost">Потеря ответа</option></select></label>',
              "Запросить бронь",
              {},
              "Проверьте состояние заявки",
            ),
          );
        }
      }
      if (demo && o.advance) {
        controls.push(
          `<p>${o.returned ? "Учебный аванс возвращён" : "Учебный аванс"} · ${money(o.advance)}</p>`,
        );
        if (!o.returned)
          controls.push(
            form(
              base + "return",
              "",
              "Подтвердить возврат аванса",
              {},
              "Аванс возвращён",
              "soft",
            ),
          );
      }
      if (demo && o.state === "confirmed" && o.refunded < o.total) {
        if (!o.advance && o.supplier && revision) {
          controls.push(
            panel(
              "Аванс поставщику",
              form(
                base + "advance",
                number("Сумма, ₽", "amount", "", 1, o.available_advance) +
                  `<small>Редакция договора ${revision}</small>`,
                "Учесть учебный аванс",
                { revision },
              ),
            ),
          );
        }
        if (!o.extras?.some((x) => !x.invoice))
          controls.push(
            panel(
              "Запросить доплату",
              form(
                base + "extras",
                number("Сумма, ₽", "amount") +
                  text(
                    "За что нужна доплата",
                    "reason",
                    "",
                    "minlength=3 maxlength=120",
                  ) +
                  number("Срок действия, мин.", "minutes", 60, 1, 1440),
                "Показать в кабинете",
              ),
            ),
          );
      }
    }
    return `<article class="hub-card"><h3>${esc(o.title)}</h3><p>${esc(o.code)} · ${dateLabel(o.start, true)} · ${esc(statusNames[o.state])}</p>
        ${extras || (!staff ? "<p class='hub-muted'>Нет запросов на доплату.</p>" : "")}
        ${controls.join("")}</article>`;
  };
  const options = hotels
    .flatMap((t) =>
      JSON.parse(t.dates)
        .filter((d) => d >= data.today)
        .map(
          (d) =>
            `<option value="${t.id}/${esc(d)}">${esc(t.title)} · ${dateLabel(d, true)}</option>`,
        ),
    )
    .join("");
  const drill = options
    ? panel(
        "Учение · остановка продаж за сутки до заезда",
        form(
          admin + "drill",
          "<p>Без изменений в бронях и уведомлений туристам. Если броней нет, берём одного учебного гостя.</p>" +
            `<label>Исходный тур и заезд<select name="trip">${options}</select></label>` +
            text(
              "Запасной отель",
              "alternative",
              "",
              "minlength=3 maxlength=100",
            ) +
            number("Свободные места", "places", "", 0, 1000),
          "Проверить размещение",
        ),
      )
    : "";
  root.innerHTML = `<p class="hub-muted">${demo ? "Учебный режим. Деньги не списываются." : "Внешние расчёты выполняются у оператора."}</p>
    <p role="status" tabindex="-1" id="supplier-notice"></p>
    ${
      staff
        ? `<h2>Поставщики</h2>
    <div class="hub-grid">${partners.map(supplierCard).join("") || "<p>Для подключения укажите поставщика в карточке тура.</p>"}</div>
    ${drill}`
        : "<p>Проверяйте доплату здесь. Сверьте сумму и сотрудника с агентством по официальному каналу связи.</p>"
    }
    <h2>Заявки</h2><div class="hub-grid">${orders.map(card).join("") || "<p>Заявок пока нет.</p>"}</div>`;
  root.onsubmit = async (e) => {
    e.preventDefault();
    const target = e.target;
    const { action, initial, done } = forms[target.dataset.supplier];
    const button = target.querySelector("button");
    if (button.disabled) return;
    button.disabled = true;
    try {
      const payload = {
        ...initial,
        ...Object.fromEntries(new FormData(target)),
      };
      for (const field of target.querySelectorAll('input[type="number"]'))
        payload[field.name] = field.valueAsNumber;
      if (payload.trip) {
        const [id, start] = payload.trip.split("/");
        payload.tour_id = Number(id);
        payload.start = start;
        delete payload.trip;
      }
      const result = await api(action, payload);
      const message = result.drill
        ? `Учение № ${result.drill} · остановка ${dateLabel(result.closed, true)} · нужно мест ${result.needed}. ${result.alternative} — ${result.ready ? "мест хватает" : "не хватает мест — " + result.missing}.`
        : done;
      await renderSupplierSafety(root);
      const notice = root.querySelector("#supplier-notice");
      notice.textContent = message;
      notice.focus();
    } catch (err) {
      target.querySelector("[role=alert]").textContent = err.message;
      button.disabled = false;
    }
  };
};
