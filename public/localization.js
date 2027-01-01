"use strict";
// Local editorial files. The catalogue never renders a translated string without a separate editorial decision.
const TourLanguages = (() => {
  const fields = {
    title: "Название",
    description: "Описание",
    program: "Программа",
    includes: "Включено",
    cancellation: "Отмена",
  };
  const ok = (v) => {
    if (!v) throw Error("Проверьте тур, структуру и объём перевода.");
  };
  function pack(t, chosen, locked = []) {
    ok(
      Number.isSafeInteger(t.id) &&
        Array.isArray(chosen) &&
        Array.isArray(locked) &&
        locked.length <= 100 &&
        locked.every(
          (k) => typeof k === "string" && k.length > 0 && k.length <= 40,
        ),
    );
    const rows = [];
    for (const f of Object.keys(fields)) {
      if (!chosen.includes(f)) continue;
      for (const [i, s] of String(t[f] || "")
        .split("\n")
        .entries())
        if (s.trim()) {
          ok(s.length <= 8000);
          rows.push({
            id: f + "." + i,
            source: s,
            locked: locked.filter((k) => s.includes(k)),
          });
        }
    }
    ok(rows.length && rows.length <= 200);
    return {
      format: "MangoTravel/Text1",
      tour: t.id,
      place: String(t.place || ""),
      region: String(t.region || t.country || ""),
      rows,
    };
  }
  function flags(s, v, locked) {
    const errors = [];
    const norm = (t) => t.normalize("NFKC").toLowerCase();
    const neg = (t) =>
      /(?:^|[^\p{L}])(?:не|нет|без|исключ[а-яё]*|отдельно|not|no|without|excludes?|excluded|extra)(?!\p{L})/u.test(
        norm(t),
      );
    if (neg(s) !== neg(v)) errors.push("Изменилось отрицание");
    const money = (t) =>
      Array.from(
        norm(t)
          .replace(/(\d)[ \u00a0](?=\d{3})/g, "$1")
          .matchAll(
            /(₽|€|\$|rub|eur|usd|руб(?:лей|ля|ль)?|евро|доллар[а-я]*)\s*([0-9]+(?:[.,]\d+)?)|([0-9]+(?:[.,]\d+)?)\s*(₽|€|\$|rub|eur|usd|руб(?:лей|ля|ль)?|евро|доллар[а-я]*)/gu,
          ),
        (m) => {
          const c = m[1] || m[4];
          return (
            Number((m[2] || m[3]).replace(",", ".")) +
            (/₽|руб|rub/.test(c) ? "RUB" : /€|eur|евро/.test(c) ? "EUR" : "USD")
          );
        },
      )
        .sort()
        .join();
    if (money(s) !== money(v)) errors.push("Сумма или валюта");
    const durations = (t) =>
      Array.from(
        norm(t).matchAll(
          /(\d+(?:[.,]\d+)?|one|two|three|один|два|три)\s*(минут[а-я]*|minutes?|mins?|hours?|час[а-я]*)/gu,
        ),
        (m) =>
          (({ one: 1, two: 2, three: 3, один: 1, два: 2, три: 3 })[m[1]] ||
            Number(m[1].replace(",", "."))) * (/час|hour/.test(m[2]) ? 60 : 1),
      )
        .sort()
        .join();
    if (durations(s) !== durations(v)) errors.push("Длительность");
    for (const k of locked)
      if (s.split(k).length !== v.split(k).length)
        errors.push("Защищённый код " + k);
    if (!v.trim()) errors.push("Нет перевода");
    return errors;
  }
  function review(t, p, locked = []) {
    ok(
      p?.format === "MangoTravel/Review1" &&
        p.tour === t.id &&
        Array.isArray(p.rows) &&
        p.rows.length > 0 &&
        p.rows.length <= 200,
    );
    const chosen = new Set(),
      seen = new Set();
    for (const r of p.rows) {
      ok(
        typeof r.id === "string" &&
          /^(title|description|program|includes|cancellation)\.\d+$/.test(
            r.id,
          ) &&
          !seen.has(r.id) &&
          typeof r.source === "string" &&
          typeof r.target === "string" &&
          r.target.length <= 8000 &&
          r.source.length <= 8000,
      );
      seen.add(r.id);
      chosen.add(r.id.split(".")[0]);
    }
    const current = pack(t, Object.keys(fields), locked);
    const byId = new Map(current.rows.map((r) => [r.id, r]));
    const matched = new Set();
    const rows = p.rows.map((r) => {
      let original = byId.get(r.id);
      if (r.id.startsWith("program.") && original?.source !== r.source) {
        const same = current.rows.filter(
          (c) => c.id.startsWith("program.") && c.source === r.source,
        );
        if (same.length === 1) original = same[0];
      }
      if (original) {
        ok(!matched.has(original.id));
        matched.add(original.id);
      }
      const protectedCodes = Array.isArray(r.locked) ? r.locked : [];
      ok(
        protectedCodes.length <= 100 &&
          protectedCodes.every(
            (x) => typeof x === "string" && x.length && x.length <= 40,
          ),
      );
      const keys = new Set([
        ...(original?.locked || []),
        ...protectedCodes,
        ...(r.source.match(/\b[A-Z]{2}\s?\d{2,5}\b/g) || []),
      ]);
      const errors = flags(r.source, r.target, keys);
      if (original?.source !== r.source) errors.push("Редакция изменилась");
      return {
        id: original?.id ?? r.id,
        source: r.source,
        target: r.target,
        locked: [...keys],
        errors,
      };
    });
    const missing = Object.keys(fields).filter(
      (f) =>
        !chosen.has(f) ||
        current.rows.some(
          (r) => r.id.startsWith(f + ".") && !matched.has(r.id),
        ),
    );
    return {
      rows,
      missing,
      ready: !missing.length && rows.every((r) => !r.errors.length),
    };
  }
  function bind(t) {
    const root = document.querySelector("#tourTranslation");
    if (!root) return;
    const el = (tag, text, parent = root) => {
      const e = document.createElement(tag);
      e.textContent = text;
      parent.append(e);
      return e;
    };
    el("summary", "Перевод · AI Workspace");
    el(
      "p",
      "Выберите публичные поля. Проверка по правилам для русского и английского. Результат остаётся черновиком в браузере.",
    );
    const options = [];
    for (const [k, label] of Object.entries(fields))
      if (t[k]) {
        const e = el("input", "", el("label", label));
        e.type = "checkbox";
        e.checked = true;
        options.push([k, e]);
      }
    const places = el(
      "textarea",
      "",
      el(
        "label",
        "Названия для редактора, по строке на пару. Формат — регион | оригинал | местное название",
      ),
    );
    const placeList = () =>
      places.value
        .split("\n")
        .filter((s) => s.trim())
        .map((s) => {
          const [region, original, local] = s.split("|").map((v) => v.trim());
          ok([region, original, local].every((v) => v && v.length <= 100));
          return { region, original, local };
        });
    const codes = el("input", "", el("label", "Сохранить коды через запятую"));
    const readCodes = () =>
      codes.value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    const button = el("button", "Выгрузить для перевода");
    button.type = "button";
    const file = el(
      "input",
      "",
      el("label", "Загрузить проверенный перевод из Workspace"),
    );
    file.type = "file";
    file.accept = ".json";
    const out = el("section", "");
    button.onclick = () => {
      try {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob(
            [
              JSON.stringify(
                {
                  ...pack(
                    t,
                    options.filter(([, e]) => e.checked).map(([k]) => k),
                    readCodes(),
                  ),
                  places: placeList(),
                },
                null,
                2,
              ),
            ],
            { type: "application/json" },
          ),
        );
        a.download = "tour-" + t.id + ".json";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      } catch (e) {
        out.textContent = e.message;
      }
    };
    file.onchange = async () => {
      out.replaceChildren();
      const f = file.files[0];
      if (!f) return;
      try {
        ok(f.size <= 1000000);
        const result = review(t, JSON.parse(await f.text()), readCodes());
        if (file.files[0] !== f || !file.isConnected) return;
        el(
          "p",
          result.ready
            ? "Готово к вычитке"
            : "Только черновик. " +
                (result.missing.length
                  ? "Не хватает разделов · " +
                    result.missing.map((k) => fields[k]).join(", ")
                  : ""),
          out,
        );
        for (const [k, name] of Object.entries(fields)) {
          const ready =
            !result.missing.includes(k) &&
            result.rows
              .filter((r) => r.id.startsWith(k + "."))
              .every((r) => !r.errors.length);
          el(
            "p",
            name + " · " + (ready ? "можно вычитать" : "на проверке"),
            out,
          );
        }
        const save = el("button", "Сохранить на проверку", out);
        save.type = "button";
        save.onclick = () => {
          const link = document.createElement("a");
          link.download = "review-" + t.id + ".json";
          link.href = URL.createObjectURL(
            new Blob(
              [
                JSON.stringify({
                  format: "MangoTravel/Review1",
                  tour: t.id,
                  rows: result.rows,
                  missing: result.missing,
                }),
              ],
              { type: "application/json" },
            ),
          );
          link.click();
          setTimeout(() => URL.revokeObjectURL(link.href), 5000);
        };
        for (const r of result.rows)
          el(
            "p",
            [r.id, r.source, r.target, r.errors.join(", ")].join(" · "),
            out,
          );
      } catch {
        out.textContent = "Файл не подходит к этому туру.";
      }
    };
  }
  return { bind, pack, flags, review };
})();
if (typeof module !== "undefined") module.exports = TourLanguages;
