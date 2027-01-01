"use strict";

(() => {
  const card = (heading, html) =>
    `<section class="hub-card"><h2>${esc(heading)}</h2>${html}</section>`;
  const opt = (key, label) =>
    `<option value="${esc(key)}">${esc(label)}</option>`;
  const control = (label, name, type = "text", attrs = "") =>
    `<label>${esc(label)}<input required name="${name}" type="${type}" ${attrs}></label>`;
  const post = (key, fields, caption) =>
    `<form data-trip="${key}">${fields}<button class="soft" type="submit">${esc(caption)}</button><p role="alert"></p><output aria-live="polite"></output></form>`;
  const when = (unix) => esc(new Date(unix * 1000).toLocaleString("ru-RU"));
  const clock = (iso) =>
    esc(iso.slice(0, 10) + " в " + iso.slice(11, 16) + " UTC" + iso.slice(16));
  const paths = {
    draft: "Черновик",
    proposed: "Ожидает согласия туриста",
    accepted: "Согласовано",
    declined: "Отклонено",
  };
  function handoff() {
    const choices = data.tours.flatMap((t) =>
      Object.keys(t.slots)
        .filter((date) => t.slots[date] > 0)
        .map((date) =>
          opt(t.id + "/" + date, t.title + " · " + dateLabel(date, true)),
        ),
    );
    if (!choices.length) return "<p>Нет доступных выездов.</p>";
    return post(
      "handoff",
      `<label>Маршрут и дата<select name="route" required>${opt("", "Выберите выезд")}${choices.join("")}</select></label>
       <label><input name="consent" type="checkbox" required> Разрешаю один раз передать оператору только маршрут и даты. Сообщения и документы останутся закрытыми.</label>`,
      "Получить номер для оператора",
    );
  }
  function error(form, err) {
    form.querySelector('[role="alert"]').textContent = err.message;
  }
  async function submitHandoff(form) {
    const v = new FormData(form);
    const [id, departure] = v.get("route").split("/");
    const r = await api("trip/handoff", {
      tour: Number(id),
      departure,
      consent: v.has("consent"),
    });
    form.querySelector("output").textContent =
      "Одноразовый номер " +
      r.number +
      ". Действует до " +
      new Date(r.expires * 1000).toLocaleTimeString("ru-RU") +
      ". Предыдущий номер закрыт.";
  }

  // This form is intentionally outside the chat form. No chat text is sent.
  window.attachTravelHandoff = (modalRoot) => {
    const panel = document.createElement("details");
    panel.className = "mango-hub";
    panel.innerHTML = `<summary>Передать подбор оператору</summary>${handoff()}`;
    modalRoot.append(panel);
    const form = panel.querySelector("form");
    if (!form) return;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button");
      if (btn.disabled) return;
      btn.disabled = true;
      form.querySelector('[role="alert"]').textContent = "";
      form.querySelector("output").textContent = "";
      try {
        await submitHandoff(form);
      } catch (err) {
        error(form, err);
      } finally {
        btn.disabled = false;
      }
    };
  };

  const hidden = (name, value) =>
    `<input type="hidden" name="${name}" value="${esc(value)}">`;
  const consent = (text) =>
    `<label><input type="checkbox" name="approve" required> ${esc(text)}</label>`;

  async function gearView(root, order, staff) {
    const panel = root.querySelector("#gear-list");
    if (!panel) return;
    const path = "trip/" + encodeURIComponent(order.code) + "/gear";
    const state = await api(path);
    const inputNumber = (title, name, value, min=50, max=240) =>
      control(title, name, "number", 'min="'+min+'" max="'+max+'" value="'+value+'"');
    const time = (n) => new Date(n*1000).toISOString().slice(0,16);
    const height = () => inputNumber("Рост, см","height",170);
    const slot = (item) => post("gear", hidden("gear",item.gear) +
      (item.id ? hidden("extend",item.id)+hidden("starts",time(item.starts)) :
      control("Начало в UTC", "starts", "datetime-local", 'value="'+order.start+'T10:00"')) +
      control("Возврат в UTC", "ends", "datetime-local", 'value="'+(item.id ? time(item.ends) : order.start+'T12:00')+'"') +
      height(), item.id?"Продлить":"Забронировать");
    const register = staff ? post("new-kit", hidden("tour",state.tour) +
      control("Название и номер комплекта","name","text","maxlength=60") +
      control("Пункт выдачи","pickup","text",'value="Основной пункт" maxlength="60"')+
      control("Пункт возврата","dropoff","text",'value="Основной пункт" maxlength="60"')+
      inputNumber("Доплата за возврат в другом пункте, ₽","fee",0,0,100000)+
      control("Предметы через запятую","parts","text","maxlength=720") +
      inputNumber("От, см","minimum",150)+inputNumber("До, см","maximum",180)+
      inputNumber("Осмотр и сушка, минут","dry",60,0,1440),"Добавить комплект") : "";
    panel.innerHTML = state.kits.map(k => {
      const view = staff ? post("check-kit",hidden("item",k.id)+hidden("damaged",k.damaged?"no":"yes"),
        k.damaged?"Осмотр завершён · вернуть в прокат":"Отметить повреждение") :
        (k.damaged ? "" : slot({gear:k.id}));
      const booked = state.rentals.filter(r => r.gear===k.id).map(r => {
        const parts = k.parts.map(part => '<label><input type="checkbox" required name="part" value="'+esc(part)+'"> '+esc(part)+'</label>').join("");
        const marks = k.parts.map(part=>'<label><input type="checkbox" name="mark" value="'+esc(part)+'"> Замечание · '+esc(part)+'</label>').join("");
        return '<p>Бронь № '+r.id+' · '+time(r.starts)+' — '+time(r.ends)+' UTC</p>'+
          (r.issued ? '<p>Состояние при выдаче · '+esc(r.issued)+' · '+r.marks.map(esc).join(', ')+'</p>' : "")+
          (r.returned ? "<p>При возврате · "+esc(r.returned)+"</p>" :
           r.issued && staff ? post("gear/"+r.id+"/return",control("При возврате","condition","text","maxlength=60"),"Принять обратно"):
           k.damaged ? '<p>Обратитесь к сотруднику для замены.</p>' :
           !staff ? slot(r) : post("gear/"+r.id+"/issue",parts+marks+
           control("Состояние при выдаче","condition","text","maxlength=200"),"Подтвердить комплектность"));
      }).join("");
      return '<details><summary>'+esc(k.name)+' · '+k.minimum+'–'+k.maximum+' см'+
        (k.damaged?' · повреждён':'')+'</summary><p>'+esc(k.parts.join(" · "))+
        ' · перерыв '+k.dry+' мин.</p><p>'+esc(k.pickup)+' → '+esc(k.dropoff)+' · доплата '+k.fee+' ₽</p>'+booked+view+'</details>';
    }).join("") + register || "Для поездки пока нет комплектов.";
    if(!staff && state.kits.length){
      const label=document.createElement("label");
      const input=document.createElement("input");
      label.textContent="Примерка по росту, см · время проверяется при бронировании";
      input.type="number";input.min=50;input.max=240;
      label.append(input);
      panel.prepend(label);
      input.oninput=()=>panel.querySelectorAll("details").forEach((d,i)=>{
        const k=state.kits[i];
        d.hidden=!!input.value && !state.rentals.some(r=>r.gear===k.id) && (k.damaged||+input.value<k.minimum||+input.value>k.maximum);
        if(input.value && input.validity.valid)d.querySelectorAll("[name=height]").forEach(n=>n.value=input.value);
      });
    }
  }
  function reserveCard(o, staff, active) {
    const held = o.hold;
    if (!held && !o.can_reserve) return "";
    let body = '<p class="hub-muted">Только учебная бронь. Деньги и внешние счета не затрагиваются.</p>';
    if (held) {
      body += `<p>Исходный резерв · <strong>${money(held.reserved)}</strong></p>`;
      if (held.settled) {
        body += `<p>Списано · ${money(held.captured)}<br>Освобождено · ${money(held.released)}</p>
          <p class="hub-muted">Расчёт закрыт · ${when(held.settled)}</p>`;
      } else {
        body += `<p>К расчёту · ${money(o.net)}<br>Будет освобождено · ${money(held.reserved - o.net)}</p>`;
        if (active && staff)
          body += post("settle", hidden("amount", o.net) +
            consent("Подтверждаю сумму. После расчёта корректировки закроются."), "Завершить учебный расчёт");
        else body += "<p>Резерв ожидает расчёта сотрудником.</p>";
      }
    } else {
      body += post("reserve", hidden("amount", o.net) +
        consent("Выбираю учебный резерв вместо счёта. Переключиться на другой способ оплаты этой брони будет нельзя."),
        "Зарезервировать " + money(o.net));
    }
    return card("Резерв и расчёт", body);
  }

  function offlineCard(o) {
    const contact = o.meeting
      ? "Контакт встречающего войдёт в копию."
      : "Встречающий пока не назначен. Сохраните копию повторно после назначения.";
    return card("Ваучер без сети", `
      <p>${contact} Одна зашифрованная копия на этом устройстве. Новая заменяет предыдущую. Выход удаляет копию из приложения.</p>
      <p class="hub-muted">Задайте отдельный пароль из 8–128 символов. Восстановить его нельзя.</p>
      ${post("offline", control("Пароль от копии", "phrase", "password", 'minlength="8" maxlength="128" autocomplete="new-password"'), "Сохранить для поездки")}
      <a class="text" href="/static/offline.html">Открыть документы без сети</a>`);
  }

  function pauseCard(p) {
    const saved = p.saved;
    const version = hidden("draft_version", p.draft_version);
    let body = `<p>С ${dateLabel(p.departure, true)} до возвращения. Включение · ${dateLabel(p.resume, true)}.</p>
      <p class="hub-muted">Сверьте цену и исключения у оператора. Вы подготовите текст для отправки самостоятельно. Договор не меняется.</p>`;
    if (saved) {
      body += `<p>${esc(saved.provider)} · ${money(saved.fee)} за весь срок<br>
          С ${esc(saved.departure)} · включение ${esc(saved.resume)}<br>Исключения · ${esc(saved.exclusions)}</p>`;
      if (p.review)
        body += '<p role="alert">Расписание изменилось. Пересмотрите даты паузы. Предыдущая заявка не обновлялась.</p>';
      else
        body += `<label>Текст для оператора<textarea rows="5" readonly>Прошу приостановить домашний интернет у ${esc(saved.provider)} с ${esc(saved.departure)} и включить ${esc(saved.resume)}. Ожидаемая стоимость паузы за весь период — ${saved.fee} ₽. Исключения — ${esc(saved.exclusions)}. Прошу подтвердить условия и даты.</textarea></label>`;
      body += post("pause/remove", version, "Удалить черновик");
    }
    if (p.possible)
      body += `<details ${p.review ? "open" : ""}><summary>${saved ? "Пересмотреть заявку" : "Подготовить заявку"}</summary>
        ${post("pause", version + hidden("revision", p.revision) + hidden("departure", p.departure) + hidden("resume", p.resume) +
          control("Оператор", "provider", "text", `minlength="2" maxlength="80" value="${esc(saved?.provider)}"`) +
          control("Цена паузы за весь срок, ₽", "fee", "number", `min="0" max="1000000" step="1" value="${esc(saved?.fee)}"`) +
          control("Исключения или «нет»", "exclusions", "text", `minlength="2" maxlength="200" value="${esc(saved?.exclusions)}"`) +
          consent("Проверил условия и даты. Сохранить черновик в кабинете."), "Сохранить заявку на паузу")}</details>`;
    else body += "<p>Даты не подходят для оформления паузы.</p>";
    return card("Домашний интернет на время поездки", body);
  }

  function accounting(o, staff, active) {
    const split = o.allocation;
    let actions = "";
    if (active && split) {
      const cancelled = o.documents.some((d) => d.kind === "undo");
      actions = `<p>Компания · ${money(split.company)} · ${split.approved_company ? "подтверждено" : "ожидает подтверждения"}</p>
        <p>Улучшение номера · ${money(split.upgrade)} · ${cancelled ? "отменено" : split.approved_personal ? "подтверждено" : "ожидает подтверждения"}</p>`;
      if (staff && !split.approved_company)
        actions += post("approve/company", "", "Подтвердить долю компании");
      if (!staff && !split.approved_personal)
        actions += post("approve/personal", "", "Подтвердить личную доплату");
      if (
        !staff &&
        split.approved_personal &&
        !cancelled &&
        !o.awaiting_payment && !o.hold?.settled
      )
        actions += post("remove-upgrade", "", "Отменить улучшение номера");
    } else if (active && staff) {
      if (!o.documents.length && o.client_owned)
        actions += `<details><summary>Разделить расходы командировки</summary>
         ${post("allocation", control("Сумма компании, ₽", "company", "number", "min=1 step=1") + control("Улучшение номера за свой счёт, ₽", "upgrade", "number", "min=1 step=1"), "Зафиксировать доли")}</details>`;
      if (!o.awaiting_payment && !o.hold?.settled)
        actions += `<details><summary>Частичная отмена услуги</summary>
          ${post("correction", control("Код отмены у поставщика", "event", "text", 'pattern="[A-Za-z0-9_\\-]{8,64}" placeholder="excursion-2026-01"') + control("Название услуги", "label", "text", "maxlength=100 minlength=2") + control("Стоимость отменённой услуги, ₽", "amount", "number", "min=1 step=1"), "Выпустить корректировку")}</details>`;
    }
    if(staff&&active) for(const d of o.documents.filter(x=>Array.isArray(x.parts))){
      const left=-d.amount-d.parts.reduce((n,p)=>n+p.amount,0);
      actions+=`<details><summary>Учебный возврат № ${d.id} · остаток ${money(left)}</summary><p>Только учебный реестр. Денежного перевода нет.</p>${left&&d.parts.length<12?post("reimburse/"+d.id,control("Номер учебной операции", "event", "text",'pattern="[A-Za-z0-9_-]{8,64}"')+control("Часть возврата, ₽","amount","number","step=1 min=1 max="+left),"Добавить часть"):""}</details>`
    }
    return card(
      "Документы поездки",
      `
      <p>По договору · ${money(o.total)}<br>По учётным документам · <strong>${money(o.net)}</strong></p>
      <p class="hub-muted">Подтверждения и корректировки фиксируют расходы. Денежные расчёты проводятся отдельно.</p>
      ${staff ? "" : travelBudget.documents(o)}
      ${o.documents.map((d) => `<p><a class="text" download href="/api/trip/${encodeURIComponent(o.code)}/documents/${d.id}">${esc(d.label)} · ${money(d.amount)} ↓</a></p>`).join("")}
      ${o.awaiting_payment ? "<p>Дождитесь сверки начатой оплаты перед изменением суммы.</p>" : ""}
      ${actions}`,
    );
  }

  function compareFlight(f, staff, active) {
    const pending =
      active && (staff ? f.status === "draft" : f.status === "proposed");
    return `<article><h3>Рейс ${esc(f.flight)} · ${paths[f.status]}</h3>
      <p aria-label="Изменение времени вылета"><strong>Было</strong> ${clock(f.previous)}<br>
      <strong>${ic("ArrowRight", 16)} Новое время</strong> ${clock(f.proposed)}</p>
      ${staff ? "" : travelBudget.coverage(f)}
      ${
        staff
          ? `<p><a href="#trip-source-${f.id}">Фрагмент письма</a></p>
         <p id="trip-source-${f.id}" tabindex="-1" class="hub-muted">Символы ${f.start_offset + 1}–${f.start_offset + f.excerpt.length} · <mark>${esc(f.excerpt)}</mark></p>`
          : ""
      }
      ${
        pending
          ? `<div class="hub-line">
          ${post("flight/" + f.id, '<input type="hidden" name="accept" value="yes">', staff ? "Предложить туристу" : "Согласиться")}
          ${post("flight/" + f.id, '<input type="hidden" name="accept" value="no">', "Отклонить")}
        </div>`
          : ""
      }</article>`;
  }
  function flight(o, staff, active) {
    let form = "";
    const sample = `${o.start}T09:00+03:00`;
    if (
      staff &&
      active &&
      !o.changes.some((f) => ["draft", "proposed"].includes(f.status))
    ) {
      form = post(
        "extract",
        `<label>Фрагмент письма поставщика без личных данных<textarea name="message" rows="4" maxlength="6000" required placeholder="Рейс SU 1234, вылет изменён с ${sample} на ${o.start}T10:30+03:00"></textarea></label>
        <p class="hub-muted">Укажите один номер рейса и две даты в порядке «было → стало». Сервис сохраняет только проверяемый фрагмент номера и время.</p>
        <details><summary>Ввести время вручную</summary>
          <label>Исходное время<input name="old" placeholder="${sample}"></label>
          <label>Новое время<input name="new" placeholder="${o.start}T10:30+03:00"></label>
        </details>`,
        "Создать черновик",
      );
    }
    return form || o.changes.length
      ? card(
          "Изменения рейса",
          o.changes.map((f) => compareFlight(f, staff, active)).join("") + form,
        )
      : "";
  }
  function service(o, staff) {
    if (staff)
      return card(
        "Встреча группы",
        `<p class="hub-muted">Назначение действует для всех подтверждённых броней этого тура на ${dateLabel(o.start, true)}. Прежний представитель сразу потеряет доступ к списку.</p>
      ${post(
        "meeting",
        control(
          "Почта аккаунта встречающего",
          "email",
          "email",
          "maxlength=180",
        ) +
          control(
            "Представить туристам как",
            "representative",
            "text",
            "maxlength=90",
          ) +
          control("Место сбора", "place", "text", "maxlength=200") +
          control(
            "Время с часовым поясом",
            "moment",
            "text",
            `placeholder="${o.start}T10:00+03:00"`,
          ) +
          control("Резервный канал связи", "backup", "text", "maxlength=100"),
        "Подтвердить встречающего",
      )}`,
      );
    const m = o.meeting;
    return (
      card(
        "Срочный вопрос",
        `<p class="hub-muted">Ответ из подтверждённых данных поездки.</p>
      ${post("urgent", `<label>Тема<select name="topic">${opt("departure", "Когда вылет?")}${opt("price", "Какова сумма?")}${opt("includes", "Что входит в тур?")}${opt("meeting", "Кто встречает?")}</select></label>`, "Получить ответ")}`,
      ) +
      (m
        ? card(
            "Встречающий подтверждён",
            `<h3>${esc(m.representative)}</h3><p>${esc(m.place)}<br>${clock(m.moment)}</p><p>Резервная связь · ${esc(m.backup)}</p><p class="hub-muted">Обновлено ${when(m.changed)}</p>`,
          )
        : "")
    );
  }
  function tools(v, staff) {
    if (!staff)
      return (
        card("Передача подбора оператору", handoff()) +
        v.groups
          .map((g) =>
            card(
              "Встреча группы",
              `<h3>${esc(g.title)}</h3><p>${esc(g.place)} · ${clock(g.moment)}</p>${post("group/" + g.tour + "/" + g.departure, "", "Показать состав группы")}`,
            ),
          )
          .join("")
      );
    const choose = data.tours.length
      ? post(
          "batch",
          `<label>Туры для локальной подготовки<select name="tours" multiple required size="5">${data.tours.map((t) => opt(t.id, t.title)).join("")}</select></label>`,
          "В очередь",
        )
      : "";
    return (
      card(
        "Заявка из чата",
        post(
          "redeem",
          control(
            "Одноразовый номер",
            "number",
            "text",
            'inputmode="numeric" pattern="[0-9]{16}"',
          ),
          "Получить маршрут",
        ),
      ) +
      card(
        "Права на фотографии",
        post(
          "license",
          `<label>Фотография<select name="photo" required>${v.photos.map((p) => opt(p, p)).join("")}</select></label>
        ${control("Правообладатель", "holder", "text", "maxlength=150")}
        <label>Канал<select name="channel">${opt("internal", "Только сотрудникам")}${opt("public", "Публичный каталог")}</select></label>
        ${control("Окончание лицензии · местное время", "expires", "datetime-local")}`,
          "Сохранить лицензию",
        ) +
          `<details><summary>История прав · ${v.archive.length}</summary>${v.archive.map((x) => `<p>${esc(x.photo)} · ${esc(x.holder)} · ${x.channel === "public" ? "каталог" : "внутри агентства"} до ${when(x.expires)}</p>`).join("")}</details>`,
      ) +
      card(
        "Черновики описаний",
        `<p class="hub-muted">Локальная подготовка по данным каталога. Обновите раздел для проверки прогресса.</p>${choose}
        ${v.batches
          .map(
            (
              b,
            ) => `<details><summary>Пакет № ${b.id} · ${b.cancelled ? "отменён" : b.done + " из " + b.size}</summary>
          ${!b.cancelled && b.done < b.size ? post("batch/" + b.id + "/cancel", "", "Остановить подготовку") : ""}
          ${b.drafts.map((d) => `<p>№ ${d.tour} · ${esc(d.content)}</p>`).join("")}</details>`,
          )
          .join("")}`,
      )
    );
  }
  window.renderTravelService = async (root) => {
    const staff = data.role === "staff";
    let current = "",
      revision = 0;
    async function refresh(notice = "", selection = current) {
      const version = ++revision;
      const v = await api("trip");
      if (version !== revision || !root.isConnected) return;
      const o = v.orders.find((x) => x.code === selection) ||
        v.orders.find((x) => x.pause?.review) || v.orders[0];
      current = o?.code || "";
      const active = o?.state === "confirmed";
      root.innerHTML = `<div class="hub-line"><button type="button" class="soft" id="service-refresh">Обновить раздел</button>
         <p role="status">${esc(notice)}</p></div>
         ${
           o
             ? `<p><label>Выберите поездку<select id="service-code">${v.orders.map((x) => opt(x.code, x.code + " · " + x.title + " · " + dateLabel(x.start, true) + (x.pause?.review ? " · Проверить паузу" : ""))).join("")}</select></label></p>`
             : "<p>Документы и сопровождение появятся после подтверждения брони.</p>"
         }
         <div class="hub-grid">${o ? accounting(o, staff, active) + reserveCard(o, staff, active) +
           (o.pause ? pauseCard(o.pause) + offlineCard(o) : "") + flight(o, staff, active) +
           (active ? service(o, staff) + card("Диалог по брони "+o.code, '<div id="trip-dialog">Загрузка…</div>') + card("Прокат снаряжения", '<div id="gear-list">Загрузка…</div>') : "") : ""}
         ${tools(v, staff)}</div>`;
      if (active) {
        const messages = root.querySelector("#trip-dialog");
        TripDialog.load(messages,o.dialog_id).catch(err=>messages.textContent=err.message);
      }
      if (active) gearView(root, o, staff).catch(e => {
        if (version === revision) root.querySelector("#gear-list").textContent = e.message;
      });
      const select = root.querySelector("#service-code");
      if (select) {
        select.value = current;
        select.onchange = () => {
          const selected = select.value;
          select.value = current;
          refresh("", selected).catch((err) => toast(err.message));
        };
      }
      root.querySelector("#service-refresh").onclick = () =>
        refresh().catch((err) => toast(err.message));
    }
    root.onsubmit = async (e) => {
      const form = e.target;
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      if (!btn || btn.disabled) return;
      btn.disabled = true;
      form.querySelector('[role="alert"]').textContent = "";
      const output = form.querySelector("output");
      output.textContent = "";
      const action = form.dataset.trip;
      const params = new FormData(form);
      let value = Object.fromEntries(params);
      try {
        if (action === "new-kit" || action === "check-kit") {
          if (action === "new-kit") {
            for (const k of ["tour","minimum","maximum","dry","fee"]) value[k] = Number(value[k]);
            value.parts = value.parts.split(",").map(s => s.trim());
            await api("gear",value);
          } else {
            await api("gear/"+Number(value.item)+"/inspection",{damaged:value.damaged==="yes"});
          }
          await refresh("Состояние комплекта сохранено");
          return;
        }
        if (action === "gear") {
          for (const k of ["gear","height","extend"]) if (k in value) value[k]=Number(value[k]);
          for (const k of ["starts","ends"]) value[k]=Date.parse(value[k]+"Z")/1000;
        }
        if (action.startsWith("gear/")&&action.endsWith("/issue")) value={marks:params.getAll("mark"),parts:params.getAll("part"),condition:value.condition};
        if (action === "offline") {
          form.reset();
          const checked = await tripVault.save(data.vault, current, value.phrase);
          output.textContent = "Копия сохранена. Последняя сверка · " +
            new Date(checked * 1000).toLocaleString("ru-RU");
          return;
        }
        if (["reserve", "settle", "pause"].includes(action)) {
          value.consent = params.has("approve");
          delete value.approve;
          if (action === "pause") {
            value.fee = Number(value.fee);
            value.revision = Number(value.revision);
          }
        }
        if (action === "handoff") return await submitHandoff(form);
        if (action.startsWith("group/")) {
          const list = await api("trip/" + action);
          output.textContent =
            list
              .map(
                (r) =>
                  r.reference + " · " + r.initial + " · " + people(r.people),
              )
              .join(" / ") || "Нет участников.";
          TripDialog.guide(output,list);
          return;
        }
        if (action.startsWith("flight/"))
          value = { accept: value.accept === "yes" };
        if (action === "license")
          value.expires = Math.floor(new Date(value.expires).getTime() / 1000);
        if (action === "batch")
          value = { tours: params.getAll("tours").map(Number) };
        for (const k of ["amount", "company", "upgrade", "draft_version"])
          if (k in value) value[k] = Number(value[k]);
        const base = /^(redeem|license|batch)(\/|$)/.test(action)
          ? "trip/"
          : "trip/" + encodeURIComponent(current) + "/";
        const res = await api(base + action, value);
        if (action === "redeem") {
          output.textContent =
            res.route + " · " + res.departure + " — " + res.arrival;
          form.reset();
          return;
        }
        if (action === "urgent") {
          output.textContent = res.answer;
          return;
        }
        if (action === "extract" && !res.draft) {
          output.textContent =
            "Не удалось однозначно определить рейс или время. Проверьте исходный фрагмент.";
          return;
        }
        await refresh("Изменения сохранены");
      } catch (err) {
        error(form, err);
      } finally {
        btn.disabled = false;
      }
    };
    await refresh();
  };
})();
