"use strict";
function chatEntry(order, staff = false) {
  if (
    !data.trip_chat ||
    data.role !== (staff ? "staff" : "client") ||
    (staff && !order.has_account)
  )
    return "";
  const finished =
    ["cancelled", "completed"].includes(order.state) ||
    Date.parse(order.start + "T00:00:00Z") + order.nights * 86400000 <
      Date.parse(data.today + "T00:00:00Z");
  if (finished && !staff) return "";
  return `<button type="button" class="soft" data-trip-chat="${esc(order.code)}" data-desk="${staff ? 1 : 0}" data-trip-closed="${finished ? 1 : 0}">${staff ? "Встреча и отзывы" : "Поездка в боте"}</button>`;
}

function tripCallTime(seconds, zone) {
  if (!seconds) return "нет";
  const date = new Date(seconds * 1000);
  if (!Number.isFinite(date.getTime())) return "проверьте время звонка";
  try {
    return (
      new Intl.DateTimeFormat("ru", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: zone || "UTC",
      }).format(date) +
      " · " +
      (zone || "UTC")
    );
  } catch (e) {
    // ZoneInfo can know a local alias absent in the browser's ICU data.
    if (!(e instanceof RangeError)) throw e;
    return (
      date.toISOString().slice(0, 16).replace("T", " ") +
      " UTC · исходный пояс " +
      zone
    );
  }
}

function tripConsent(route, linked) {
  modal(
    "Mango Super Bot",
    `<p id="tripState"></p><p>Бот сможет сообщать статус, время встречи и этап поиска багажа до завершения поездки. Документы доступны только в кабинете. Новый код отключит старую привязку.</p>
      <button type="button" class="soft" id="tripCompanion">Памятка, разговорник и встречающий</button>
      <button type="button" class="primary" id="tripLink">Разрешить и получить код</button>
      <button type="button" class="soft" id="tripOff">Отозвать доступ</button><p id="tripKey" role="status" style="overflow-wrap:anywhere"></p>`,
  );
  dlg.querySelector("#tripCompanion").onclick = () =>
    companion(route.replace(/\/bot$/, "/companion")).catch((e) =>
      toast(e.message),
    );
  const state = dlg.querySelector("#tripState");
  const output = dlg.querySelector("#tripKey");
  const buttons = dlg.querySelectorAll("#tripOff,#tripLink");
  let expiry;
  state.textContent = linked
    ? "Поездка подключена."
    : "Подключите только эту поездку.";
  function clearCode() {
    clearTimeout(expiry);
    output.textContent = "";
  }
  dlg.addEventListener("close", clearCode, { once: true });
  for (const button of buttons) {
    button.onclick = async () => {
      const disable = button.id === "tripOff";
      clearCode();
      state.textContent = "Обновляем доступ…";
      buttons.forEach((b) => (b.disabled = true));
      try {
        const r = await api(route, { action: disable ? "disable" : "enable" });
        if (!dlg.open || !output.isConnected) return;
        if (disable && r.linked === false) {
          state.textContent = "Поездка не подключена.";
          output.textContent = "Доступ отозван";
        } else if (!disable && r.token) {
          state.textContent =
            "Код выдан. Откройте раздел повторно для проверки подключения.";
          output.textContent =
            "Отправьте только в личный чат своего Mango Super Bot в течение 5 минут. Команда /trip " +
            r.token;
          expiry = setTimeout(() => {
            state.textContent =
              "Откройте раздел повторно для проверки подключения.";
            output.textContent = "Срок действия кода истёк";
          }, 300000);
        } else {
          throw Error("Откройте раздел повторно.");
        }
      } catch (e) {
        if (!dlg.open || !output.isConnected) return;
        state.textContent = "Статус доступа не подтверждён.";
        output.textContent = e.message;
      } finally {
        buttons.forEach((b) => (b.disabled = false));
      }
    };
  }
}

