"use strict";
window.roomSwap = (() => {
  const entry = admin => `<div class="buttons">
    <button type="button" class="soft" data-a="roomOverview" data-admin="${admin ? 1 : 0}">
      ${admin ? "Расселение и запросы на обмен" : "Мой номер и предложения обмена"}
    </button></div>`;
  const button = (action, ref, text, disabled=false) =>
    `<button type="button" class="soft" data-room="${action}" data-ref="${esc(ref)}" ${disabled ? "disabled" : ""}>${text}</button>`;
  const dates = r => esc(r.start) + " · " + nights(r.nights);
  const place = r => `${esc(r.kind)} · мест ${r.beds}`;
  const label = r => `№ ${esc(r.room)} · ${place(r)}`;
  const view = rows => rows.map(r => {
    const choice = r.state === "pending" ? `
      <p>Предложено другое размещение · ${place(r.target)}. Обмен действует на весь срок заявки.
      После двух согласий требуется решение координатора.</p>
      ${r.accepted ? "<p>Вы согласились. До решения можно отозвать согласие.</p>" : ""}
      <div class="buttons">
      ${r.accepted ? "" : button("yes",r.ref,"Согласиться на обмен")}
      ${button("no",r.ref,r.accepted ? "Отозвать согласие" : "Отказаться")}
      </div>` : r.state === "approved" ? "<p>Координатор подтвердил обмен.</p>"
        : r.state === "declined" ? "<p>Обмен отклонён. Размещение сохранено.</p>" : "";
    return `<section class="box"><h3>${esc(r.code)} · ${dates(r)}</h3>
      <p>Ваш номер · ${label(r)}</p>${choice}</section>`;
  }).join("") || "<p>Координатор пока не назначил номер.</p>";

  function roster({items, pending}) {
    const waiting = new Set(pending.flatMap(x => [x.a, x.b]));
    const available = items.filter(r => r.room && !waiting.has(r.code));
    const options = available.map(r => `<option value="${esc(r.code)}">
      ${esc(r.code)} · ${esc(r.title)} · ${dates(r)} · ${label(r)}</option>`).join("");
    const select = name => `<select name="${name}" required><option value="">Выберите заявку</option>${options}</select>`;
    const request = available.length < 2 ? "" : `
      <form data-swap="propose" class="box"><h3>Предложить обмен</h3>
      <p>Выберите две заявки одного тура с одинаковыми датами и достаточным числом мест.</p>
      <label>Первая заявка ${select("a")}</label><label>Вторая заявка ${select("b")}</label>
      <button type="submit" class="primary">Запросить согласие</button></form>`;
    const requests = pending.map(x => `<section class="box">
      <h3>Обмен · ${esc(x.a)} и ${esc(x.b)}</h3>
      ${[x.a,x.b].map((code,i)=>`<p>${esc(code)} · ${label(items.find(r=>r.code===code))} ·
      ${(i===0 ? x.a_yes : x.b_yes) ? "есть согласие" : "нет ответа"}</p>`).join("")}
      <div class="buttons">
      ${button("approve",x.ref,"Подтвердить обмен",!x.a_yes || !x.b_yes)}
      ${button("reject",x.ref,"Отклонить")}</div></section>`).join("");
    const all = items.map(r => `<section class="box"><h3>${esc(r.code)} · ${esc(r.title)}</h3>
      <p>${dates(r)} · ${people(r.people)}</p>
      ${r.room ? `<p>${label(r)}</p>` : `<form data-swap="assign">
      <input type="hidden" name="code" value="${esc(r.code)}">
      <label>Номер с кодом корпуса <input required maxlength="16" name="room" placeholder="A-101"></label>
      <label>Категория <select name="kind">${["Стандарт","Семейный","Люкс","Доступный"].map(k=>`<option>${k}</option>`).join("")}</select></label>
      <label>Мест <input type="number" required min="${r.people}" max="12" name="beds" value="${r.people}"></label>
      <button type="submit" class="primary">Назначить номер</button>
      </form>`}</section>`).join("");
    return requests + request + (all || "<p>Пока нет подтверждённых заявок.</p>");
  }

  async function open(admin, message="") {
    const info = await api(admin ? "admin/rooms" : "rooms");
    modal(admin ? "Расселение" : "Моё размещение", `<section id="room-panel">
      <p>План группы в Mango Travel. Согласование с гостиницей ведётся отдельно.</p>
      <p role="status">${esc(message)}</p>${button("refresh","","Обновить")}
      ${admin ? roster(info) : view(info)}</section>`);
    const panel = $("#room-panel");
    async function save(url, body) {
      if (panel.busy) return;
      panel.busy = true;
      try {
        const result = await api(url,body);
        if (dlg.open && panel.isConnected)
          await open(admin, result.state === "approved" ? "Обмен подтверждён." :
            result.state === "declined" ? "Обмен отклонён." : "Сохранено.");
      } catch (error) {
        panel.querySelector("[role=status]").textContent = error.message;
        panel.querySelector("[role=status]").scrollIntoView({block:"center"});
      } finally { panel.busy = false; }
    }
    panel.onsubmit = e => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target));
      if ("beds" in body) body.beds = Number(body.beds);
      save("admin/rooms/"+e.target.dataset.swap,body);
    };
    panel.onclick = e => {
      const b = e.target.closest("[data-room]");
      if (!b || b.disabled) return;
      const action = b.dataset.room;
      if (action === "refresh") return open(admin).catch(err=>alert(err.message));
      save(admin ? "admin/rooms/decide" : "rooms/reply",
        {ref:b.dataset.ref,accept:["yes","approve"].includes(action)});
    };
  }
  actions.roomOverview = b => open(b.dataset.admin === "1");
  return {entry};
})();
