const assert = require("node:assert/strict");
const {
  cases,
  evaluate,
  assess,
  unroll,
  distance,
} = require("../public/route-checks");
const view = (key, params) =>
  Object.values(evaluate(key, params)).map((v) =>
    String(v).replaceAll("\u00a0", " "),
  );
for (const k in cases)
  assert(
    !view(k)
      .join()
      .match(/undefined|NaN|Infinity/),
  );
const train = view("train");
assert.match(train[0], /Казанский вокзал/);
assert.equal(train[1], "480 мин");
assert.match(train[2], /07:55/);
assert.equal(train[3], "Без смены вагона");
assert.deepEqual(
  view("train", {
    through: false,
    reverse: true,
    bed: true,
    luggage: true,
  }).slice(4, 8),
  [
    "120 мин и 340 мин",
    "8",
    "Пожелание · нижняя, требуется подтверждение",
    "Запросите место у перевозчика",
  ],
);
assert.throws(() => view("train", { through: false, gap: 500 }));
assert.deepEqual(view("bike"), [
  "№ 2 · нужен согласованный объезд",
  "№ 2–3 · 28 км",
  "40 км",
  "Асфальт · 12 км, гравий · 8 км, грунт · 20 км",
  "140 м",
  "130 м",
  "1, 3",
  "В этот день закрыта",
  "2",
  "24 мин, 16 мин, 40 мин",
]);
assert.throws(() => view("bike", { lengths: "10,5" }));
assert.equal(view("bike", { range: 28 })[1], "Нет");
assert.deepEqual(view("museum"), [
  "Вне срока · исключить из программы",
  "Невозможен · перенесите визит",
  "2",
  "5 000 ₽",
  "500 ₽",
  "У главного входа",
  "Только без вспышки",
  "Русский",
  "Итальянский",
]);
assert.equal(view("museum", { proof: true })[3], "4 500 ₽");
assert.deepEqual(view("pass"), ["1 500 ₽", "1 200 ₽", "3, 5"]);
const food = view("meal");
assert.match(food[0], /паёк/);
assert.equal(food[1], "Самостоятельно");
assert.match(food[2], /уточните у кухни/);
assert.match(food[3], /Закрыта/);
assert.match(food[4], /свяжитесь/);
assert.equal(food[5], "2028-02-01 · Вегетарианское · 2 порц.");
assert.equal(food.length, 6);
assert.equal(
  view("meal", { cancelled: true, lunch: true })[1],
  "Самостоятельно",
);
assert.equal(view("meal", { date: "2028-07-01" }).length, 7);
assert.deepEqual(view("car"), [
  "Недостаточный запас высоты",
  "2 · 1 000 ₽",
  "1 · 500 ₽",
  "1 200 ₽",
  "1 500 ₽",
  "По вашим данным подтверждён",
  "Не подтверждена",
  "Сначала согласуйте выезд",
  "Вне часов офиса · подтвердите ящик для ключей",
]);
assert.equal(view("car", { leave: "2028-06-11T00:00" })[1], "1 · 500 ₽");
assert.deepEqual(view("port").slice(0, 7), [
  "Порт изменился · заново подтвердите встречу",
  "2028-03-05 17:30",
  "2028-03-05 18:30",
  "0 мин",
  "180 мин",
  "5",
  "Место не подтверждено",
]);
assert.deepEqual(view("port", { tender: true, blocked: true }).slice(3, 5), [
  "20 мин",
  "160 мин",
]);
assert.match(view("port", { blocked: true })[7], /ограничен/);
assert.match(view("port")[8], /без береговых/);
assert.match(view("port")[9], /тариф/);
assert.deepEqual(view("fitting", { elsewhere: true }).slice(2), [
  "3 000 ₽",
  "500 ₽",
  "2 900 ₽",
]);
assert.equal(view("fitting")[0], "3");
const points = [
  { lat: 0, lon: 179 },
  { lat: 0, lon: -179 },
];
assert.deepEqual(unroll(points), [
  [0, 179],
  [0, 181],
]);
assert(Math.abs(distance(...points) - 222.39) < 0.01);
assert.match(assess({ points }, 10, 0), /ручная/);
assert.match(assess({ points }, 0, 179), /прямой/);
console.log(Object.keys(cases).length, "route checks and map geometry passed");
const { tracks, gpx } = require("../public/route-checks");
const tour = { points: [{ lat: 55, lon: 37 }] };
const first = {
  day: 1,
  closed: false,
  points: [
    { lat: 55, lon: 37 },
    { lat: 55, lon: 37.01 },
  ],
};
const last = {
  day: 1,
  closed: false,
  points: [
    { lat: 55.7, lon: 37 },
    { lat: 55.7, lon: 37.01 },
  ],
};
const second = {
  day: 2,
  closed: true,
  points: [
    { lat: 55.1, lon: 37 },
    { lat: 55.15, lon: 37.01 },
  ],
};
const [a, b] = tracks(tour, [first, last, second]);
assert(a.km > 1 && a.km < 2);
assert.equal(gpx(a).match(/<trkseg>/g).length, 2);
assert.throws(() => gpx(b, true), /объезд/);
assert.throws(
  () => tracks(tour, [{ ...second, detour: second.points }]),
  /повторяет/,
);
assert.throws(
  () =>
    tracks(tour, [{ ...last, points: [...last.points, { lat: 37, lon: 55 }] }]),
  /перепутаны оси/,
);
assert.throws(
  () =>
    tracks(tour, [{ ...last, points: [...last.points, { lat: 91, lon: 55 }] }]),
  /диапазоны/,
);
assert.throws(
  () =>
    tracks(tour, [{ ...last, points: [...last.points, { lat: 0, lon: 0 }] }]),
  /ручная/,
);
const [, detour] = tracks(tour, [
  first,
  {
    ...second,
    detour: [
      second.points[0],
      { lat: 55.12, lon: 37.08 },
      second.points.at(-1),
    ],
  },
]);
assert.throws(() => gpx(detour, false), /объезд/);
assert.doesNotMatch(gpx(detour, true), /55\.0000000/);
assert.match(gpx(detour, true), /55\.1200000/);
const sleeper = view("train", { through: false, hotel: true });
assert.match(sleeper[8], /120 мин \/ .*340 мин/);
assert.match(sleeper[9], /двойную/);
assert.equal(view("train", { night: "2028-02-28" })[8], "Нет пересечения");
const meals = view("mealplan", { removed: "2,2" });
assert.match(
  meals[1],
  /Завтрак включён · обед самостоятельно · экскурсия отменена$/,
);
assert.equal(meals[3], "борщ × 7 · плов × 2 · всего 9");
assert.match(meals[4], /закрыта/);
assert.match(meals[5], /открыта/);
const stops = view("roadbook");
assert.match(stops[0], /ограничен · 08:00–18:00/);
assert.match(stops[1], /^№ 3 · 135 мин · смена/);
assert.doesNotMatch(stops[1], /№ 4/);
assert.match(stops[2], /последняя/);
assert.match(
  view("roadbook", { arrival: "2028-07-04T18:00" })[0],
  /вне ограничения/,
);
assert.deepEqual(view("cabins"), [
  "мешает шлюпка",
  "сверху лифт · снизу сцена · рядом выход на палубу",
  "открытый",
  "Экскурсия отменена",
  "Экскурсия в плане",
]);
