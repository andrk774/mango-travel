"use strict";
// Traveller-owned timetable, never attached to the booking or to telemetry.
const Itinerary = (() => {
  const ask = (k, label, type = "text", attrs = "") =>
    field(
      label,
      `<input name="${k}" type="${type}" autocomplete="off" ${attrs}>`,
    );
  const num = (k, label) => ask(k, label, "number", "min=0 max=1440 step=1");
  const clock = (k, label) => ask(k, label, "datetime-local");
  function panel() {
    return `<details class="mt-planner" id="connection"><summary>Рассчитать дорогу и пересадку</summary>
      <p>Сверяйтесь с билетами и правилами аэропорта. Вводите все даты и время по одному часовому поясу устройства. Данные сохраняются только до закрытия или обновления страницы.</p>
      <form id="connectionPlan" autocomplete="off"><div class="mt-window">
      ${ask("inAirport", "Аэропорт прилёта (код IATA)", "text", 'pattern="[A-Za-z]{3}" maxlength=3')}
      ${ask("outAirport", "Аэропорт отправления (код IATA)", "text", 'pattern="[A-Za-z]{3}" maxlength=3')}
      ${clock("land", "Прилёт")}${clock("leave", "Отправление следующего рейса")}
      ${ask("inTerminal", "Терминал прибытия")}${ask("outTerminal", "Следующий терминал")}
      ${ask("how", "Как добраться до следующего терминала")}${num("walk", "Время перехода или переезда, мин")}
      ${num("minimum", "Минимум аэропорта для пересадки, мин")}${ask("authority", "Источник минимума и дата публикации")}
      ${ask("luggageA", "Первый рейс, ручная кладь (кг и размеры)")}${ask("luggageB", "Второй рейс, ручная кладь (кг и размеры)")}
      ${num("bags", "Получение багажа, мин")}${num("registration", "Новая регистрация, мин")}
      ${clock("shuttle", "Автобус или трансфер")}${num("busWalk", "Переход к остановке, мин")}
      ${clock("lastBus", "Последний автобус вечером")}${clock("firstBus", "Первый автобус утром")}
      ${num("rail", "До вокзала на транспорте, мин")}${num("changes", "Пересадок до вокзала")}
      ${num("taxi", "До вокзала на такси, мин")}</div>
      <label class="check"><input type="checkbox" name="separate"> Раздельные билеты</label>
      <p><button type="submit" class="primary">Проверить время</button></p>
      <div role="status" id="connectionReport"></div></form></details>
      <details class="mt-planner"><summary>Прогулка и встреча с группой</summary>
      <form id="strollPlan" autocomplete="off"><div class="mt-window">
      ${ask("place", "Ориентир для встречи")}${clock("start", "Выход на прогулку")}
      ${clock("meet", "Сбор группы")}${clock("sunset", "Заход солнца по местному прогнозу")}
      ${num("out", "Пешком до цели, мин")}${num("back", "Обратно, мин")}${num("visit", "Время на месте, мин")}
      ${ask("work", "Дни работы по расписанию (1–7 через пробел)", "text", 'placeholder="2 3 4 5 6 7"')}
      ${ask("water", "Где набрать питьевую воду")}${ask("checked", "Вода проверена", "date")}
      ${ask("local", "Название остановки на местном языке")}${ask("words", "Как спросить дорогу")}
      </div><p><button type="submit" class="primary">Показать план</button></p>
      <div role="status" id="strollReport"></div></form></details>`;
  }
  const interval = (a, b) => (Date.parse(b) - Date.parse(a)) / 60000;
  const asTime = (d) =>
    new Date(d).toLocaleString("ru-RU", {
      dateStyle: "short",
      timeStyle: "short",
    });
  function connection(d) {
    const rows = [];
    if (d.inAirport && d.outAirport) {
      const a = d.inAirport.toUpperCase(),
        b = d.outAirport.toUpperCase();
      rows.push(
        a === b ? "Один аэропорт · " + a : "Смена аэропорта · " + a + " → " + b,
      );
    }
    if (d.inTerminal || d.outTerminal || d.walk)
      rows.push(
        (d.inTerminal || "?") +
          " → " +
          (d.outTerminal || "?") +
          " · " +
          (d.how || "способ перехода не указан") +
          " · " +
          (d.walk || "?") +
          " мин",
      );
    if (d.separate)
      rows.push(
        "Раздельные билеты. Уточните необходимость получения багажа и новой регистрации. Для ненужного этапа введите 0.",
      );
    if (d.luggageA || d.luggageB)
      rows.push(
        "Ручная кладь · рейс 1 — " +
          (d.luggageA || "нет данных") +
          ", рейс 2 — " +
          (d.luggageB || "нет данных"),
      );
    if (d.land && d.leave) {
      const span = interval(d.land, d.leave);
      if (!(span > 0)) throw Error("Проверьте последовательность рейсов.");
      rows.push("Между рейсами · " + span + " мин");
      if (d.minimum) {
        if (!d.authority.trim())
          throw Error("Укажите источник минимального времени пересадки.");
        rows.push(
          (span < +d.minimum
            ? "Меньше указанного минимума"
            : "Минимум соблюдён") +
            " · " +
            d.minimum +
            " мин · " +
            d.authority,
        );
      }
      if (d.walk && d.bags && d.registration) {
        const diff = span - d.walk - d.bags - d.registration;
        rows.push(
          diff > 0
            ? "До вылета после указанных этапов · " + diff + " мин"
            : "Нет запаса после получения багажа, перехода и регистрации",
        );
      } else
        rows.push(
          "Не все затраты времени известны. Уточните проход контроля и закрытие выхода.",
        );
    }
    if (d.shuttle && d.land && d.busWalk && d.bags) {
      const margin = interval(d.land, d.shuttle) - d.busWalk - d.bags;
      rows.push(
        margin <= 0
          ? "Риск опоздания на трансфер"
          : "Запас до трансфера по введённым этапам · " + margin + " мин",
      );
    }
    if (d.firstBus && d.lastBus) {
      const night = interval(d.lastBus, d.firstBus);
      if (!(night > 0))
        throw Error("Проверьте даты последнего и первого рейсов.");
      rows.push("Ночной перерыв в движении · " + night + " мин");
    }
    if (d.rail && d.taxi)
      rows.push(
        "Транспорт · " +
          d.rail +
          " мин, пересадок " +
          (d.changes || "не указано") +
          ". Такси · " +
          d.taxi +
          " мин без пересадок. Разница " +
          Math.abs(d.rail - d.taxi) +
          " мин.",
      );
    if (!rows.length)
      throw Error("Заполните хотя бы одну пару полей для сравнения.");
    return rows;
  }
  function stroll(d) {
    const rows = [];
    if (d.place)
      rows.push(
        "Встретимся · " + d.place + (d.meet ? " · " + asTime(d.meet) : ""),
      );
    if (d.water && d.checked)
      rows.push("Вода · " + d.water + " · проверено " + d.checked);
    else if (d.water || d.checked)
      throw Error("Укажите точку воды и дату проверки.");
    if (d.local || d.words)
      rows.push([d.local, d.words].filter(Boolean).join(" · "));
    if (d.start && d.work) {
      const days = d.work.trim().split(/\s+/);
      if (!days.every((v) => /^[1-7]$/.test(v)))
        throw Error("Дни недели задаются числами от 1 до 7.");
      rows.push(
        days.includes(String(new Date(d.start).getDay() || 7))
          ? "Рабочий день по вашему расписанию"
          : "Выходной по вашему расписанию",
      );
    }
    if (d.start && d.visit && d.out && d.back) {
      const finish =
        Date.parse(d.start) + 60000 * (+d.visit + +d.out + +d.back);
      rows.push("Возвращение к месту встречи · " + asTime(finish));
      if (d.meet)
        rows.push(
          finish > Date.parse(d.meet)
            ? "Не успеваете к сбору"
            : "До сбора останется " +
                (Date.parse(d.meet) - finish) / 60000 +
                " мин",
        );
      if (d.sunset)
        rows.push(
          finish >= Date.parse(d.sunset)
            ? "Возвращение после захода солнца или на закате"
            : "Возвращение до захода солнца",
        );
    }
    if (!rows.length) throw Error("Заполните ориентир или данные прогулки.");
    return rows;
  }
  function bind() {
    for (const [name, calc] of [
      ["stroll", stroll],
      ["connection", connection],
    ]) {
      const f = $("#" + name + "Plan"),
        target = $("#" + name + "Report");
      if (!f) continue;
      f.oninput = () => target.replaceChildren();
      f.onsubmit = (e) => {
        e.preventDefault();
        try {
          const results = calc(Object.fromEntries(new FormData(f)));
          target.innerHTML = results
            .map((line) => `<p>${esc(line)}</p>`)
            .join("");
        } catch (error) {
          target.textContent = error.message;
        }
      };
    }
  }
  return { panel, bind, connection, stroll };
})();
