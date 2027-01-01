const { pack, review, flags } = require("../public/localization.js");
const test = require("node:test"),
  assert = require("node:assert/strict");
test("Travel export whitelist, re-ordering, stale programme, locked codes and exceptions", () => {
  const t = {
    id: 5,
    passport: "SECRET",
    country: "Алтай",
    includes: "Трансфер не включён",
    program: "Гора\nРека",
    title: "Тур",
    price: 600,
  };
  const p = pack(t, ["includes", "program"]);
  assert(!JSON.stringify(p).includes("SECRET"));
  const file = {
    ...p,
    format: "MangoTravel/Review1",
    rows: p.rows.map((r) => ({ ...r, target: r.source })).reverse(),
  };
  let r = review(t, file);
  assert(r.rows.every((v) => !v.errors.length));
  assert(!r.ready);
  assert(r.missing.includes("cancellation"));
  t.program = "Привал\nРека";
  assert(
    review(t, file).rows.some((v) => v.errors.includes("Редакция изменилась")),
  );
  assert(flags("Трансфер не включён", "Transfer included", []).length);
  assert(!flags("Трансфер не включён", "Transfer not included", []).length);
  assert(flags("1 500 ₽", "1500 EUR", []).length);
  assert(flags("SU441", "SU442", ["SU441"]).length);
  assert(flags("90 минут", "two hours", []).length);
  assert.equal(flags("90 минут", "1.5 hours", []).length, 0);
  assert.throws(() => review({ ...t, id: 2 }, file));
  assert.throws(() =>
    review(t, { ...file, rows: [file.rows[0], file.rows[0]] }),
  );
});

test("Перемещение неизменённых экскурсий не теряет переводы", () => {
  const t = { id: 4, program: "Храм\nОзеро" };
  const p = pack(t, ["program"]);
  const r = review(
    { ...t, program: "Озеро\nХрам" },
    {
      ...p,
      format: "MangoTravel/Review1",
      rows: p.rows.map((row) => ({
        ...row,
        target: row.source === "Храм" ? "Temple" : "Lake",
      })),
    },
  );
  assert.deepEqual(
    r.rows.map((row) => [row.id, row.target]),
    [
      ["program.1", "Temple"],
      ["program.0", "Lake"],
    ],
  );
  assert(!r.ready);
  assert(r.rows.every((row) => !row.errors.length));
});