function tripDesk(link, d, closed) {
  const call = tripCallTime(d.call_at, d.call_zone);
  const initial = d.meeting
    ? new Date(d.meeting * 1000).toISOString().slice(0, 16)
    : "";
  modal(
    "Встреча и отзывы",
    `<p>Перезвонить · ${esc(call)}</p><p>Оценки из бота · трансфер ${esc(d.transfer || "—")} · проживание ${esc(d.hotel || "—")}</p>
    ${closed ? "" : '<button id="guideManage" type="button" class="soft">Обычаи и ответственные</button>'}
    <button id="myRatings" type="button" class="soft">Оценки для меня</button>
    <form id="tripArrange"><label>Согласованная встреча по UTC<input name="at" type="datetime-local" value="${initial}" ${closed ? "disabled" : ""}></label>
    <label>Багаж<select name="baggage" ${closed ? "disabled" : ""}>${[
      ["", "Нет претензии"],
      ["registered", "Принято"],
      ["search", "Идёт поиск"],
      ["found", "Найден"],
      ["delivered", "Доставлен"],
    ]
      .map(
        ([k, t]) =>
          `<option value="${k}" ${k === d.baggage ? "selected" : ""}>${t}</option>`,
      )
      .join("")}</select></label>
    <p role="alert"></p>${closed ? "<p>Поездка завершена или отменена. Доступен только просмотр.</p>" : '<button type="submit" class="primary">Сохранить</button>'}</form>`,
  );
  dlg.querySelector("#myRatings").onclick = async () => {
    try {
      const items = await api("admin/stage-ratings");
      modal(
        "Назначенные мне оценки",
        items
          .map(
            (i) =>
              "<p>" +
              esc(i.code) +
              " · " +
              (i.stage === "hotel" ? "Проживание" : "Трансфер") +
              " · " +
              i.rating +
              "</p>",
          )
          .join("") || "<p>Пока оценок нет.</p>",
      );
    } catch (e) {
      toast(e.message);
    }
  };
  if (closed) return;
  dlg.querySelector("#guideManage").onclick = () => guideDesk(link, d);
  submit("#tripArrange", async ({ at, baggage }, form) => {
    // Preserve existing seconds during a baggage-only update.
    const meeting =
      at === initial
        ? (d.meeting ?? null)
        : at
          ? Date.parse(at + "Z") / 1000
          : null;
    if (at && !Number.isSafeInteger(meeting))
      throw Error("Проверьте дату и время встречи.");
    await api(link, { revision: d.rev, meeting, baggage });
    if (!form.isConnected || !dlg.open) return;
    dlg.close();
    toast("Данные встречи сохранены");
  });
}

document.addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-trip-chat]");
  if (!btn || btn.disabled) return;
  event.preventDefault();
  btn.disabled = true;
  try {
    const route = "trips/" + encodeURIComponent(btn.dataset.tripChat) + "/bot";
    if (btn.dataset.desk !== "1") {
      const info = await api(route, { action: "show" });
      if (btn.isConnected && !dlg.open) tripConsent(route, info.linked);
      return;
    }
    const link = "admin/" + route;
    const d = await api(link);
    if (btn.isConnected && dlg.open)
      tripDesk(link, d, btn.dataset.tripClosed === "1");
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
  }
});

function draftTrip(t, start, people) {
  if (!data.trip_chat || data.role !== "client") return;
  const f = dlg.querySelector("#book");
  if (!f) return;
  const button = document.createElement("button");
  button.className = "soft";
  button.type = "button";
  button.innerText = "Продолжить в Super Bot";
  const hint = document.createElement("p");
  hint.style.overflowWrap = "anywhere";
  hint.setAttribute("role", "status");
  f.append(button, hint);
  button.onclick = async () => {
    button.disabled = true;
    try {
      const r = await api("trips/new-draft", {
        tour: t.id,
        start,
        people: +people,
      });
      if (!button.isConnected || !dlg.open) return;
      hint.innerText =
        "Только дата, тур и число туристов. Чтобы скорректировать число туристов, добавьте его через пробел. Отправьте лично боту за 5 минут\n/trip draft " +
        r.token;
      setTimeout(() => {
        if (hint.innerText.includes(r.token)) hint.innerText = "Код истёк";
      }, 300000);
    } catch (e) {
      hint.innerText = e.message;
    } finally {
      button.disabled = false;
    }
  };
  dlg.addEventListener(
    "close",
    () => {
      hint.textContent = "";
    },
    { once: true },
  );
}

