const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const assert = require("node:assert/strict");
const planner = runInNewContext(
  readFileSync(__dirname + "/../public/planner.js", "utf8") + "\ntripPlanner",
  { norm: (s) => s.toLowerCase() },
);
const tour = {
  nights: 2,
  cityDays: { "2028-02-28": { 0: "Псков" } },
  program: "Псков\nСанкт-Петербург\nМосква",
};
const fits = (opts) =>
  planner.fits(
    tour,
    "2028-02-28",
    planner.parse({ maxWork: "", city: "", ...opts }),
  );
assert.ok(fits({ startA: "2028-02-28", endA: "2028-03-01" }));
assert.ok(!fits({ startA: "2028-02-28", endA: "2028-02-29" }));
assert.ok(
  fits({
    startB: "2028-02-28",
    endB: "2028-03-01",
    startA: "2027-02-01",
    endA: "2027-03-01",
  }),
);
assert.ok(!fits({ exclude: "2028-02-29" }));
assert.throws(() => fits({ exclude: "2027-02-29" }));
assert.ok(!fits({ maxWork: "2" }));
assert.ok(fits({ maxWork: "2", daysOff: "2028-02-29" }));
assert.ok(!fits({ season: "2" }));
assert.ok(fits({ season: "1", city: "псков", eventDate: "2028-02-28" }));
assert.ok(!fits({ city: "Санкт-Петербург", eventDate: "2028-02-29" }));
assert.ok(!fits({ city: "Москва", eventDate: "2028-02-29" }));
console.log(
  "PASS calendar, leap year, rest days, season, dates, itinerary text",
);
const family = runInNewContext(
  readFileSync(__dirname + "/../public/family.js", "utf8") + "\nFamily",
  { norm: (s) => s.toLowerCase() },
);
const hotel = {
  pets: "Кошка, собака",
  petKg: 7,
  petCount: 2,
  from: "13:15",
  to: "14:30",
  tripName: "Парк",
  tripDay: 2,
  arrival: "10:15",
  checkin: "12:00",
  walks: "20, 40",
  move: "2",
  age: 10,
};
assert.ok(family.match(hotel, { pet: "кошка", mass: 7, pets: 2 }));
assert.ok(!family.match(hotel, { pet: "кошка", mass: 7.1, pets: 2 }));
assert.ok(!family.match(hotel, { pet: "собака", mass: 3, pets: 3 }));
const notes = family
  .check(hotel, "2027-04-25", 3, {
    localDOB: "2017-04-27",
    napStart: "13:00",
    napEnd: "14:20",
  })
  .join();
for (const word of [
  "105 мин",
  "40 мин",
  "2027-04-26",
  "Младше",
  "пересекается",
])
  assert.ok(notes.includes(word));
const it = runInNewContext(
  readFileSync(__dirname + "/../public/itinerary.js", "utf8") + "\nItinerary",
);
const segment = {
  land: "2027-05-12T21:00",
  leave: "2027-05-12T23:00",
  bags: "20",
  registration: "40",
  walk: "80",
  minimum: "130",
  authority: "Аэропорт",
  inAirport: "svo",
  outAirport: "DME",
  how: "Автобус",
  inTerminal: "A",
  outTerminal: "B",
  separate: true,
  luggageA: "8 кг",
  luggageB: "5 кг",
  busWalk: "15",
  shuttle: "2027-05-12T21:30",
  firstBus: "2027-05-13T05:00",
  lastBus: "2027-05-13T00:20",
  rail: "90",
  changes: "2",
  taxi: "65",
};
const checks = it.connection(segment).join();
for (const item of [
  "Смена аэропорта",
  "A → B",
  "Автобус",
  "Раздельные билеты",
  "Меньше",
  "8 кг",
  "5 кг",
  "Нет запаса",
  "Риск",
  "280 мин",
  "Разница 25",
])
  assert.ok(checks.includes(item), item);
assert.throws(() => it.connection({ ...segment, authority: "" }));
assert.throws(() => it.connection({ ...segment, leave: segment.land }));
const walk = it
  .stroll({
    place: "Выход Б",
    water: "Фонтан",
    checked: "2026-05-01",
    local: "Park",
    words: "Where?",
    work: "1 2 3",
    start: "2026-05-10T17:30",
    meet: "2026-05-10T19:30",
    sunset: "2026-05-10T18:35",
    out: "25",
    back: "20",
    visit: "40",
  })
  .join();
for (const item of [
  "Выходной",
  "Фонтан",
  "Выход Б",
  "Park",
  "после захода",
  "35 мин",
])
  assert.ok(walk.includes(item));
console.log(
  "PASS transfer, minimum, overnight break, baggage, meeting time, sunset",
);
{
  const family = runInNewContext(
    readFileSync(__dirname + "/../public/family.js", "utf8") + "\nFamily",
    { esc: String, input: () => "" },
  );
  let hotel = {
    arrival: "09:00",
    checkin: "12:00",
    storage: "В холле",
    tripName: "Залив",
    tripDay: 1,
    from: "06:00",
    to: "11:00",
    breakfast: "07:00",
    earlyAt: "05:15",
  };
  const notes = family.check(hotel, "2027-02-01", 3, {}).join();
  assert.ok(
    notes.includes("45 мин до экскурсии") &&
      notes.includes("не успеть") &&
      notes.includes("180 мин"),
  );
  assert.ok(family.panel({ family: hotel }).includes("<svg"));
  const walk = runInNewContext(
    readFileSync(__dirname + "/../public/walk.js", "utf8") + "\nWalkGuide",
    { esc: String },
  );
  const shared = { lat: 1, lon: 2, label: "Центр" },
    other = { lat: 2, lon: 3, label: "Берег" };
  const items = [
    { t: { title: "А", points: [shared] } },
    { t: { title: "Б", points: [shared, other] } },
  ];
  assert.ok(walk.compare(items, false).includes("Центр · общая"));
  assert.ok(walk.compare(items, true).includes("Берег · различается"));
  assert.ok(!walk.compare(items, true).includes("Центр"));
  assert.equal(walk.sunset("2027-06-21", { lat: 79, lon: 33 }, "UTC"), null);
  const sun = walk.sunset(
    "2027-06-21",
    { lat: 55.75, lon: 37.61 },
    "Europe/Moscow",
  );
  assert.ok(sun >= "21:12" && sun <= "21:24", sun);
}
assert.equal(
  planner.accommodation({ family: { roomMax: 4, roomKids: 1 } }, 4, 2),
  false,
);
assert.equal(
  planner.accommodation({ family: { roomMax: 4, roomKids: 2 } }, 4, 2),
  true,
);
assert.equal(planner.accommodation({}, 4, 2), null);
