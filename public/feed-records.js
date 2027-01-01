"use strict";
function feedRecords(root, catalog) {
  const tours = catalog.filter((t) => t.feed_key);
  if (!tours.length) {
    root.hidden = true;
    return;
  }
  function add(parent, tag, text = "") {
    const el = document.createElement(tag);
    el.textContent = text;
    parent.append(el);
    return el;
  }
  const date = (t) =>
    new Date(t * 1000).toLocaleString("ru", { timeZone: "UTC" });
  add(root, "summary", "Прайсы партнёров · график и временные цены");
  const select = add(add(root, "label", "Выберите тур поставщика"), "select");
  for (const t of tours)
    add(select, "option", t.title + " · " + t.feed_key).value = t.id;
  const content = add(root, "section");
  let token = 0;
  async function load(success = "") {
    const turn = ++token;
    const t = tours.find((r) => r.id === Number(select.value)),
      prefix = "admin/feeds/" + t.id + "/";
    content.textContent = "Загружаем…";
    try {
      const r = await api(prefix + "records");
      if (!root.isConnected || turn !== token) return;
      content.replaceChildren();
      const feedback = add(content, "p", success);
      feedback.setAttribute("role", "status");
      function form(title, action, fields, read) {
        const f = add(content, "form");
        const values = {};
        for (const [key, label, type] of fields) {
          const group = add(f, "label", label);
          if (type === "select") {
            values[key] = add(group, "select");
            for (const [d, rate] of Object.entries(t.rates))
              add(values[key], "option", d + " · " + money(rate.price)).value =
                d;
          } else {
            const input = (values[key] = add(group, "input"));
            input.type = type;
            input.required = type !== "text";
            if (type === "number") {
              input.min = 1;
              input.max = 10000000;
            }
          }
        }
        const send = add(f, "button", title);
        send.type = "submit";
        send.className = "soft";
        f.onsubmit = async (e) => {
          e.preventDefault();
          if (turn !== token || send.disabled) return;
          const payload = read(
            Object.fromEntries(
              Object.entries(values).map(([k, input]) => [k, input.value]),
            ),
          );
          if (
            !confirm(title + "? Изменения вступят в силу для выбранного тура.")
          )
            return;
          send.disabled = true;
          try {
            const v = await api(prefix + action, {
              ...payload,
              version: r.version,
            });
            if (turn === token && root.isConnected)
              await load(
                v.start
                  ? "Новый график с " + date(v.start) + " UTC"
                  : "Сохранено. Обновите каталог перед редактированием тура.",
              );
          } catch (error) {
            feedback.textContent = error.message;
          } finally {
            send.disabled = false;
          }
        };
      }
      add(content, "h3", "Замена цены на выбранную дату");
      add(
        content,
        "p",
        "Замена действует до начала указанной даты в UTC. Новые заявки используют временную цену. Ранее принятые суммы не меняются.",
      );
      for (const x of r.overrides)
        add(
          content,
          "p",
          x.day +
            " · прайс " +
            (x.original == null ? "без цены" : money(x.original)) +
            " · вручную " +
            money(x.manual) +
            " · возврат " +
            date(x.until) +
            " UTC · " +
            (x.active ? "действует" : "завершено"),
        );
      if (Object.keys(t.rates).length) {
        const departure = ["departure", "Выезд и исходная цена", "select"];
        form(
          "Установить временную цену",
          "override",
          [
            departure,
            ["price", "Цена за человека, ₽", "number"],
            ["until", "Возврат к прайсу", "date"],
          ],
          (x) => ({ ...x, price: +x.price }),
        );
        if (r.overrides.length)
          form("Снять замену", "override", [departure], (x) => x);
      }
      add(content, "h3", "Поставки за 90 дней");
      add(
        content,
        "p",
        "Время UTC. Учитывается первое успешное получение нового снимка за сутки. Новый график действует с завтрашнего дня.",
      );
      form(
        "Записать график",
        "shift",
        [
          ["time", "Крайний срок каждый день", "time"],
          ["days", "Выходные через запятую в формате ГГГГ-ММ-ДД", "text"],
        ],
        (x) => {
          const [h, m] = x.time.split(":").map(Number);
          return {
            minute: h * 60 + m,
            paused: x.days
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          };
        },
      );
      if (!r.days.length)
        add(content, "p", "За период действия графика пока нет наблюдений.");
      else {
        const table = add(content, "table"),
          head = add(table, "tr");
        for (const label of ["Срок UTC", "Получено", "Статус"])
          add(head, "th", label);
        for (const i of r.days) {
          const row = add(table, "tr");
          for (const v of [
            date(i.due),
            i.arrival ? date(i.arrival) : "—",
            i.state,
          ])
            add(row, "td", v);
        }
      }
    } catch (error) {
      if (turn === token) content.textContent = error.message;
    }
  }
  root.ontoggle = () => {
    if (root.open) load();
  };
  select.onchange = () => load();
}
