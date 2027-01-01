"use strict";
const { sheets, initial } = require("../public/trip-desk");
require("../public/trip-office");
const assert = require("node:assert/strict");
function run(key, change = () => {}) {
  const name = "office-" + key,
    d = initial(name);
  change(d);
  return sheets.get(name).calculate(d);
}
const text = (...args) => run(...args).join("\n");
const check = (key, parts) => {
  for (const part of parts) assert.ok(text(key).includes(part), part);
};
check("rooms", [
  "без обмена",
  "А · этаж 1 · 101",
  "Б · этаж 2 · 101",
  "Г2 · нет подтверждения",
  "Дежурный · А1",
  "Оплаченных пустых · 1",
]);
assert.doesNotMatch(run("rooms").print.join(" "), /Г2|Дежурный/);
assert.throws(() => run("rooms", (x) => (x.stays[1].id = "Г1")), /повторное/);
assert.doesNotThrow(() =>
  run("rooms", (x) => {
    x.stays[1].id = "Г1";
    x.stays[0].end = "2028-06-02";
    x.stays[1].start = "2028-06-02";
    x.stays[1].end = "2028-06-03";
  }),
);
assert.match(
  text("rooms", (x) => (x.stays[1].access = true)),
  /доступный/,
);
assert.match(
  text("rooms", (x) => {
    for (let i = 0; i < 40; i++) {
      x.rooms.push({ ...x.rooms[0], id: String(i) });
      x.stays.push({ ...x.stays[0], id: String(i), room: String(i) });
    }
  }),
  /очередей к стойке 3/,
);
check("guide", [
  "не хватает 15",
  "наставник 11:00–11:20",
  "рассказ 45",
  "далее Иван и Елена",
  "передатчиков 2".replace("п", "П"),
  "пересмотреть",
  "неизвестен",
]);
assert.match(
  text("guide", (x) => (x.valid = "2028-05-01")),
  /Нужен допуск/,
);
const guideActions = run("guide", (x) => (x.travel = 15)).actions;
for (const name of [
  "Зарезервировать команду на сервере",
  "Прочитать ограничения площадки",
  "Записать отчёт по коду",
  "Отменить назначение по коду",
  "Открыть отчёт гида по коду",
])
  assert.equal(typeof guideActions[name], "function");
check("agency", [
  "Комиссия · 400 ₽",
  "Итого · 8500",
  "Вне базы · Сбор",
  "Сделок · 1",
  "На проверку · 2",
]);
const copy = run("agency", (x) => (x.agency = "Б")).print.join(" ");
assert.match(copy, /Лето.*7650/);
assert.doesNotMatch(copy, /Маршрут|Закупка|Комиссия|%/);
assert.match(
  text("agency", (x) => (x.guests = 1)),
  /Экскурсия · 8000[^]*решение руководителя/,
);
assert.match(
  text("agency", (x) => (x.date = "2028-03-15")),
  /Подтверждение невозможно/,
);
check("stay", ["Итого · 10000", "Ужин · включено"]);
assert.doesNotMatch(text("stay"), /возраст 11|Окно/);
assert.match(
  text("stay", (x) => (x.fixed = false)),
  /возраст 11/,
);
assert.match(
  text("stay", (x) => (x.leave = "16:00")),
  /после 15:00 · 4000 ₽ · смена/,
);
assert.doesNotThrow(() => run("stay", (x) => (x.rates[1].arrival = true)));
assert.throws(
  () => run("stay", (x) => (x.rates[1].closed = true)),
  /ограничение/,
);
assert.throws(
  () => run("stay", (x) => (x.minRule = "По проживанию")),
  /минимум/,
);
assert.throws(
  () =>
    run("stay", (x) => {
      x.start = "2028-02-29";
      x.end = "2028-03-01";
    }),
  /нет ставки/,
);
for (const [kind, value] of [
  ["Последняя", 5],
  ["Дешёвая", 2],
]) {
  assert.match(
    text("stay", (x) => {
      x.gift = kind;
      x.rates.forEach((r, i) => (r.rate = [3, 2, 5][i]));
    }),
    new RegExp("Подарок · " + value),
  );
}
check("tax", [
  "700 RUB · на месте",
  "Итого 20 EUR · к оплате на месте 0",
  "при льготе 0",
  "Справочник А",
]);
assert.match(
  text("tax", (x) => (x.stays[0].reception = 820)),
  /расхождение 120/,
);
assert.match(
  text("tax", (x) => (x.stays[0].actual = "2028-04-06")),
  /Корректировка · -200 RUB/,
);
assert.throws(
  () => run("tax", (x) => x.rules.push({ ...x.rules[0] })),
  /приоритет/,
);
check("conference", [
  "мест 70",
  "Проектор · Юг · 11:40",
  "ждёт назначения",
  "продление 30 мин",
  "Спикеру · Доклад",
]);
assert.doesNotMatch(text("conference"), /Спикеру · Репетиция/);
assert.deepEqual(run("conference").print, ["Временный бейдж", "Участник 12"]);
assert.match(
  text("conference", (x) => (x.layout = "Круглые столы")),
  /дефицит 8/,
);
assert.throws(
  () => run("conference", (x) => (x.slots[1].start = "14:00")),
  /пересечение/,
);
assert.throws(
  () =>
    run("conference", (x) => {
      x.slots[1].room = "Б";
      x.slots[1].chosen = true;
      x.slots[1].start = "13:00";
    }),
  /одно/,
);
check("report", [
  "Компания · 2",
  "По 5 раб. дн.",
  "до ответа 45",
  "более недели",
  "без причины",
  "Центр · нет данных",
  "8 ч",
  "2028-06 · 1",
]);
assert.doesNotMatch(run("report").print.join(" "), /2028|Компания/);
assert.match(
  text("report", (x) => (x.actual = false)),
  /2028-05 · 1/,
);
assert.match(
  text("report", (x) => {
    x.leads.push(
      { ...x.leads[0], id: "З3", departure: "2028-06-12" },
      { ...x.leads[0], id: "З4", status: "Отменён", departure: "2028-06-10" },
    );
  }),
  /завершёнными 10/,
);
assert.doesNotMatch(text("feed"), /05-02/);
assert.match(
  text("feed", (x) => (x.date = "2028-05-06")),
  /на дату · 12000/,
);

