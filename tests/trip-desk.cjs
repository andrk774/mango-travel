"use strict";
const assert = require("node:assert/strict");
const { sheets, initial } = require("../public/trip-desk.js");
function calc(key, change = () => {}) {
  const data = initial(key);
  change(data);
  return sheets.get(key).calculate(data).join("\n");
}
for (const [key, s] of sheets)
  assert.doesNotMatch(calc(key), /undefined|NaN|Infinity/, s.title);
assert.match(calc("packing"), /А · 15 кг/);
assert.match(calc("packing"), /Переходник · Б · Верхний/);
const packed = calc("packing", (x) => {
  x.stuff[0].weight = 7;
  x.stuff[1].weight = 14;
});
assert.match(packed, /Туда · всего 40 кг · перевес 4 кг/);
assert.match(
  calc("packing", (x) => {
    x.stuff[0].weight = 5;
    x.stuff[1].weight = 0;
  }),
  /Обратно · всего 20 кг · перевес 3 кг/,
);
assert.match(
  calc("packing", (x) => {
    x.bags[0].size = "50х42х10";
  }),
  /Туда · А · не входит/,
);
assert.match(
  calc("packing", (x) => {
    x.stuff[0].move = 2;
  }),
  /всего 17.1 кг/,
);
assert.match(
  calc("packing", (x) => {
    x.stuff[0].early = true;
  }),
  /недоступно/,
);
assert.doesNotMatch(
  calc("packing", (x) => {
    x.stuff[0].weight = null;
  }),
  /перевес/,
);
assert.match(
  calc("packing", (x) => {
    x.stuff[0].spent = 1;
    x.stuff[1].buy = 2;
  }),
  /Обратно · всего 13.3 кг/,
);
assert.match(calc("packing"), /сушку · 5/);
const camp = calc("camp");
for (const part of [
  "растяжки",
  "09-10 · Озеро · сезон закрыт",
  "опоздание 30",
  "мусор — Бор",
  "600 м",
  "Бор · выберите",
  "Бор · доступна сушка",
  "09-08 · Озеро · Вода, душ, зарядка · въезд до 20:00 · тишина 22–08 · костёр недоступен",
])
  assert.ok(camp.includes(part), part);
assert.doesNotMatch(camp, /Озеро · доступна сушка|Бор · Вода, душ/);
assert.match(
  calc("sky"),
  /Темнота · 60 мин\n22:00–22:30 · Луна над горизонтом\n22:30–23:00 · без Луны/,
);
for (const part of [
  "11.08.2028",
  "2025-06-12",
  "наблюдение не подтверждено",
  "Купол",
])
  assert.ok(calc("sky").includes(part));
assert.match(
  calc("sky", (x) => {
    x.white = true;
  }),
  /Нет доступной/,
);
assert.match(
  calc("sky", (x) => {
    x.trees = "Восток";
  }),
  /закрыт/,
);
assert.doesNotMatch(
  calc("sky", (x) => {
    x.bus = "22:40";
  }),
  /Купол/,
);
assert.match(calc("ski"), /Прибытие · 15:10/);
assert.match(
  calc("ski", (x) => {
    x.paths[0].open = false;
  }),
  /Нет доступного маршрута/,
);
assert.match(
  calc("ski", (x) => {
    x.to = "Пик";
    x.pass = "А,Б";
  }),
  /Нет доступного маршрута/,
);
assert.doesNotMatch(
  calc("ski", (x) => {
    x.date = "2028-01-06";
  }),
  /Прибытие|Общая встреча/,
);
for (const part of [
  "по 2028-01-07",
  "урок с 2028-01-07",
  "за границей",
  "сбор Кафе",
  "Общая встреча · Кафе",
  "Недоступная точка · Пик",
  "Синий · Начальный",
  "Синий · Средний",
])
  assert.ok(calc("ski").includes(part));
assert.doesNotMatch(calc("ski"), /09:55/);
for (const part of [
  "Билет в 16:15",
  "не хватает 7",
  "Входы · 1, 2",
  "штатив",
  "не подходит",
  "Небо → Дождь",
  "билет недействителен",
])
  assert.ok(calc("festival").includes(part));
assert.match(
  calc("festival", (x) => {
    x.shows[1].start = "18:45";
  }),
  /18:45–19:00 · 15 мин/,
);
assert.doesNotMatch(
  calc("festival", (x) => {
    x.shows[0].cancel = true;
  }),
  /Море/,
);
assert.match(
  calc("festival", (x) => {
    x.queue = 0;
  }),
  /Успеваете/,
);
for (const part of [
  "Уточните получение",
  "явка 08:50",
  "старт 09:20",
  "Арена",
  "Площадь · 18:16",
  "Встреча у публичного выхода",
  "После".toLowerCase(),
])
  assert.ok(calc("race").includes(part));
assert.doesNotMatch(calc("race"), /Стадион|Допуск/);
assert.match(
  calc("race", (x) => {
    x.duration = 170;
  }),
  /закроется/,
);
for (const part of [
  "часы · 15",
  "Нужен тест",
  "не подтверждена",
  "практика 30",
  "Парк · № 5",
  "не хватает 10",
  "Клуб · с ведущим",
  "How much",
  "Конфликт",
])
  assert.ok(calc("course").includes(part));
for (const part of [
  "перевес 1 кг",
  "2 · Восток · нужно подтверждение",
  "Транзит · Б",
  "Назначение · А",
  "истечёт",
  "выход из транзита",
  "не хватает мест",
  "09:30 · регистрация закрыта",
  "получить контейнер к 19:00",
  "45×30×25 см",
])
  assert.ok(calc("pets").includes(part));
assert.match(
  calc("pets", (x) => {
    x.legs[0].company = "Север";
  }),
  /Север · нужно подтверждение/,
);
console.log(sheets.size, "trip worksheets passed");
