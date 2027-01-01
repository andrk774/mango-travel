"use strict";
// Local worksheets are deliberately separate from booking and telemetry.
const TripDesk = (() => {
  const sheets = new Map();
  const validate = (ok, message) => {
    if (!ok) throw Error(message);
  };
  const sum = (values) => values.reduce((a, b) => a + b, 0);
  const words = (value) =>
    value
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
  const contains = (set, word) =>
    words(set).includes(word.trim().toLowerCase());
  const clock = (time) => {
    validate(/^([01]\d|2[0-3]):[0-5]\d$/.test(time), "Уточните время.");
    return +time.slice(0, 2) * 60 + +time.slice(3);
  };
  const hhmm = (n) => {
    const minutes = ((n % 1440) + 1440) % 1440;
    return (
      String(Math.floor(minutes / 60)).padStart(2, "0") +
      ":" +
      String(minutes % 60).padStart(2, "0")
    );
  };
  const day = (iso, n = 0) => {
    const d = new Date(iso + "T00:00:00Z");
    validate(
      Number.isFinite(+d) && d.toISOString().slice(0, 10) === iso,
      "Уточните дату.",
    );
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  };
  const range = (start, end) => {
    const count = (Date.parse(day(end)) - Date.parse(day(start))) / 86400000;
    validate(count > 0 && count <= 366, "Укажите от одной до 366 ночей.");
    return Array.from({ length: count }, (_, i) => day(start, i));
  };
  const unique = (rows, field) =>
    validate(
      new Set(rows.map((r) => r[field])).size === rows.length,
      "У каждого объекта должен быть свой код.",
    );
  const table = (label, columns, ...items) => ({ label, columns, items });
  const add = (key, title, fields, calculate) =>
    sheets.set(key, { title, fields, calculate });
  function initial(key) {
    return Object.fromEntries(
      Object.entries(sheets.get(key).fields).map(([k, f]) => [
        k,
        f.columns
          ? f.items.map((values) =>
              Object.fromEntries(
                Object.keys(f.columns).map((name, i) => [name, values[i]]),
              ),
            )
          : f[1],
      ]),
    );
  }

  function panel(staff = false) {
    return (
      '<details class="mt-planner trip-desk" id="' +
      (staff ? "office-desk" : "trip-desk") +
      '"><summary>' +
      (staff
        ? "Проверить программу, расселение и сметы"
        : "Личный план · багаж, стоянки и события") +
      "</summary><p>Примеры для расчёта. Укажите свои условия, местное время и вымышленные коды без личных данных. Списки вводите через запятую. Черновики остаются в этой вкладке до ухода со страницы. Проверка не подтверждает бронь.</p>" +
      '<label>Задача<select></select></label><div class="sheet-body"></div></details>'
    );
  }
  function bind(staff = false) {
    const root = document.getElementById(staff ? "office-desk" : "trip-desk");
    if (!root || root.dataset.ready) return;
    root.dataset.ready = "yes";
    const select = root.querySelector("select");
    const forms = new Map();
    for (const [key, sheet] of sheets)
      if (key.startsWith("office-") === staff)
        select.add(new Option(sheet.title, key));
    if (!select.options.length) return;
    function build(key) {
      const { fields, calculate } = sheets.get(key);
      const node = (parent, tag, text = "", cls = "") => {
        const el = document.createElement(tag);
        el.textContent = text;
        el.className = cls;
        parent.append(el);
        return el;
      };
      const form = document.createElement("form");
      form.autocomplete = "off";
      const readers = [];
      const groups = new Map();
      const archive = [];
      const invalidate = () => output.replaceChildren();
      function input(parent, name, label, value, choices) {
        const wrap = node(parent, "label", label);
        const el = node(wrap, Array.isArray(choices) ? "select" : "input");
        el.name = name;
        if (Array.isArray(choices))
          for (const option of choices) el.add(new Option(option, option));
        else if (typeof value === "boolean") {
          el.type = "checkbox";
          el.checked = value;
          wrap.className = "check";
          wrap.prepend(el);
        } else if (typeof value === "number") {
          el.type = "number";
          el.min = 0;
          el.max = 10000000;
          el.step = choices === "kg" ? "0.001" : "1";
        } else {
          el.maxLength = 180;
          el.type = /^\d\d:\d\d$/.test(value)
            ? "time"
            : /^\d{4}-\d\d-\d\d$/.test(value)
              ? "date"
              : "text";
        }
        el.required =
          choices !== "optional" && choices !== "kg" && el.type !== "checkbox";
        el.value = value;
        return () =>
          el.type === "checkbox"
            ? el.checked
            : el.type === "number"
              ? el.value === ""
                ? null
                : +el.value
              : el.value.trim();
      }
      function button(parent, title, run) {
        const el = node(parent, "button", title, "soft");
        el.type = "button";
        el.onclick = run;
        return el;
      }
      const base = node(form, "div", "", "sheet-grid");
      for (const [k, f] of Object.entries(fields)) {
        if (!f.columns) {
          readers.push([k, input(base, k, ...f)]);
          continue;
        }
        const group = node(form, "fieldset");
        node(group, "legend", f.label);
        const rows = node(group, "div");
        groups.set(k, rows);
        function insert(values) {
          const row = node(rows, "div", "", "sheet-grid");
          row.read = Object.entries(f.columns).map(([name, column], i) => {
            const [label, choices] =
              typeof column === "string" ? [column] : column;
            return [
              name,
              input(row, k + "-" + name, label, values[i], choices),
            ];
          });
          button(row, "Убрать", () => {
            if (rows.children.length === 1) {
              output.textContent = "Оставьте хотя бы одну строку.";
              return;
            }
            row.remove();
            invalidate();
          });
        }
        f.items.forEach(insert);
        button(group, "Добавить строку", () => {
          if (rows.children.length >= 200) {
            output.textContent = "До 200 строк в разделе.";
            return;
          }
          insert(f.items[0]);
          invalidate();
        });
        readers.push([
          k,
          () => Array.from(rows.children, (row) => read(row.read)),
        ]);
      }
      function read(entries) {
        return Object.fromEntries(entries.map(([k, fn]) => [k, fn()]));
      }
      node(form, "button", "Проверить", "primary").type = "submit";
      const output = node(form, "div", "", "sheet-output");
      output.setAttribute("role", "status");
      form.oninput = invalidate;
      form.onsubmit = (event) => {
        event.preventDefault();
        invalidate();
        try {
          const values = read(readers);
          const result = calculate(values);
          if (result.archive) {
            archive.push(result.archive.slice());
            while (archive.length > 25) archive.shift();
            archive
              .slice(0, -1)
              .forEach((entry, i) =>
                result.push([
                  "Предыдущая версия " + (i + 1),
                  entry.join(" · "),
                ]),
              );
          }
          if (result.floors) {
            node(output, "h3", "План этажей для организатора");
            for (const floor of result.floors) {
              node(output, "h4", floor.title);
              const tile = node(output, "ul", "", "floor-plan");
              for (const room of floor.rooms) {
                const item = node(
                  tile,
                  "li",
                  "",
                  "floor-room" + (room.duty ? " floor-duty" : ""),
                );
                node(item, "b", "№ " + room.number + " · " + room.code);
                if (room.duty) node(item, "strong", "Дежурный");
                node(item, "span", "Свободно · " + room.free);
              }
            }
          }
          for (const line of result) {
            if (Array.isArray(line))
              node(nodeWithSummary(output, line[0]), "p", line[1]);
            else node(output, "p", line);
          }
          if (result.actions)
            for (const [label, action] of Object.entries(result.actions)) {
              const actionButton = button(output, label, async () => {
                actionButton.disabled = true;
                const notice = node(output, "p", "Ожидаем подтверждение…");
                try {
                  const reply = await action();
                  if (!notice.isConnected) return;
                  if (typeof reply === "string") {
                    notice.textContent = reply;
                  } else {
                    const row = groups.get(reply.table).children[reply.index];
                    for (const item of row.querySelectorAll("input,select")) {
                      const name = item.name.slice(reply.table.length + 1);
                      if (Object.hasOwn(reply.values, name)) {
                        if (item.type === "checkbox")
                          item.checked = reply.values[name];
                        else item.value = reply.values[name];
                      }
                    }
                    form.requestSubmit();
                    node(
                      output,
                      "p",
                      "Внесены условия с сервера. Проверьте новый расчёт.",
                    );
                  }
                } catch (err) {
                  notice.textContent = err.message;
                } finally {
                  actionButton.disabled = false;
                }
              });
            }
          function printCopy(title, lines) {
            button(output, title, () => {
              const copy = node(document.body, "article", "", "trip-print");
              for (const line of lines) node(copy, "p", String(line));
              try {
                window.print();
              } finally {
                copy.remove();
              }
            });
          }
          if (result.print || key === "festival")
            printCopy(
              result.printTitle || "Печатать памятку",
              result.print || result,
            );
          if (result.guestPrint)
            printCopy(
              "Печатать для гостей только общий контакт",
              result.guestPrint,
            );
        } catch (e) {
          output.textContent = e.message;
        }
      };
      function nodeWithSummary(parent, text) {
        const details = node(parent, "details");
        node(details, "summary", text);
        return details;
      }
      return form;
    }
    select.onchange = () => {
      const key = select.value;
      if (!forms.has(key)) forms.set(key, build(key));
      root.querySelector(".sheet-body").replaceChildren(forms.get(key));
    };
    select.onchange();
    if (!staff) {
      const mode = document.createElement("button");
      mode.textContent = "Ночной свет";
      mode.type = "button";
      mode.className = "soft";
      mode.setAttribute("aria-pressed", "false");
      mode.onclick = () =>
        mode.setAttribute(
          "aria-pressed",
          String(root.classList.toggle("night-desk")),
        );
      root.querySelector("label").before(mode);
    }
  }

  const kg = (grams) => Math.round(grams) / 1000 + " кг";
  const grams = (n) => Math.round(n * 1000);
  const dims = (value) => {
    const sizes = value.split(/[xх×]/i).map(Number);
    validate(
      sizes.length === 3 && sizes.every((n) => n > 0 && n < 1000),
      "Введите три стороны через ×.",
    );
    return sizes.sort((a, b) => b - a);
  };
  add(
    "packing",
    "Багаж по участкам",
    {
      search: ["Найти в карманах", "переходник", "optional"],
      wash: ["Стирка каждые, дней", 3],
      dry: ["Сушка, дней", 2],
      bags: table(
        "Сумки",
        {
          id: "Код",
          tare: ["Пустая, кг", "kg"],
          size: "Стороны, см",
          cabin: "В салоне",
        },
        ["А", 3, "55×40×20", false],
        ["Б", 2, "45×35×15", true],
      ),
      stuff: table(
        "Опись · вес одной вещи",
        {
          name: "Название",
          bag: "Код сумки",
          pocket: "Карман",
          count: "Штук",
          weight: ["Вес, кг", "kg"],
          move: "Переложить, шт.",
          to: ["В сумку", "optional"],
          spent: "Израсходовать, шт.",
          buy: "Купить, шт.",
          early: "Нужно в пути",
        },
        ["Одежда", "А", "Основной", 3, 4, 0, "Б", 0, 0, false],
        ["Переходник", "Б", "Верхний", 1, 0.1, 0, "А", 0, 0, true],
      ),
      legs: table(
        "Участки",
        {
          name: "Рейс",
          limit: ["Норма, кг", "kg"],
          size: "Калибратор, см",
          pool: "Объединять нормы",
          back: "Обратно",
        },
        ["Туда", 20, "55×40×20", false, false],
        ["Обратно", 15, "50×35×20", false, true],
      ),
    },
    (x) => {
      unique(x.bags, "id");
      const rows = [],
        bags = new Map(
          x.bags.map((b) => [
            b.id,
            {
              ...b,
              out: grams(b.tare),
              back: grams(b.tare),
              unknown: b.tare === null,
            },
          ]),
        );
      validate(x.wash > 0, "Укажите период стирки.");
      rows.push(
        "Комплектов до следующей стирки с запасом на сушку · " +
          (x.wash + x.dry),
      );
      for (const item of x.stuff) {
        validate(
          item.move <= item.count && item.spent <= item.count,
          "Проверьте число вещей в строке «" + item.name + "».",
        );
        let spent = item.spent;
        for (const [id, count, purchased] of [
          [item.bag, item.count - item.move, item.buy],
          [item.to, item.move, 0],
        ]) {
          if (!count && !purchased) continue;
          const b = bags.get(id);
          validate(b, "Неизвестная сумка для «" + item.name + "».");
          b.unknown ||= item.weight === null;
          const used = Math.min(spent, count);
          b.out += count * grams(item.weight);
          b.back += (count - used + purchased) * grams(item.weight);
          spent -= used;
          if (count && item.early && !b.cabin)
            rows.push(item.name + " · недоступно в пути, сумка " + id);
          if (item.name.toLowerCase().includes(x.search.toLowerCase()))
            rows.push(
              item.name +
                " · " +
                id +
                " · " +
                item.pocket +
                " · туда " +
                count +
                ", обратно " +
                (count - used + purchased),
            );
        }
      }
      for (const b of bags.values())
        rows.push(
          b.id +
            " · " +
            (b.unknown ? "известная часть · " : "") +
            kg(b.out) +
            " → " +
            kg(b.back),
        );
      const incomplete = Array.from(bags.values()).some((b) => b.unknown);
      for (const leg of x.legs) {
        const sizes = dims(leg.size);
        const weights = [];
        for (const b of bags.values()) {
          if (dims(b.size).some((v, i) => v > sizes[i]))
            rows.push(leg.name + " · " + b.id + " · не входит по стороне");
          weights.push(leg.back ? b.back : b.out);
        }
        const known = sum(weights),
          limit = grams(leg.limit);
        if (incomplete || leg.limit === null)
          rows.push(
            leg.name +
              " · известная масса " +
              kg(known) +
              " · уточните вес или норму",
          );
        else {
          const excess = leg.pool
            ? Math.max(0, known - limit * weights.length)
            : sum(weights.map((w) => Math.max(0, w - limit)));
          rows.push(
            leg.name + " · всего " + kg(known) + " · перевес " + kg(excess),
          );
        }
      }
      return rows;
    },
  );

  add(
    "camp",
    "Кемпинги и ночёвки",
    {
      width: ["Палатка, см", 260],
      length: ["Длина, см", 240],
      ropes: ["Растяжки с каждой стороны, см", 40],
      camps: table(
        "Стоянки по пути",
        {
          camp: "Название",
          start: "Заезд",
          end: "Выезд",
          close: "Закрытие сезона",
          sector: "Выбранный сектор",
          sectors: "Секторы базы",
          width: "Ширина, см",
          length: "Длина, см",
          arrival: "Прибытие",
          gate: "Въезд до",
          silence: "Тишина",
          services: "Доступные услуги",
          bins: "Приём мусора",
          parking: "До парковки пешком, м",
          dryer: "Есть сушилка",
          dryEnd: "Сушка до",
          fire: "Есть место для костра",
          banFrom: "Запрет с",
          banTo: "Запрет по",
        },
        [
          "Озеро",
          "2028-09-08",
          "2028-09-11",
          "2028-09-10",
          "Б",
          "А,Б",
          300,
          300,
          "20:30",
          "20:00",
          "22–08",
          "Вода, душ, зарядка",
          false,
          600,
          true,
          "20:00",
          true,
          "2028-09-08",
          "2028-09-08",
        ],
        [
          "Бор",
          "2028-09-11",
          "2028-09-12",
          "2028-09-30",
          "Б",
          "А",
          420,
          420,
          "18:00",
          "21:00",
          "23–07",
          "Вода",
          true,
          300,
          true,
          "21:00",
          false,
          "2028-09-01",
          "2028-09-01",
        ],
      ),
    },
    (x) => {
      const rows = [];
      x.camps.forEach((c, i) => {
        const fit = (w, l) =>
          w >= x.width + 2 * x.ropes && l >= x.length + 2 * x.ropes;
        if (!fit(c.width, c.length) && !fit(c.length, c.width))
          rows.push(c.camp + " · растяжки выходят за границы площадки");
        if (!contains(c.sectors, c.sector))
          rows.push(c.camp + " · выберите другой сектор вместо " + c.sector);
        const late = clock(c.arrival) - clock(c.gate);
        const bins = x.camps
          .slice(i)
          .find((site) => site.bins && site.start < site.close);
        rows.push(
          c.camp +
            " · пешком от парковки " +
            c.parking +
            " м · мусор — " +
            (bins?.camp || "уточните следующий пункт"),
        );
        if (late > 0)
          rows.push(
            c.camp + " · запросите поздний въезд, опоздание " + late + " мин",
          );
        if (c.dryer && c.start < c.close && clock(c.arrival) < clock(c.dryEnd))
          rows.push(c.camp + " · доступна сушка до " + c.dryEnd);
        for (const date of range(c.start, c.end)) {
          const fire = c.fire && !(c.banFrom <= date && date <= c.banTo);
          rows.push(
            date +
              " · " +
              c.camp +
              (date >= c.close
                ? " · сезон закрыт"
                : " · " +
                  c.services +
                  " · въезд до " +
                  c.gate +
                  " · тишина " +
                  c.silence +
                  " · костёр " +
                  (fire ? "по правилам базы" : "недоступен")),
          );
        }
      });
      return rows;
    },
  );

  add(
    "sky",
    "Наблюдение за небом",
    {
      date: ["Вечер сбора", "2028-08-10"],
      zone: ["Часовой пояс IANA", "Europe/Moscow"],
      event: ["Момент события в UTC", "2028-08-10T22:00:00Z"],
      start: ["Площадка с", "20:00"],
      end: ["До", "23:00"],
      white: ["Астрономической ночи нет", false],
      dark: ["Темнота с", "22:00"],
      dawn: ["Рассвет", "04:00"],
      rise: ["Восход Луны", "19:00"],
      set: ["Заход Луны", "22:30"],
      light: ["Источник оценки освещения", "Замер клуба"],
      measured: ["Дата замера", "2025-06-12"],
      direction: ["Сторона наблюдения", "восток"],
      trees: ["Препятствия по сторонам света", "север", "optional"],
      forecast: ["Прогноз явления", "Высокая вероятность"],
      seen: ["Получено подтверждение наблюдения", false],
      bus: ["Последний автобус", "23:15"],
      shows: table(
        "Запасные сеансы",
        {
          name: "Планетарий",
          begin: "Начало",
          finish: "Конец",
          walk: "До остановки, мин",
        },
        ["Купол", "20:00", "22:30", 20],
      ),
    },
    (x) => {
      validate(
        /Z$/.test(x.event) && Number.isFinite(Date.parse(x.event)),
        "Введите момент в UTC с окончанием Z.",
      );
      const event = new Intl.DateTimeFormat("ru-RU", {
        timeZone: x.zone,
        dateStyle: "short",
        timeStyle: "short",
      }).format(new Date(x.event));
      const rows = [
        "Вечер " + x.date + " · пик " + event + " · " + x.zone,
        "Освещение · " + x.light + " · " + x.measured,
        "Прогноз · " +
          x.forecast +
          " · " +
          (x.seen
            ? "есть сообщение о наблюдении"
            : "наблюдение не подтверждено"),
      ];
      const night = (t) => clock(t) + (clock(t) < 720 ? 1440 : 0);
      const a = Math.max(night(x.start), night(x.dark)),
        b = Math.min(night(x.end), night(x.dawn));
      if (x.white || a >= b) rows.push("Нет доступной астрономической ночи");
      else if (contains(x.trees, x.direction))
        rows.push("Обзор закрыт · " + x.direction);
      else {
        const rise = night(x.rise),
          set = night(x.set);
        const moon =
          rise <= set
            ? [[rise, set]]
            : [
                [720, set],
                [rise, 2160],
              ];
        rows.push("Темнота · " + (b - a) + " мин");
        const cuts = [a, ...moon.flat().filter((t) => t > a && t < b), b].sort(
          (l, r) => l - r,
        );
        for (let i = 1; i < cuts.length; i++) {
          const t = cuts[i - 1];
          rows.push(
            hhmm(t) +
              "–" +
              hhmm(cuts[i]) +
              (moon.some(([l, r]) => l <= t && t < r)
                ? " · Луна над горизонтом"
                : " · без Луны"),
          );
        }
      }
      for (const s of x.shows)
        if (
          night(s.begin) < night(s.finish) &&
          night(s.finish) + s.walk <= night(x.bus)
        )
          rows.push(
            "Запасной сеанс · " + s.name + " · " + s.begin + "–" + s.finish,
          );
      return rows;
    },
  );

  // Earliest arrival in a directed graph with an optional closing time per link.
  function routes(edges, from, at, allowed = () => true) {
    const best = new Map([[from, at]]),
      todo = new Set([from]);
    while (todo.size) {
      const node = todo.values().next().value;
      todo.delete(node);
      for (const e of edges) {
        if (
          !e.open ||
          e.from !== node ||
          !allowed(e) ||
          (e.close && best.get(node) >= clock(e.close))
        )
          continue;
        const end = best.get(node) + e.minutes;
        if (end < (best.get(e.to) ?? Infinity)) {
          best.set(e.to, end);
          todo.add(e.to);
        }
      }
    }
    return best;
  }
  add(
    "ski",
    "Зимний курорт",
    {
      date: ["День поездки", "2028-01-05"],
      valid: ["Сводка действует по", "2028-01-05"],
      from: ["Откуда", "Верх"],
      to: ["Куда", "Кафе"],
      time: ["Выход", "15:00"],
      walk: ["Старт пешехода", "База"],
      pass: ["Секторы абонемента", "А"],
      days: ["Срок с первого дня, дней", 3],
      rest: ["Дней отдыха между уроками", 1],
      lesson: ["Урок в", "10:00"],
      fit: ["Примерка, мин", 25],
      buses: ["Прибытия рейсов", "09:10,09:55"],
      paths: table(
        "Направленные связи",
        {
          from: "Из",
          to: "В",
          minutes: "Минут",
          sector: "Сектор",
          open: "Открыто",
          foot: "Пешком",
          close: "Закрытие",
        },
        ["Верх", "Кафе", 10, "А", true, false, "16:00"],
        ["База", "Кафе", 30, "А", true, true, "17:00"],
        ["Кафе", "Пик", 12, "Б", true, false, "15:05"],
      ),
      classes: table(
        "Уроки",
        { date: "День", time: "Начало", place: "Сбор", language: "Язык" },
        ["2028-01-05", "10:00", "Кафе", "Русский"],
      ),
      legend: table(
        "Легенда курорта",
        { place: "Курорт", color: "Цвет", level: "Пояснение" },
        ["А", "Синий", "Начальный"],
        ["Б", "Синий", "Средний"],
      ),
    },
    (x) => {
      validate(x.days > 0, "Укажите срок абонемента.");
      const rows = [
        "Абонемент по " + day(x.date, x.days - 1),
        "Следующий урок с " + day(x.date, x.rest + 1),
      ];
      for (const l of x.legend)
        rows.push(l.place + " · " + l.color + " · " + l.level);
      for (const time of x.buses.split(",").map((v) => v.trim()))
        if (clock(time) + x.fit <= clock(x.lesson))
          rows.push("Рейс до урока · " + time);
      for (const c of x.classes)
        if (c.date === x.date)
          rows.push(c.time + " · " + c.language + " · сбор " + c.place);
      if (x.date > x.valid)
        return [...rows, "Сводка устарела, открытие не подтверждено"];
      const covered = (e) => contains(x.pass, e.sector);
      for (const e of x.paths)
        if (!covered(e))
          rows.push(e.from + " → " + e.to + " · за границей абонемента");
      const ride = routes(x.paths, x.from, clock(x.time), covered),
        foot = routes(x.paths, x.walk, clock(x.time), (e) => e.foot);
      rows.push(
        ride.has(x.to)
          ? "Прибытие · " + hhmm(ride.get(x.to))
          : "Нет доступного маршрута",
      );
      for (const node of new Set(x.paths.flatMap((e) => [e.from, e.to]))) {
        if (ride.has(node) && foot.has(node))
          rows.push("Общая встреча · " + node);
        if (!ride.has(node) && !foot.has(node))
          rows.push("Недоступная точка · " + node);
      }
      return rows;
    },
  );

  add(
    "festival",
    "Программа фестиваля",
    {
      arrival: ["Прибытие", "15:00"],
      desk: ["Стойка с", "16:00"],
      exchange: ["Обмен билета, мин", 15],
      gate: ["Открытие сцены", "16:30"],
      sector: ["Сектор", "Б"],
      ticket: ["Билет", "Базовый"],
      reentry: ["Повторный вход разрешён", false],
      carry: ["С собой", "Штатив, вода", "optional"],
      ban: ["Запрещено", "Штатив", "optional"],
      queue: ["Очередь на выходе, мин", 20],
      bus: ["Последний автобус", "21:10"],
      entrances: table(
        "Входы",
        { gate: "Ворота", sector: "Секторы", ticket: "Типы билетов" },
        ["1", "Б", "Базовый"],
        ["2", "А,Б", "Базовый"],
        ["3", "А", "Базовый"],
        ["4", "Б", "VIP"],
      ),
      shows: table(
        "Выступления",
        {
          name: "Исполнитель",
          change: ["Замена", "optional"],
          stage: "Сцена",
          start: "Начало",
          end: "Конец",
          cancel: "Отменено",
        },
        ["Море", "", "А", "18:00", "19:00", false],
        ["Небо", "Дождь", "Б", "19:05", "21:00", false],
      ),
      links: table(
        "Переходы",
        { from: "Из", to: "В", minutes: "Минут", open: "Открыт" },
        ["А", "Б", 3, false],
        ["А", "Б", 12, true],
      ),
    },
    (x) => {
      const events = x.shows
        .filter((s) => !s.cancel)
        .sort((a, b) => clock(a.start) - clock(b.start));
      const ready = Math.max(clock(x.arrival), clock(x.desk)) + x.exchange;
      const rows = [
        "Билет в " +
          hhmm(ready) +
          " · до открытия " +
          Math.max(0, clock(x.gate) - ready) +
          " мин",
        x.reentry ? "Можно вернуться" : "После выхода билет недействителен",
      ];
      rows.push(
        "Входы · " +
          (x.entrances
            .filter(
              (g) =>
                contains(g.sector, x.sector) && contains(g.ticket, x.ticket),
            )
            .map((g) => g.gate)
            .join(", ") || "нет подходящих"),
      );
      for (const name of words(x.carry))
        if (contains(x.ban, name)) rows.push("Запрещено · " + name);
      events.forEach((s, i) => {
        validate(
          s.end > s.start,
          "Укажите начало раньше окончания в пределах одного дня.",
        );
        for (const prior of events.slice(0, i))
          if (prior.end > s.start) {
            const end = prior.end < s.end ? prior.end : s.end;
            rows.push(
              "Перекрытие " +
                prior.stage +
                " и " +
                s.stage +
                " · " +
                s.start +
                "–" +
                end +
                " · " +
                (clock(end) - clock(s.start)) +
                " мин",
            );
          }
        if (i) {
          const prev = events[i - 1],
            t = clock(prev.end),
            arrive = routes(x.links, prev.stage, t).get(s.stage);
          rows.push(
            arrive === undefined
              ? "Нет открытого перехода"
              : "Переход " +
                  (arrive - t) +
                  " мин" +
                  (arrive > clock(s.start)
                    ? " · не хватает " + (arrive - clock(s.start)) + " мин"
                    : ""),
          );
        }
        rows.push(
          s.start +
            "–" +
            s.end +
            " · сцена " +
            s.stage +
            " · " +
            s.name +
            (s.change ? " → " + s.change : ""),
        );
      });
      if (events.length)
        rows.push(
          Math.max(...events.map((s) => clock(s.end))) + x.queue > clock(x.bus)
            ? "Последний автобус не подходит"
            : "Успеваете на автобус",
        );
      return rows;
    },
  );
  add(
    "race",
    "Забег и встречи",
    {
      arrival: ["Приезд", "18:30"],
      bib: ["Номера выдают до", "18:00"],
      distance: ["Дистанция, км", 5],
      wave: ["Номер волны", 2],
      interval: ["Между волнами, мин", 20],
      prep: ["Подготовка, мин", 30],
      duration: ["Время бега, мин", 75],
      locker: ["Хранение до", "12:00"],
      home: ["До гостиницы, мин", 35],
      checkout: ["Выезд из номера", "11:00"],
      hotel: ["Гостиница", "Отель"],
      leave: ["Выход зрителя", "18:00"],
      groups: table(
        "Дистанции",
        {
          km: "Км",
          start: "Первая волна",
          meet: "Сбор",
          finish: "Финиш",
          exit: "Публичный выход",
          checks: "Отметки готовности",
        },
        [5, "09:00", "Сад", "Арена", "Площадь", "Получен номер"],
        [10, "08:00", "Стадион", "Парк", "Ворота", "Допуск, номер"],
      ),
      paths: table(
        "Пути зрителей",
        {
          from: "Из",
          to: "В",
          minutes: "Минут",
          open: "Публичный",
          close: "Перекрывается",
        },
        ["Отель", "Площадь", 8, true, "17:00"],
        ["Отель", "Мост", 8, true, "22:00"],
        ["Мост", "Площадь", 8, true, "22:00"],
      ),
    },
    (x) => {
      unique(x.groups, "km");
      const g = x.groups.find((g) => g.km === x.distance);
      validate(g && x.wave > 0, "Уточните дистанцию и номер волны.");
      const start = clock(g.start) + (x.wave - 1) * x.interval,
        finish = start + x.duration;
      const rows = [
        x.arrival > x.bib
          ? "Уточните получение номера"
          : "Выдача открыта к прибытию",
        "Сбор · " +
          g.meet +
          " · явка " +
          hhmm(start - x.prep) +
          " · старт " +
          hhmm(start),
        "Отметки · " + g.checks,
        "Финиш и обратный трансфер · " + g.finish + " · " + hhmm(finish),
        finish > clock(x.locker)
          ? "Хранение закроется до финиша"
          : "Камера хранения открыта",
        "До выезда после возвращения · " +
          (clock(x.checkout) - finish - x.home) +
          " мин",
      ];
      const times = routes(x.paths, x.hotel, clock(x.leave));
      for (const [point, t] of times)
        if (point !== x.hotel)
          rows.push("Зрители · " + point + " · " + hhmm(t));
      rows.push(
        times.has(g.exit)
          ? "Встреча у публичного выхода · " + g.exit
          : "Уточните путь к публичному выходу " + g.exit,
      );
      return rows;
    },
  );
  const levels = ["A1", "A2", "B1", "B2", "C1", "C2"];
  add(
    "course",
    "Языковые каникулы",
    {
      level: ["Мой уровень", "A1", levels],
      group: ["Группа", "B1", levels],
      deadline: ["Тест до", "2028-05-11"],
      test: ["Дата теста", "2028-05-12"],
      passed: ["Тест пройден", false],
      lessons: ["Уроки", 20],
      length: ["Урок, мин", 45],
      cancel: ["Отмены", 1],
      replace: ["Замены", 1],
      gap: ["Перемена, мин", 15],
      walk: ["Между корпусами, мин", 25],
      exam: ["Окончание экзамена", "18:00"],
      trip: ["До вылета нужно, мин", 130],
      plane: ["Вылет", "15:00"],
      practice: table(
        "Самоподготовка",
        { day: "День", talk: "Практика, мин", solo: "Самостоятельно, мин" },
        ["Суббота", 30, 60],
      ),
      stops: table(
        "До школы",
        { stop: "Остановка", bus: "Маршрут", minutes: "В пути, мин" },
        ["Парк", "5", 25],
      ),
      events: table(
        "Местные встречи",
        { name: "Название", min: ["От уровня", levels], help: "Есть ведущий" },
        ["Клуб", "A1", true],
      ),
      cards: table(
        "Выражения",
        {
          day: "День",
          word: "Выражение",
          example: "Пример",
          meaning: "Перевод",
        },
        ["Пн", "How much?", "How much is a ticket?", "Сколько стоит билет?"],
      ),
    },
    (x) => {
      validate(
        x.lessons >= x.cancel && x.cancel >= x.replace,
        "Проверьте количество замен и отмен.",
      );
      const rows = [
        "Аудиторные часы · " +
          ((x.lessons - x.cancel + x.replace) * x.length) / 60,
        x.passed && x.test <= x.deadline
          ? "Тест пройден вовремя"
          : "Группа не подтверждена · проверьте срок теста",
        "Переход · не хватает " + Math.max(0, x.walk - x.gap) + " мин",
        clock(x.exam) + x.trip > clock(x.plane)
          ? "Конфликт экзамена и вылета"
          : "Запас времени достаточен",
      ];
      if (x.level < x.group && !x.passed)
        rows.push("Нужен тест для " + x.group);
      for (const p of x.practice)
        rows.push(
          p.day +
            " · разговорная практика " +
            p.talk +
            " мин · самостоятельно " +
            p.solo +
            " мин",
        );
      for (const s of x.stops)
        rows.push(s.stop + " · № " + s.bus + " · " + s.minutes + " мин");
      for (const e of x.events)
        if (e.min <= x.level)
          rows.push(e.name + (e.help ? " · с ведущим" : ""));
      for (const c of x.cards)
        rows.push([c.day + " · " + c.word + " · " + c.example, c.meaning]);
      return rows;
    },
  );

  add(
    "pets",
    "Поездка с питомцем",
    {
      animal: ["Питомец, кг", 7, "kg"],
      carrier: ["Переноска, кг", 2, "kg"],
      size: ["Размеры, см", "45×30×25"],
      count: ["Переносок в группе", 2],
      wagon: ["Мест в вагоне", 1],
      returnDate: ["Возвращение", "2028-05-15"],
      arrival: ["Прибытие в аэропорт", "09:00"],
      transfer: ["До спецстойки, мин", 30],
      close: ["Регистрация до", "09:20"],
      place: ["Площадка для выгула", "Терминал 1"],
      outside: ["Вне транзита", true],
      storage: ["Оставить контейнер", "Камера у вокзала", "optional"],
      pick: ["Получение до рейса, мин", 60],
      departure: ["Обратный рейс", "20:00"],
      transport: ["Транспорт", "Минивэн"],
      terms: ["Размещение", "Под сиденьем"],
      legs: table(
        "Перелёты",
        {
          flight: "Рейс",
          company: "Исполнитель",
          ok: ["Кто согласовал", "optional"],
          limit: ["Норма, кг", "kg"],
        },
        ["1", "Юг", "Юг", 8],
        ["2", "Восток", "", 10],
      ),
      rules: table(
        "Требования",
        { country: "Страна", transit: "Транзит", rule: "Памятка" },
        ["А", false, "Проверить разрешения"],
        ["Б", true, "Уточнить пересадку"],
      ),
      docs: table(
        "Без номеров и сканов",
        { name: "Разрешение", valid: "Действует по" },
        ["Въезд", "2028-05-14"],
      ),
    },
    (x) => {
      dims(x.size);
      const weight = grams(x.animal) + grams(x.carrier);
      const rows = [
        x.transport + " · " + x.terms + " · " + x.size + " см",
        x.place + (x.outside ? " · нужен выход из транзита" : " · в транзите"),
        x.wagon < x.count
          ? "В вагоне не хватает мест · " + (x.count - x.wagon)
          : "В вагоне хватает мест",
        "Спецстойка · " +
          hhmm(clock(x.arrival) + x.transfer) +
          (clock(x.arrival) + x.transfer > clock(x.close)
            ? " · регистрация закрыта"
            : ""),
      ];
      for (const leg of x.legs)
        rows.push(
          leg.flight +
            " · " +
            leg.company +
            " · " +
            (leg.company && leg.company === leg.ok
              ? "согласовано"
              : "нужно подтверждение") +
            ([x.animal, x.carrier, leg.limit].includes(null)
              ? " · уточните массу"
              : " · перевес " + kg(Math.max(0, weight - grams(leg.limit)))),
        );
      for (const r of x.rules)
        rows.push(
          (r.transit ? "Транзит" : "Назначение") +
            " · " +
            r.country +
            " · " +
            r.rule,
        );
      for (const d of x.docs)
        rows.push(
          d.name +
            " · " +
            d.valid +
            (d.valid < x.returnDate ? " · истечёт до возврата" : ""),
        );
      if (x.storage)
        rows.push(
          x.storage +
            " · получить контейнер к " +
            hhmm(clock(x.departure) - x.pick),
        );
      return rows;
    },
  );

  return {
    panel,
    bind,
    sheets,
    initial,
    add,
    table,
    helpers: { validate, clock, hhmm, day, range, sum, unique, contains },
  };
})();
if (typeof module !== "undefined") module.exports = TripDesk;
