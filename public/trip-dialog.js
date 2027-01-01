"use strict";
const TripDialog = (() => {
  const authors = {
    client: "Турист",
    staff: "Организатор",
    guide: "Встречающий",
  };
  const kinds = {
    notice: "Сообщение",
    question: "Вопрос",
    answer: "Ответ",
    decision: "Решение",
    agree: "Согласие",
    decline: "Отказ",
  };
  const key = () =>
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) =>
      v.toString(16).padStart(2, "0"),
    ).join("");
  const phrases = [
    ["Где место встречи?", "Where is the meeting point?"],
    ["Можно оставить багаж?", "Can I leave my luggage here?"],
    ["Нужен доступ без ступеней.", "I need step-free access."],
  ];
  const link = (m) =>
    '<button type="button" class="soft" data-jump="' +
    m.id +
    '">№ ' +
    m.id +
    " · " +
    esc(m.body.slice(0, 55)) +
    "</button>";
  const check = (name, label, value) =>
    '<label><input type="checkbox" name="' +
    name +
    '" ' +
    (value ? "checked" : "") +
    "> " +
    label +
    "</label>";
  const input = (name, label, value, limit = 160) =>
    "<label>" +
    label +
    '<input maxlength="' +
    limit +
    '" name="' +
    name +
    '" value="' +
    esc(value || "") +
    '"></label>';
  const submit = (label) =>
    '<button type="submit" class="soft">' +
    label +
    '</button><p role="alert"></p>';
  function instructions(panel, walk) {
    if (!walk) return;
    const box = panel.querySelector("[data-scheme]");
    const pts = walk.points;
    const goal = pts.at(-1);
    const a = document.createElement("a");
    a.href =
      "geo:" + goal.lat + "," + goal.lon + "?q=" + goal.lat + "," + goal.lon;
    a.textContent = "Открыть вход · " + goal.label;
    const span = pts.map((p) => ({
      x: p.lon - 360 * Math.round((p.lon - pts[0].lon) / 360),
      y: -p.lat,
    }));
    const x0 = Math.min(...span.map((p) => p.x)),
      y0 = Math.min(...span.map((p) => p.y));
    const w = Math.max(...span.map((p) => p.x)) - x0,
      h = Math.max(...span.map((p) => p.y)) - y0;
    const coords = span.map(({ x, y }) => [
      w ? 24 + ((x - x0) / w) * 310 : 175,
      h ? 24 + ((y - y0) / h) * 190 : 110,
    ]);
    const draw = (type, props, caption = "") => {
      const el = document.createElementNS("http://www.w3.org/2000/svg", type);
      for (const [key, value] of Object.entries(props))
        el.setAttribute(key, value);
      el.textContent = caption;
      return el;
    };
    const svg = draw("svg", {
      viewBox: "0 0 360 " + (260 + pts.length * 22),
      width: "100%",
      role: "img",
      "aria-label": "Схема прохода от остановки к входу",
    });
    svg.append(
      draw("rect", { width: "100%", height: "100%", fill: "#fff" }),
      draw("polyline", {
        points: coords.map((v) => v.join(",")).join(" "),
        stroke: "#1a524a",
        "stroke-width": 4,
        fill: "none",
      }),
    );
    for (const [i, [x, y]] of coords.entries()) {
      svg.append(
        draw("circle", {
          cx: x,
          cy: y,
          r: 13,
          fill: i === coords.length - 1 ? "#a13f26" : "#1a524a",
        }),
        draw(
          "text",
          {
            x,
            y: y + 4,
            "text-anchor": "middle",
            fill: "#fff",
            "font-size": 12,
          },
          i + 1,
        ),
      );
      const label = i + 1 + " → " + pts[i].label;
      svg.append(
        draw(
          "text",
          {
            x: 8,
            y: 265 + i * 22,
            "font-size": 12,
            ...(label.length > 39
              ? { textLength: 335, lengthAdjust: "spacingAndGlyphs" }
              : {}),
          },
          label,
        ),
      );
    }
    svg.append(
      draw(
        "text",
        { x: 8, y: 243, "font-size": 12 },
        "От № 1 к № " + pts.length + " · схема без масштаба",
      ),
    );
    const save = document.createElement("button");
    save.className = "soft";
    save.type = "button";
    save.textContent = "Скачать схему SVG";
    save.onclick = () => {
      const link = document.createElement("a");
      link.download = "walk.svg";
      link.href = URL.createObjectURL(
        new Blob([new XMLSerializer().serializeToString(svg)], {
          type: "image/svg+xml",
        }),
      );
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    box.append(a, svg, save);
  }

  function extra(staff, walk, meals) {
    const perMeal = meals
      .map(
        (m) =>
          "<p>№ " +
          m.id +
          " · день " +
          m.day +
          " · " +
          esc(m.meal) +
          " · турист № " +
          m.person +
          " · " +
          (m.used ? "выдано" : "доступно") +
          "</p>" +
          (!m.used && staff
            ? '<form data-redeem="' +
              m.id +
              '">' +
              submit("Подтвердить выдачу") +
              "</form>"
            : ""),
      )
      .join("");
    const lines = walk
      ? walk.points.map((p) => [p.label, p.lat, p.lon].join(" | ")).join("\n")
      : "";
    return (
      "<details><summary>От остановки до входа</summary><div data-scheme></div>" +
      (staff
        ? '<form data-walk><label>Ориентиры по порядку, последний — вход. Название | широта | долгота<textarea name="steps" required rows="4">' +
          esc(lines) +
          "</textarea></label>" +
          submit("Сохранить схему") +
          "</form>"
        : walk
          ? ""
          : "Нет схемы") +
      "</details><details><summary>Учебные талоны на питание · выдано " +
      meals.filter((m) => m.used).length +
      " из " +
      meals.length +
      "</summary>" +
      perMeal +
      (staff
        ? '<form data-meal><label>День поездки<input name="day" type="number" required min="1" max="91" value="1"></label><label>Включено по программе<select name="meal"><option>Завтрак</option><option>Обед</option><option>Ужин</option></select></label>' +
          submit("Выписать каждому в брони") +
          "</form>"
        : "") +
      "</details>" +
      (staff
        ? '<details><summary>Согласование со всеми бронями заезда</summary><form data-broadcast><label>Общее решение без личных данных<input name="body" required maxlength="500"></label>' +
          submit("Запросить ответ от каждой подтверждённой брони") +
          "</form></details>"
        : "")
    );
  }

  async function load(panel, id) {
    const url = "trip/dialog/" + id;
    const { messages, logistics, staff, walk, meals } = await api(url);
    const info = logistics || {};
    const unresolved = messages.filter(
      (m) =>
        m.kind === "question" &&
        !messages.some((a) => a.parent === m.id && a.kind === "answer"),
    );
    const decisions = messages.filter((m) => m.kind === "decision");
    const log = messages
      .map((m) => {
        const parent = messages.find((p) => p.id === m.parent);
        return (
          '<div tabindex="-1" data-message="' +
          m.id +
          '"><strong>№ ' +
          m.id +
          " · " +
          authors[m.role] +
          " · " +
          kinds[m.kind] +
          "</strong>" +
          (parent ? "<p>В ответ на " + link(parent) + "</p>" : "") +
          "<p>" +
          esc(m.body) +
          "</p>" +
          "<small>" +
          esc(new Date(m.created * 1000).toLocaleString("ru-RU")) +
          (m.edited ? " · исправлено" : "") +
          "</small>" +
          (m.votes
            ? "<p>По заезду · за " +
              m.votes.yes +
              " · против " +
              m.votes.no +
              " · без ответа " +
              (m.votes.total - m.votes.no - m.votes.yes) +
              "</p>"
            : "") +
          (staff && m.mine && m.kind === "notice" && !m.edited
            ? '<form data-fix="' +
              m.id +
              '">' +
              input("body", "Одна правка сообщения", m.body, 500) +
              submit("Исправить") +
              "</form>"
            : "") +
          (!staff &&
          m.kind === "decision" &&
          !messages.some(
            (x) => x.parent === m.id && ["agree", "decline"].includes(x.kind),
          )
            ? '<form data-vote="' +
              m.id +
              '"><label>Мой ответ<select name="kind" required><option value="">Выберите</option><option value="agree">Согласен</option><option value="decline">Не согласен</option></select></label>' +
              submit("Отправить ответ") +
              "</form>"
            : "") +
          "</div>"
        );
      })
      .join("");
    panel.innerHTML =
      (staff
        ? "<details><summary>Условия ваучера</summary><form data-details>" +
          check("room", "Номер подтверждён", info.room) +
          check("parking", "Место на парковке подтверждено", info.parking) +
          input(
            "pickup",
            "Личная точка посадки · только в этой брони",
            info.pickup,
          ) +
          input("port", "Порт встречи", info.port, 80) +
          check("dock_ready", "Встреча согласована", info.dock_ready) +
          "<p>Смена порта сбросит подтверждение. После повторной проверки сохраните отметку отдельно.</p>" +
          submit("Сохранить в ваучере") +
          "</form></details>"
        : "") +
      (logistics
        ? "<p>Номер · " +
          (info.room ? "подтверждён" : "не подтверждён") +
          "<br>Парковка · " +
          (info.parking ? "подтверждена" : "не подтверждена") +
          (info.port
            ? "<br>Порт · " +
              esc(info.port) +
              (info.dock_ready
                ? " · встреча согласована"
                : " · нужно согласовать встречу")
            : "") +
          (info.pickup ? "<br>Личная посадка · " + esc(info.pickup) : "") +
          "</p>"
        : "") +
      extra(staff, walk, meals) +
      "<h3>Открытые вопросы · " +
      unresolved.length +
      "</h3>" +
      unresolved.map(link).join(" ") +
      "<h3>Решения · " +
      decisions.length +
      "</h3>" +
      decisions.map(link).join(" ") +
      "<h3>Переписка</h3>" +
      log +
      "<form data-compose>" +
      '<label>Тип<select name="kind"><option value="notice">Сообщение</option><option value="question">Вопрос</option>' +
      (staff ? '<option value="decision">Решение</option>' : "") +
      (messages.length ? '<option value="answer">Ответ</option>' : "") +
      "</select></label>" +
      '<label hidden>Ответить на<select name="parent">' +
      messages
        .map(
          (m) =>
            '<option value="' +
            m.id +
            '">№ ' +
            m.id +
            " · " +
            esc(m.body.slice(0, 38)) +
            "</option>",
        )
        .join("") +
      "</select></label>" +
      '<label>Заготовка<select name="template"><option value="">Своя фраза</option>' +
      phrases
        .map(
          ([a, b], i) =>
            '<option value="' + i + '">' + a + " / " + b + "</option>",
        )
        .join("") +
      "</select></label>" +
      '<label>Текст<input required name="body" maxlength="500"></label>' +
      submit("Отправить в эту поездку") +
      "</form>";
    instructions(panel, walk);
    const compose = panel.querySelector("[data-compose]");
    compose.elements.kind.onchange = () => {
      compose.elements.parent.parentElement.hidden =
        compose.elements.kind.value !== "answer";
    };
    compose.elements.template.onchange = (e) => {
      if (e.target.value !== "")
        compose.elements.body.value =
          phrases[Number(e.target.value)].join(" / ");
    };
    panel.onclick = (e) => {
      const to = e.target.dataset.jump;
      if (to) panel.querySelector('[data-message="' + to + '"]').focus();
    };
    panel.onsubmit = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const f = e.target,
        b = f.querySelector("button"),
        params = new FormData(f);
      if (b.disabled) return;
      b.disabled = true;
      try {
        if (f.hasAttribute("data-meal")) {
          await api(url + "/meals", {
            day: Number(params.get("day")),
            meal: params.get("meal"),
          });
        } else if (f.dataset.redeem) {
          await api(url + "/redeem/" + f.dataset.redeem, {});
        } else if (f.hasAttribute("data-broadcast")) {
          f.dataset.token ||= key();
          await api(url + "/broadcast", {
            body: params.get("body"),
            token: f.dataset.token,
          });
        } else if (f.hasAttribute("data-walk")) {
          const points = params
            .get("steps")
            .trim()
            .split("\n")
            .map((row) => {
              const parts = row.split("|").map((s) => s.trim());
              if (parts.length !== 3 || !parts.every(Boolean))
                throw Error(
                  "Укажите название и обе координаты для каждого ориентира.",
                );
              return {
                label: parts[0],
                lat: Number(parts[1]),
                lon: Number(parts[2]),
              };
            });
          await api(url + "/walk", { revision: walk?.revision || 0, points });
        } else if (f.hasAttribute("data-details")) {
          await api(url + "/logistics", {
            room: params.has("room"),
            parking: params.has("parking"),
            pickup: params.get("pickup"),
            port: params.get("port"),
            dock_ready: params.has("dock_ready"),
            revision: info.revision || 0,
          });
        } else if (f.dataset.fix) {
          await api(url + "/" + f.dataset.fix + "/correct", {
            body: params.get("body"),
          });
        } else {
          const kind = params.get("kind");
          const parent = f.dataset.vote
            ? Number(f.dataset.vote)
            : kind === "answer"
              ? Number(params.get("parent"))
              : null;
          const body = f.dataset.vote ? kinds[kind] : params.get("body");
          f.dataset.token ||= key();
          await api(url, { token: f.dataset.token, kind, body, parent });
        }
        await load(panel, id);
      } catch (err) {
        f.querySelector('[role="alert"]').textContent = err.message;
      } finally {
        b.disabled = false;
      }
    };
  }
  function guide(output, rows) {
    for (const row of rows) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "soft";
      b.textContent = "Встреча · " + row.reference + " · " + row.initial;
      b.onclick = async () => {
        const body = prompt(
          "Сообщение о встрече только для брони " + row.reference,
        );
        if (!body?.trim()) return;
        b.disabled = true;
        try {
          await api("trip/dialog/" + row.dialog_id, {
            token: key(),
            kind: "notice",
            body,
          });
          toast("Сообщение передано");
        } catch (err) {
          toast(err.message);
        } finally {
          b.disabled = false;
        }
      };
      output.append(b);
    }
  }
  return { load, guide };
})();
