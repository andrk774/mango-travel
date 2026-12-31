"use strict";
// Staff enter supplier information. Traveller inputs live only in this view.
const Family = (() => {
  const labels = {
    beds: "Основные кровати, мест",
    sofas: "Диваны, мест",
    extra: "Дополнительные места",
    desk: "Рабочий стол",
    sockets: "Розетки",
    internet: "Подключение к интернету",
    poolFrom: "Бассейн работает с",
    poolTo: "Бассейн работает по",
    clubFrom: "Детский клуб с",
    clubTo: "Детский клуб по",
    meals: "Часы приёмов пищи",
    roomMax: "Максимум гостей в одном семейном номере",
    roomKids: "Из них не более детей",
    mealPlan: "Подтверждённый тариф питания, например Без питания",
    breakfast: "Начало завтрака",
    earlyAt: "Подача раннего завтрака в день экскурсии",
    early: "Условия раннего завтрака",
    pets: "Разрешённые виды животных через запятую",
    petKg: "Предельный вес одного питомца, кг",
    petCount: "Питомцев на номер",
    move: "Смена гостиницы, дни выезда через запятую",
    arrival: "Прибытие в отель",
    checkin: "Начало заселения",
    storage: "Камера хранения",
    walks: "Минуты ходьбы между местами отдыха через запятую",
    sign: "Язык жестового перевода",
    sessions: "Даты перевода через запятую, ГГГГ-ММ-ДД",
    sounds: "Громкие звуки",
    flashes: "Мигающий свет",
    tracks: "Грунтовые тропы",
    narrow: "Узкие участки",
    parking: "Хранение колясок",
    seats: "Детские стульчики",
    warming: "Подогрев питания",
    kitchen: "Доступ к кухне",
    tripName: "Семейная экскурсия или аттракцион",
    tripDay: "День поездки",
    from: "Начало экскурсии",
    to: "Окончание экскурсии",
    age: "Минимальный возраст, лет",
    height: "Минимальный рост, см",
    exit: "Где можно завершить прогулку раньше",
    challenge: "Задание для ребёнка на маршруте",
    source: "Источник сведений",
    checked: "Дата подтверждения",
  };
  const nums = [
    "roomMax",
    "roomKids",
    "beds",
    "sofas",
    "extra",
    "petKg",
    "petCount",
    "tripDay",
    "age",
    "height",
  ];
  const times = ["arrival", "checkin", "breakfast", "earlyAt", "from", "to"];
  const dates = ["poolFrom", "poolTo", "clubFrom", "clubTo", "checked"];
  function editor(t) {
    const props = t.family || {};
    return `<details class="mt-fields"><summary>Условия отеля и семейная программа</summary>
      <small>Заполняйте только проверенные сведения. Укажите источник и дату. Время местное в пределах одного дня. Неизвестные поля оставьте пустыми.</small>
      <div class="mt-window">${Object.entries(labels)
        .map(([name, label]) =>
          input(
            label,
            "hotel_" + name,
            props[name] ?? "",
            nums.includes(name)
              ? "type=number min=0 max=1000"
              : times.includes(name)
                ? "type=time"
                : dates.includes(name)
                  ? "type=date"
                  : "maxlength=300",
          ),
        )
        .join("")}</div></details>`;
  }
  function read(v) {
    const item = {};
    for (const name of Object.keys(labels)) {
      const key = "hotel_" + name,
        value = String(v[key] ?? "").trim();
      if (value !== "")
        item[name] = nums.includes(name) ? Number(value) : value;
      delete v[key];
    }
    return item;
  }
  function match(p, f) {
    if (!f.pet) return true;
    return (
      !!p?.pets
        ?.split(",")
        .map((x) => norm(x.trim()))
        .includes(norm(f.pet)) &&
      Number(f.mass) <= p.petKg &&
      Number(f.pets) <= p.petCount
    );
  }
  function panel(t) {
    const p = t.family || {};
    const facts = Object.entries(labels).filter(([k]) => Object.hasOwn(p, k));
    if (!facts.length) return "";
    return `<details class="mt-planner" id="family"><summary>Условия отеля и семейная программа</summary>
      <p>Сведения относятся к описанному варианту размещения. Отсутствующие условия уточняйте у оператора.</p>
      <div class="mt-window">${facts.map(([k, label]) => `<div><small>${label}</small><br>${esc(p[k])}</div>`).join("")}</div>
      ${
        p.tripName
          ? `<p>Для сравнения с условиями экскурсии. Данные ребёнка остаются на этой странице.</p><div class="mt-window">
      ${p.age != null ? input("Дата рождения", "localDOB", "", "type=date autocomplete=off") : ""}
      ${p.height != null ? input("Рост, см", "localHeight", "", "type=number min=1 max=260 autocomplete=off") : ""}
      ${p.from ? input("Начало дневного сна", "napStart", "", "type=time") + input("Конец дневного сна", "napEnd", "", "type=time") : ""}</div>`
          : ""
      }
      ${p.arrival && p.checkin ? `<p>Прибытие ${esc(p.arrival)} · заселение с ${esc(p.checkin)} · хранение — ${esc(p.storage || "нет данных")}</p><svg viewBox="0 0 300 40" role="img" aria-label="Ожидание заселения по местному времени"><path d="M10 16H290" stroke="#cacbcf" stroke-width="10"/><path d="M${10 + (minutes(p.arrival) * 280) / 1440} 16 H${10 + (Math.max(minutes(p.arrival), minutes(p.checkin)) * 280) / 1440}" stroke="#ad4916" stroke-width="10"/>${[0, 6, 12, 18, 24].map((h) => `<text x="${10 + (280 * h) / 24}" y="38" text-anchor="middle" font-size="12">${h}</text>`).join("")}</svg>` : ""}
      <div id="conditions" aria-live="polite"></div></details>`;
  }
  const shift = (start, n) =>
    new Date(Date.parse(start) + n * 86400000).toISOString().slice(0, 10);
  const minutes = (time) => +time.slice(0, 2) * 60 + +time.slice(3);
  function check(p, start, nights, user) {
    const result = [];
    if (p.walks)
      result.push(
        "Без остановки для отдыха до " +
          Math.max(...p.walks.split(",").map(Number)) +
          " мин",
      );
    if (p.arrival && p.checkin)
      result.push(
        "Ожидание до начала заселения · " +
          Math.max(0, minutes(p.checkin) - minutes(p.arrival)) +
          " мин",
      );
    if (!start) return result;
    const end = shift(start, nights);
    for (const [name, label] of [
      ["pool", "Бассейн"],
      ["club", "Детский клуб"],
    ]) {
      const a = p[name + "From"],
        b = p[name + "To"];
      if (a && b)
        result.push(
          label +
            " · " +
            (b < start || a > end
              ? "закрыт на весь срок"
              : a <= start && b >= end
                ? "работает весь срок"
                : "работает часть поездки"),
        );
    }
    if (p.move)
      for (const n of p.move.split(","))
        result.push(
          shift(start, Number(n) - 1) +
            " · смена отеля, освободить номер и забрать вещи",
        );
    if (p.tripName) {
      const date = shift(start, p.tripDay - 1);
      result.push(p.tripName + " · " + date);
      if (p.from && (p.breakfast || p.earlyAt)) {
        for (const k of ["breakfast", "earlyAt"])
          if (p[k]) {
            const gap = minutes(p.from) - minutes(p[k]);
            result.push(
              (k === "breakfast" ? "Завтрак" : "Ранний завтрак") +
                " · " +
                p[k] +
                " · " +
                (gap > 0
                  ? gap + " мин до экскурсии"
                  : "не успеть до начала экскурсии"),
            );
          }
      }
      if (p.age != null && user.localDOB) {
        const born = user.localDOB;
        const age =
          Number(date.slice(0, 4)) -
          Number(born.slice(0, 4)) -
          Number(date.slice(5) < born.slice(5));
        result.push(
          born > date
            ? "Проверьте дату рождения"
            : "Возраст в день экскурсии · " +
                age +
                " лет. " +
                (age >= p.age ? "Подходит по возрасту" : "Младше ограничения"),
        );
      }
      if (p.height != null && user.localHeight) {
        const n = +user.localHeight;
        result.push(
          n < 1 || n > 260
            ? "Проверьте рост"
            : n >= p.height
              ? "Подходит по росту"
              : "Рост ниже ограничения",
        );
      }
      if (p.from && user.napStart && user.napEnd)
        result.push(
          user.napStart >= user.napEnd
            ? "Проверьте интервал сна"
            : p.from < user.napEnd && p.to > user.napStart
              ? "Экскурсия пересекается с дневным сном"
              : "Сон и экскурсия не пересекаются",
        );
    }
    return result;
  }
  function update(t, start) {
    const panel = $("#family");
    if (!panel) return;
    const draw = () => {
      const user = Object.fromEntries(
        [...panel.querySelectorAll("input")].map((i) => [i.name, i.value]),
      );
      $("#conditions").innerHTML = check(t.family, start, t.nights, user)
        .map((s) => "<p>" + esc(s) + "</p>")
        .join("");
    };
    panel.oninput = draw;
    draw();
  }
  return { editor, read, match, panel, check, update };
})();