async function companion(route, revision = null) {
  const state = await api(route, { action: "read" });
  const choices = {
    airport: "Аэропорт",
    city: "В городе",
    hotel: "Гостиница",
    food: "Питание",
    doctor: "Врач",
  };
  modal(
    "Памятка для поездки",
    `<p>${revision && state.rev !== revision ? "Памятка обновлена. Сверьте текст заново." : ""}</p>
    <h3>Обычаи · версия ${state.rev}</h3>
    ${state.tips.map((v, i) => `<p id="guide-p-${i + 1}">` + "§" + (i + 1) + " · " + esc(v) + "</p>").join("") || "<p>Пока нет одобренной памятки.</p>"}
    <h3>Ситуации для тренировки английского</h3>
    ${Object.entries(choices)
      .map(
        ([k, label]) =>
          `<label><input type="checkbox" value="${k}" data-phrase ${state.selected.includes(k) ? "checked" : ""}>${label}</label>`,
      )
      .join("")}
    <button class="primary" id="phraseSave">Сохранить подборку</button>
    <p>В личном чате с ботом используйте /trip tips и /trip phrases.</p>
    <h3>Встречающий</h3><p id="hostStatus">${state.invited ? "Приглашение активно." : "Приглашения нет."}</p>
    <p>Только время встречи. Новый код сразу отзывает прежнее приглашение. Отправьте его лично выбранному человеку. Обычная подписка на поездку не заменяет приглашение.</p>
    <button class="soft" id="hostIssue">Заменить встречающего</button>
    <button class="text" id="hostOff">Отозвать приглашение</button>
    <p role="status" id="hostResult" style="overflow-wrap:anywhere"></p>`,
  );
  const out = dlg.querySelector("#hostResult");
  dlg.addEventListener("close", () => (out.textContent = ""), { once: true });
  for (const [selector, action] of [
    ["#phraseSave", "phrases"],
    ["#hostIssue", "invite"],
    ["#hostOff", "revoke"],
  ]) {
    dlg.querySelector(selector).onclick = async () => {
      const selected = [...dlg.querySelectorAll("[data-phrase]:checked")].map(
        (e) => e.value,
      );
      const buttons = dlg.querySelectorAll("button[id]");
      buttons.forEach((b) => (b.disabled = true));
      try {
        const r = await api(route, { action, selected });
        if (!out.isConnected || !dlg.open) return;
        if (action !== "phrases")
          dlg.querySelector("#hostStatus").textContent = r.token
            ? "Приглашение активно."
            : "Приглашение отозвано.";
        out.textContent = r.token
          ? "Действует 5 минут. Команда для бота /trip host " + r.token
          : "Сохранено";
        if (r.token)
          setTimeout(() => {
            if (out.textContent.includes(r.token))
              out.textContent = "Срок действия кода истёк";
          }, 300000);
      } catch (e) {
        out.textContent = e.message;
      } finally {
        buttons.forEach((b) => (b.disabled = false));
      }
    };
  }
}

function guideDesk(link, d) {
  const g = d.guide;
  const staff = (key) =>
    d.staff
      .map(
        (s) =>
          `<option value="${s.id}" ${g[key] === s.id ? "selected" : ""}>${esc(s.email)}</option>`,
      )
      .join("");
  modal(
    "Сведения для бота",
    `<form id="chatGuide">
    <label>Местные обычаи · один абзац на строку<textarea name="tips" maxlength="3200" rows="6">${esc(g.tips.join("\n"))}</textarea></label>
    <label><input type="checkbox" name="approved">Проверено. Разрешаю передать текст клиенту и в его личный чат. В тексте нет персональных данных.</label>
    <label>Оценки трансфера<select name="transfer">${staff("transfer")}</select></label>
    <label>Оценки проживания<select name="hotel">${staff("hotel")}</select></label>
    <button type="submit" class="primary">Сохранить</button><p role="alert"></p></form>`,
  );
  submit("#chatGuide", async (v, f) => {
    await api(link.replace(/\/bot$/, "/guide"), {
      tips: v.tips,
      approved: v.approved === "on",
      rev: g.rev,
      hotel: +v.hotel,
      transfer: +v.transfer,
    });
    if (!dlg.open || !f.isConnected) return;
    dlg.close();
    toast("Сведения обновлены");
  });
}

async function tripGuideFromLink() {
  const code = params.get("guide"),
    rev = Number(params.get("revision"));
  if (
    !data.trip_chat ||
    data.role !== "client" ||
    !code ||
    !orders.some((o) => o.code === code)
  )
    return;
  await companion("trips/" + encodeURIComponent(code) + "/companion", rev);
}