assert.match(
  text("rooms", (x) => {
    x.moveFrom = "А";
    x.moveTo = "Б";
  }),
  /Г1 · нужен доступный этаж/,
);
assert.match(
  text("guide"),
  /Русский · один передатчик и 15[^]*Английский · один передатчик и 10/,
);
assert.match(
  text("stay", (x) => {
    x.discount = 50;
    x.childAge = 11;
  }),
  /Итого · 5000/,
);
assert.match(
  text("stay", (x) => {
    x.discount = 50;
    x.childAge = 11;
    x.fixed = false;
  }),
  /Итого · 8500/,
);
assert.match(
  text("stay", (x) => {
    x.copy = true;
    x.start = "2029-09-07";
    x.end = "2029-09-10";
  }),
  /Итого · 10000/,
);
assert.throws(
  () =>
    run("stay", (x) => {
      x.copy = true;
      x.start = "2028-02-29";
      x.end = "2028-03-01";
    }),
  /нет ставки/,
);

// Assign 42 unique rooms, without counting roommates twice.
const waves = run("rooms", (x) => {
  x.rooms = Array.from({ length: 42 }, (_, i) => ({
    ...x.rooms[0],
    id: "R" + (i + 1),
    number: String(101 + i),
  }));
  x.stays = x.rooms.map((r, i) => ({
    ...x.stays[0],
    id: "P" + (i + 1),
    room: r.id,
  }));
  x.stays.push({ ...x.stays[0], id: "Roommate" });
  x.checkIn = "23:35";
  x.interval = 15;
});
const schedule = waves.filter((line) => line.includes(" · приём "));
assert.equal(schedule.length, 3);
assert.match(schedule[0], /2028-06-01 · 23:35 · приём 1 · комнаты R1,/);
assert.match(schedule[1], /2028-06-01 · 23:50 · приём 2 · комнаты R16,/);
assert.match(schedule[2], /2028-06-02 · 00:05 · приём 3 · комнаты R31,/);
const batches = schedule.map((line) => line.split("комнаты ")[1].split(", "));
assert.deepEqual(
  batches.map((r) => r.length),
  [15, 15, 12],
);
assert.equal(new Set(batches.flat()).size, 42);
assert.deepEqual(waves.guestPrint, ["Стойка в холле"]);
assert.match(waves.print.join(" "), /Roommate/);
assert.match(waves.join(" "), /Дежурный · R1 · корпус А · этаж 1 · номер 101/);
assert.throws(() => run("rooms", (x) => (x.interval = 0)), /интервал/);

// Use first manual answer by lead, tracking active time while there is only an autoreply.
const waiting = (mutate) =>
  text("report", (x) => {
    x.leads = [
      { ...x.leads[2], status: "В работе", response: "", replied: "" },
    ];
    x.date = "2028-05-02";
    x.asOf = "10:30";
    mutate(x);
  });
assert.match(
  waiting(() => {}),
  /без ответа сотрудника[^\n]+30 раб. мин/,
);
assert.match(
  waiting((x) => (x.asOf = "11:05")),
  /без ответа сотрудника[^\n]+65 раб. мин/,
);
assert.match(
  waiting((x) => {
    x.date = "2028-05-08";
    x.asOf = "10:00";
  }),
  /без ответа сотрудника[^\n]+2160 раб. мин/,
);
assert.match(
  waiting((x) => {
    x.leads.push({
      ...x.leads[0],
      auto: false,
      response: x.date,
      replied: "11:00",
    });
  }),
  /без ответа сотрудника[^\n]+30 раб. мин/,
);
assert.match(
  waiting((x) => {
    x.leads.push({
      ...x.leads[0],
      auto: false,
      response: x.date,
      replied: "10:15",
    });
    x.leads.push({
      ...x.leads[0],
      auto: false,
      response: x.date,
      replied: "10:29",
    });
  }),
  /до ответа 15 раб. мин/,
);
assert.throws(
  () => waiting((x) => (x.leads[0].auto = false)),
  /ответ сотрудника/,
);
for (const [offered, label] of [
  ["2028-05-02", "более недели"],
  ["2028-05-03", "до недели"],
  ["2028-05-10", "в день предложения"],
]) {
  assert.ok(
    text("report", (x) => (x.leads[1].offered = offered)).includes(label),
  );
}
assert.throws(
  () => run("report", (x) => (x.leads[1].offered = "2028-05-12")),
  /предложения/,
);
console.log(
  "8 office sheets passed, including queue, guest print, reply clock and sales groups",
);
