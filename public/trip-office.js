"use strict";
((desk) => {
  const {
    table,
    helpers: { validate, clock, hhmm, day, range, sum, unique, contains },
  } = desk;
  const add = (key, title, fields, calc) =>
    desk.add("office-" + key, title, fields, calc);
  const price = (value) => Math.round(value * 100) / 100 + " ₽";
  const night = (date, start, end) => start <= date && date < end;
  const stamp = (date, time = "00:00") =>
    Date.parse(day(date) + "T" + time + ":00Z") / 1000;
  const list = (value) =>
    value
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  const totalBy = (totals, name, amount) =>
    totals.set(name, (totals.get(name) || 0) + amount);
  const byId = (rows, id) => rows.find((r) => r.id === id);

  add(
    "rooms",
    "Гостиница · размещение по ночам",
    {
      date: ["Дата ведомости", "2028-06-01"],
      building: ["Корпус для печати", "А"],
      limit: ["Комнат за приём", 15],
      checkIn: ["Первый приём", "14:00"],
      interval: ["Интервал между приёмами, мин", 20],
      contact: ["Общий контакт", "Стойка в холле"],
      swapA: ["Обмен · первый код", "Г1"],
      swapB: ["Второй код", "Г2"],
      first: ["Первый согласен", true],
      second: ["Второй согласен", false],
      approved: ["Координатор согласовал", false],
      moveFrom: ["Пакетный перенос из корпуса", "", "optional"],
      moveTo: ["В корпус", "", "optional"],
      rooms: table(
        "Номера",
        {
          id: "Код",
          building: "Корпус",
          floor: "Этаж",
          number: "Номер",
          beds: "Мест",
          paid: "Куплен",
          lift: "Лифт",
          duty: "Дежурный",
        },
        ["А1", "А", 1, "101", 2, true, false, true],
        ["Б1", "Б", 2, "101", 2, true, false, false],
        ["Б3", "Б", 1, "102", 2, true, false, false],
      ),
      stays: table(
        "Участники · используйте коды",
        {
          id: "Код гостя",
          room: "Код комнаты",
          start: "Заезд",
          end: "Выезд",
          access: "Нужен доступный этаж",
          accepted: "Ответ отеля",
        },
        ["Г1", "А1", "2028-06-01", "2028-06-03", true, true],
        ["Г2", "Б1", "2028-06-01", "2028-06-02", false, false],
      ),
    },
    (x) => {
      unique(x.rooms, "id");
      validate(
        x.limit > 0 && x.interval > 0 && x.interval <= 1440,
        "Укажите пропускную способность стойки и интервал до суток.",
      );
      const firstSlot = clock(x.checkIn);
      const rows = [],
        guests = [],
        slots = new Set(),
        used = new Map(),
        booked = new Set(),
        arrivals = new Map();
      const a = byId(x.stays, x.swapA),
        b = byId(x.stays, x.swapB),
        swap = x.first && x.second && x.approved;
      if (swap)
        validate(
          a && b && a !== b && a.start === b.start && a.end === b.end,
          "Для обмена укажите двух разных гостей с одинаковым сроком размещения.",
        );
      rows.push(
        swap ? "Обмен учтён в плане" : "Исходное размещение без обмена",
      );
      for (const stay of x.stays) {
        const id =
          swap && stay === a ? b.room : swap && stay === b ? a.room : stay.room;
        let room = byId(x.rooms, id);
        validate(room, "Проверьте код комнаты " + id);
        if (x.moveFrom && room.building === x.moveFrom) {
          room = x.rooms.find(
            (r) => r.building === x.moveTo && r.number === room.number,
          );
          validate(
            room,
            "В новом корпусе нет соответствующего номера. Уточните перенос.",
          );
        }
        const assigned = room.id;
        if (!stay.accepted)
          rows.push(stay.id + " · нет подтверждения гостиницы");
        if (stay.access && room.floor > 1 && !room.lift)
          rows.push(stay.id + " · нужен доступный этаж");
        if (!room.paid) rows.push(assigned + " · номер не оплачен");
        const checkins = arrivals.get(stay.start) || new Set();
        arrivals.set(stay.start, checkins.add(assigned));
        for (const date of range(stay.start, stay.end)) {
          const who = date + "|" + stay.id;
          validate(
            !slots.has(who),
            date + " · " + stay.id + " · повторное размещение",
          );
          slots.add(who);
          const key = date + "|" + assigned;
          totalBy(used, key, 1);
          validate(
            used.get(key) <= room.beds,
            date + " · в " + id + " нет мест",
          );
          if (date === x.date) {
            booked.add(assigned);
            const line =
              room.building +
              " · этаж " +
              room.floor +
              " · " +
              room.number +
              " · " +
              stay.id;
            rows.push(line);
            if (room.building === x.building) guests.push(line);
          }
        }
      }
      const floors = new Map();
      for (const room of x.rooms) {
        const floor = "Корпус " + room.building + " · этаж " + room.floor;
        if (!floors.has(floor)) floors.set(floor, []);
        floors
          .get(floor)
          .push({
            number: room.number,
            code: room.id,
            duty: room.duty,
            free: room.beds - (used.get(x.date + "|" + room.id) || 0),
          });
        if (room.duty)
          rows.push(
            "Дежурный · " +
              room.id +
              " · корпус " +
              room.building +
              " · этаж " +
              room.floor +
              " · номер " +
              room.number,
          );
        for (const [key, count] of used)
          if (key.endsWith("|" + room.id))
            rows.push(
              key.slice(0, 10) +
                " · " +
                room.id +
                " · свободно " +
                (room.beds - count),
            );
      }
      rows.push(
        "Оплаченных пустых · " +
          x.rooms.filter((r) => r.paid && !booked.has(r.id)).length,
      );
      // A room has one check-in, even if several guests share it.
      // Carry any overflow past midnight into the next day's schedule.
      let nextSlot = -Infinity;
      for (const [date, rooms] of [...arrivals].sort(([a], [b]) =>
        a.localeCompare(b),
      )) {
        const queue = [...rooms];
        rows.push(
          date + " · очередей к стойке " + Math.ceil(rooms.size / x.limit),
        );
        let timestamp = Math.max(nextSlot, stamp(date) + firstSlot * 60);
        for (let start = 0; start < queue.length; start += x.limit) {
          const arrival = new Date(timestamp * 1000).toISOString();
          const batch = queue.slice(start, start + x.limit);
          rows.push(
            arrival.slice(0, 10) +
              " · " +
              arrival.slice(11, 16) +
              " · приём " +
              (1 + start / x.limit) +
              " · комнаты " +
              batch.join(", "),
          );
          timestamp += x.interval * 60;
        }
        nextSlot = timestamp;
      }
      rows.floors = Array.from(floors, ([title, rooms]) => ({
        title: title + " · " + x.date,
        rooms: rooms.sort((a, b) =>
          a.number.localeCompare(b.number, "ru", { numeric: true }),
        ),
      }));
      rows.print = [x.date + " · корпус " + x.building, x.contact, ...guests];
      rows.printTitle = "Печатать ведомость корпуса для сотрудников";
      rows.guestPrint = [x.contact];
      return rows;
    },
  );

  add(
    "guide",
    "Гиды · назначение и отчёт UTC",
    {
      ref: ["Код назначения", "Группа1"],
      guide: ["Код гида", "Иван"],
      site: ["Площадка", "Парк"],
      allowed: ["Допуски", "Парк,Музей"],
      valid: ["Действует по", "2028-07-01"],
      date: ["Дата UTC", "2028-06-15"],
      begin: ["Сбор UTC", "11:00"],
      end: ["Конец UTC", "12:00"],
      prev: ["Окончание предыдущей", "10:40"],
      travel: ["В пути, мин", 35],
      mentor: ["Код наставника", "Старший"],
      support: ["Наставник до", "11:20"],
      second: ["Второй гид", "Елена"],
      split: ["Разделение групп", "11:30"],
      people: ["Гостей", 25],
      groupOne: ["В первой группе", 15],
      firstLang: ["Язык первой группы", "Русский"],
      secondLang: ["Язык второй группы", "Английский"],
      mentorValid: ["Допуск наставника по", "2028-07-01"],
      otherValid: ["Допуск второго гида по", "2028-07-01"],
      delay: ["Опоздание, мин", 12],
      story: ["Рассказ, мин", 45],
      rule: ["Ограничение", "Вход через север"],
      review: ["Пересмотреть", "2028-06-16"],
      visits: table(
        "Отметки по программе",
        {
          site: "Объект",
          plan: "План, мин",
          start: "Начало",
          finish: "Конец",
          seen: "Есть обе отметки",
        },
        ["Сад", 20, "11:15", "11:41", true],
        ["Озеро", 15, "11:41", "11:56", false],
      ),
    },
    (x) => {
      const rows = [];
      const allowed = list(x.allowed),
        ok = allowed.includes(x.site) && x.valid >= x.date;
      const lack = clock(x.prev) + x.travel - clock(x.begin);
      validate(
        x.begin < x.end &&
          x.support >= x.begin &&
          x.support <= x.end &&
          x.split >= x.begin &&
          x.split <= x.end,
        "Проверьте границы работы на маршруте.",
      );
      rows.push(ok ? "Допуск действует" : "Нужен допуск к площадке");
      if (lack > 0) rows.push("До сбора не хватает " + lack + " мин");
      validate(
        x.groupOne <= x.people,
        "В подгруппе больше участников, чем всего гостей.",
      );
      rows.push(
        x.firstLang + " · один передатчик и " + x.groupOne + " приёмников",
        x.secondLang +
          " · один передатчик и " +
          (x.people - x.groupOne) +
          " приёмников",
      );
      rows.push(
        x.mentor + " · наставник " + x.begin + "–" + x.support,
        x.guide +
          " · общий до " +
          x.split +
          " · далее " +
          x.guide +
          " и " +
          x.second,
        "Передатчиков 2 · приёмников " + x.people,
        "Задержка " + x.delay + " мин · рассказ " + x.story + " мин",
        "Следующему гиду · " + x.rule + " · пересмотреть " + x.review,
      );
      for (const v of x.visits)
        rows.push(
          v.site +
            " · план " +
            v.plan +
            " мин · факт " +
            (v.seen ? clock(v.finish) - clock(v.start) + " мин" : "неизвестен"),
        );
      const submit = async (path, payload) =>
        "Сохранено · " + (await api("admin/guide-slots" + path, payload)).ref;
      const slot = { ref: x.ref, guide: x.guide };
      rows.actions = {};
      if (ok && lack <= 0) {
        const primary = {
          ...slot,
          segment: x.site,
          allowed,
          valid: stamp(day(x.valid, 1)),
          begins: stamp(x.date, x.begin),
          ends: stamp(x.date, x.end),
          travel: x.travel,
        };
        const assistants = [];
        if (x.support > x.begin)
          assistants.push({
            ...primary,
            ref: x.ref + "-1",
            guide: x.mentor,
            valid: stamp(day(x.mentorValid, 1)),
            ends: stamp(x.date, x.support),
            travel: 0,
          });
        if (x.split < x.end)
          assistants.push({
            ...primary,
            ref: x.ref + "-2",
            guide: x.second,
            valid: stamp(day(x.otherValid, 1)),
            begins: stamp(x.date, x.split),
            travel: 0,
          });
        rows.actions["Зарезервировать команду на сервере"] = () =>
          submit("/team", {
            primary,
            assistants,
            notice: x.rule,
            review: stamp(day(x.review, 1)) - 1,
          });
      }
      rows.actions["Прочитать ограничения площадки"] = async () => {
        const notes = await api(
          "admin/guide-slots/restrictions?site=" +
            encodeURIComponent(x.site) +
            "&at=" +
            stamp(x.date, x.begin),
        );
        return (
          notes
            .map(
              (r) =>
                r.body +
                " · пересмотреть " +
                new Date(r.review * 1000).toISOString().slice(0, 10),
            )
            .join(" / ") || "Нет записанных ограничений"
        );
      };
      rows.actions["Записать отчёт по коду"] = () =>
        submit("/update", {
          ...slot,
          action: "report",
          duration: x.story,
          delay: x.delay,
        });
      rows.actions["Открыть отчёт гида по коду"] = async () => {
        const saved = await api(
          "admin/guide-slots/report/" + encodeURIComponent(x.ref),
        );
        return (
          saved.ref +
          " · опоздание " +
          (saved.delay === null ? "не указано" : saved.delay + " мин") +
          " · рассказ " +
          saved.duration +
          " мин"
        );
      };
      rows.actions["Отменить назначение по коду"] = () =>
        submit("/update", { ...slot, action: "cancel" });
      return rows;
    },
  );

  const agencyAPI = (url, payload) => api("admin/agencies/" + url, payload);
  const statusText = {
    open: "в очереди",
    review: "на решение руководителю",
    approved: "согласовано",
    disputed: "спорно",
    confirmed: "подтверждено",
  };
  const showStatus = (v) => v.ref + " · " + statusText[v.status];
  add(
    "agency",
    "Агентства · коммерческое предложение",
    {
      ref: ["Код версии сметы", "Смета1"],
      delegation: ["Код делегации", "Д1"],
      agency: ["Код агентства", "А"],
      date: ["Дата проверки", "2028-01-12"],
      valid: ["Смета до", "2028-01-25"],
      guests: ["Группа, чел.", 5],
      firms: table(
        "Договоры",
        {
          id: "Код",
          title: "Подпись",
          contact: "Контакт",
          brand: "Текстовый логотип",
          discount: "Скидка, %",
          fee: "Комиссия, %",
          minimum: "Минимальная цена, ₽",
          until: "Договор по",
        },
        ["А", "Маршрут", "Стойка А", "М", 0, 5, 8200, "2028-03-01"],
        ["Б", "Лето", "Стойка Б", "Л", 10, 2, 5000, "2028-02-01"],
      ),
      services: table(
        "Услуги",
        {
          title: "Услуга",
          amount: "Цена, ₽",
          cost: "Закупка, ₽",
          fixed: "За группу",
          eligible: "Для комиссии",
        },
        ["Экскурсия", 8000, 4100, true, true],
        ["Сбор", 100, 100, false, false],
      ),
      options: table(
        "Варианты делегации",
        { id: "Смета", lead: "Код сделки", ok: "Согласована" },
        ["1", "В1", true],
        ["2", "В1", false],
        ["3", "В1", true],
      ),
    },
    (x) => {
      unique(x.firms, "id");
      const a = byId(x.firms, x.agency);
      validate(
        a &&
          a.fee <= 100 &&
          a.discount <= 100 &&
          x.guests > 0 &&
          x.guests <= 10000,
        "Проверьте агентство, ставку и группу.",
      );
      const parts = x.services.map((s) => ({
        name: s.title,
        amount:
          Math.round(s.amount * (s.fixed ? 1 : x.guests) * (100 - a.discount)) /
          100,
        eligible: s.eligible,
      }));
      const total = sum(parts.map((s) => s.amount)),
        fee =
          (sum(parts.filter((s) => s.eligible).map((s) => s.amount)) * a.fee) /
          100;
      const summary = parts.map((s) => s.name + " · " + price(s.amount));
      const agreed = x.options.filter((o) => o.ok).map((o) => o.id),
        disputed = x.options.filter((o) => !o.ok).map((o) => o.id);
      const rows = [
        a.title + " · действует по " + x.valid,
        ...summary,
        "Итого · " + price(total),
        "Вне базы · " +
          parts
            .filter((s) => !s.eligible)
            .map((s) => s.name)
            .join(", "),
        "Комиссия · " + price(fee),
        "Закупка · " +
          price(sum(x.services.map((s) => s.cost * (s.fixed ? 1 : x.guests)))),
        "Сделок · " + new Set(x.options.map((o) => o.lead)).size,
        "Согласованы · " + agreed.join(", "),
        "На проверку · " + disputed.join(", "),
      ];
      if (x.date > a.until || x.date > x.valid)
        rows.push("Подтверждение невозможно · проверьте договор и сроки");
      if (total < a.minimum)
        rows.push("Требуется новое решение руководителя по группе");
      rows.push(
        "Первый автор договора становится его руководителем на сервере. Смету ниже минимума отправляет другой сотрудник. Для каждого изменения используйте новый код сметы.",
      );
      const estimate = {
        ref: x.ref,
        delegation: x.delegation,
        agreement: a,
        guests: x.guests,
        valid: x.valid,
        services: x.services,
      };
      const decide = async (action) => {
        const data = await agencyAPI("quotes/" + encodeURIComponent(x.ref));
        const q = data.data;
        validate(
          confirm(
            "Серверная смета " +
              q.ref +
              " · " +
              q.agreement.title +
              " · " +
              q.guests +
              " чел. · " +
              q.services.map((s) => s.title + " " + s.amount).join(", ") +
              " · итого " +
              price(data.kopecks / 100) +
              " · до " +
              q.valid +
              ". Продолжить?",
          ),
          "Действие отменено",
        );
        return showStatus(await agencyAPI("review", { ref: x.ref, action }));
      };
      rows.actions = {
        "Подставить договор по коду агентства": async () => {
          const current = await agencyAPI(
            "terms/" + encodeURIComponent(x.agency),
          );
          return { table: "firms", index: x.firms.indexOf(a), values: current };
        },
        "Записать договор руководителя": async () => {
          validate(
            confirm(
              "Обновить договор " +
                a.id +
                " на сервере? У ранее выданных смет будут повторно проверены условия.",
            ),
            "Действие отменено",
          );
          return "Записан договор " + (await agencyAPI("terms", a)).agency;
        },
        "Сохранить вариант в очереди делегации": async () =>
          showStatus(await agencyAPI("quotes", estimate)),
        "Открыть смету по коду": async () => {
          const data = await agencyAPI("quotes/" + encodeURIComponent(x.ref)),
            q = data.data;
          return [
            q.ref,
            statusText[data.status],
            q.agreement.title,
            q.guests + " чел.",
            "по " + q.valid,
            ...q.services.map(
              (s) =>
                s.title +
                " · " +
                price(s.amount) +
                (s.fixed ? " за группу" : " за человека"),
            ),
            "скидка " + q.agreement.discount + "%",
            "итого " + price(data.kopecks / 100),
          ].join(" · ");
        },
        "Проверить очередь делегации": async () => {
          const q = await agencyAPI(
            "review/" + encodeURIComponent(x.delegation),
          );
          return [
            "Согласованы · " + (q.agreed.join(", ") || "нет"),
            "Спорные · " + (q.disputed.join(", ") || "нет"),
            "Ожидают · " + (q.pending.join(", ") || "нет"),
          ].join(" / ");
        },
        "Согласовать вариант по коду": () => decide("approve"),
        "Отметить спор по коду": () => decide("dispute"),
        "Подтвердить смету по коду": () => decide("confirm"),
      };
      rows.archive = rows.slice();
      rows.print = [
        a.brand + " · " + a.title,
        a.contact,
        "Предложение до " + x.valid + " · " + x.guests + " чел.",
        ...summary,
        "Итого · " + price(total),
      ];
      return rows;
    },
  );

  add(
    "stay",
    "Сезонная сетка проживания",
    {
      start: ["Заезд", "2028-09-07"],
      end: ["Выезд", "2028-09-10"],
      leave: ["Время выезда", "12:00"],
      cut: ["Следующая ночь после", "15:00"],
      gift: ["Подарок", "Нет", ["Нет", "Последняя", "Дешёвая"]],
      minRule: ["Минимум", "По заезду", ["По заезду", "По проживанию"]],
      childAge: ["Детская ставка до возраста", 12],
      discount: ["Скидка ребёнку, %", 0],
      copy: ["Копировать тарифы из предыдущего года", false],
      birthday: ["Дата рождения в примере", "2017-09-08"],
      fixed: ["Возраст на дату заезда", true],
      included: ["В пансионе", "Ужин"],
      required: ["Обязательное питание", "Ужин"],
      meal: ["Доплата за питание, ₽", 500],
      room: ["Комната для продления", "А"],
      extend: ["Продлить на одну ночь", false],
      rates: table(
        "Периоды до указанной даты, не включая её",
        {
          start: "С",
          end: "До",
          rate: "Ставка, ₽",
          min: "Ночей минимум",
          arrival: "Заезд запрещён",
          closed: "Проживание запрещено",
          rooms: "Свободны комнаты",
        },
        ["2028-09-07", "2028-09-08", 3000, 1, false, false, "А,Б"],
        ["2028-09-08", "2028-09-09", 3000, 5, false, false, "А,Б"],
        ["2028-09-09", "2028-09-12", 4000, 1, false, false, "Б"],
      ),
      visits: table(
        "Соседние брони",
        { start: "Заезд", end: "Выезд" },
        ["2028-06-01", "2028-06-05"],
        ["2028-06-05", "2028-06-10"],
      ),
    },
    (x) => {
      const nights = range(x.start, x.end),
        rows = [];
      validate(x.discount <= 100, "Уточните размер скидки.");
      const tariff = (d) => {
        const target = x.copy
          ? String(Number(d.slice(0, 4)) - 1) + d.slice(4)
          : d;
        if (x.copy && d.endsWith("-02-29"))
          validate(false, d + " · нет ставки при копировании, укажите её явно");
        const rules = x.rates.filter((s) => night(target, s.start, s.end));
        validate(
          rules.length === 1,
          d + " · " + (rules.length ? "тарифы пересекаются" : "нет ставки"),
        );
        const s = rules[0];
        validate(
          !s.closed && (!s.arrival || d !== x.start),
          d + " · ограничение на заезд или проживание",
        );
        return s;
      };
      const age = (d) =>
        +d.slice(0, 4) -
        Number(x.birthday.slice(0, 4)) -
        (d.slice(5) < x.birthday.slice(5) ? 1 : 0);
      const amounts = nights.map((d) => {
        const s = tariff(d);
        validate(
          (x.minRule === "По заезду" && d !== x.start) ||
            s.min <= nights.length,
          d + " · минимум " + s.min + " ночей",
        );
        const currentAge = age(x.fixed ? x.start : d);
        validate(currentAge >= 0, "Дата рождения позже проживания.");
        const amount =
          (s.rate * (100 - (currentAge < x.childAge ? x.discount : 0))) / 100;
        rows.push(d + " · " + price(amount) + " · возраст " + currentAge);
        return amount;
      });
      const gift =
        x.gift === "Нет"
          ? 0
          : x.gift === "Последняя"
            ? amounts.at(-1)
            : Math.min(...amounts);
      const extra = x.leave > x.cut || x.extend ? tariff(x.end) : null;
      if (extra) {
        validate(
          list(extra.rooms).length,
          "Нет свободного номера для продления.",
        );
        rows.push(
          (x.extend ? "Продление" : "Поздний выезд после " + x.cut) +
            " · " +
            price(extra.rate) +
            (contains(extra.rooms, x.room)
              ? " · тот же номер"
              : " · смена номера обязательна"),
        );
      }
      const meal = contains(x.included, x.required) ? 0 : x.meal;
      rows.push(
        x.required + " · " + (meal ? price(meal) : "включено"),
        "Подарок · " + price(gift),
        "Итого · " + price(sum(amounts) - gift + meal + (extra?.rate || 0)),
      );
      let end = "";
      for (const s of [...x.visits].sort((a, b) =>
        a.start.localeCompare(b.start),
      )) {
        validate(s.start < s.end, "Проверьте даты соседних броней.");
        if (end && s.start > end) rows.push("Окно · " + end + " — " + s.start);
        if (s.end > end) end = s.end;
      }
      return rows;
    },
  );

  add(
    "tax",
    "Муниципальные сборы по ночам",
    {
      ref: ["Код версии расчёта", "Сборы1"],
      rules: table(
        "Тарифы, границы включены",
        {
          city: "Город",
          type: "Вид сбора",
          start: "С",
          end: "По",
          amount: "За ночь",
          currency: "Валюта",
          max: "Максимум ночей",
          source: "Источник",
          checked: "Проверено",
          priority: "Приоритет",
        },
        [
          "А",
          "Гостевой",
          "2028-01-01",
          "2028-12-31",
          100,
          "RUB",
          7,
          "Справочник А",
          "2028-01-10",
          1,
        ],
        [
          "Б",
          "Гостевой",
          "2028-01-01",
          "2028-12-31",
          10,
          "EUR",
          10,
          "Памятка Б",
          "2028-02-11",
          1,
        ],
      ),
      stays: table(
        "Размещение",
        {
          city: "Город",
          hotel: "Гостиница",
          type: "Сбор",
          start: "С",
          end: "Выезд по плану",
          actual: "Фактически до",
          included: "Оплачен",
          exempt: ["Льгота", ["Нет", "Ожидается", "Подтверждена"]],
          reception: "Начислили на стойке",
        },
        [
          "А",
          "Юг",
          "Гостевой",
          "2028-04-01",
          "2028-04-11",
          "2028-04-11",
          false,
          "Нет",
          700,
        ],
        [
          "Б",
          "Север",
          "Гостевой",
          "2028-04-12",
          "2028-04-14",
          "2028-04-14",
          true,
          "Ожидается",
          20,
        ],
      ),
    },
    (x) => {
      const rows = [],
        total = new Map(),
        payable = new Map(),
        audit = new Map(),
        sources = new Set();
      for (const [i, r] of x.rules.entries()) {
        validate(
          !x.rules
            .slice(0, i)
            .some(
              (o) =>
                o.city === r.city &&
                o.type === r.type &&
                o.start <= r.end &&
                r.start <= o.end &&
                o.priority === r.priority,
            ),
          "Пересечение редакций. Назначьте приоритет.",
        );
      }
      for (const stay of x.stays) {
        function charges(end) {
          const seen = new Map(),
            amounts = new Map();
          for (const d of range(stay.start, end)) {
            const r = x.rules
              .filter(
                (r) =>
                  r.city === stay.city &&
                  r.type === stay.type &&
                  r.start <= d &&
                  d <= r.end,
              )
              .sort((a, b) => b.priority - a.priority)[0];
            validate(r, d + " · нет правила для " + stay.city);
            sources.add(
              stay.city +
                " · " +
                r.source +
                " · " +
                r.checked +
                " · " +
                r.start +
                "–" +
                r.end +
                " · " +
                r.amount +
                " " +
                r.currency,
            );
            totalBy(seen, r, 1);
            totalBy(
              amounts,
              r.currency,
              seen.get(r) <= r.max && stay.exempt !== "Подтверждена"
                ? r.amount
                : 0,
            );
          }
          return amounts;
        }
        const actual = charges(stay.actual),
          plan = charges(stay.end);
        validate(
          actual.size === 1,
          "Разделите одну строку по валютам для сверки со стойкой.",
        );
        for (const [currency, value] of actual) {
          const change = value - (plan.get(currency) || 0);
          rows.push(
            stay.city +
              " · " +
              stay.hotel +
              " · " +
              value +
              " " +
              currency +
              (stay.included ? " · оплачен" : " · на месте") +
              (stay.exempt === "Ожидается" ? " · при льготе 0" : ""),
          );
          if (change) rows.push("Корректировка · " + change + " " + currency);
          totalBy(total, currency, value);
          totalBy(
            audit,
            stay.hotel + " · " + stay.type + " · " + currency,
            stay.reception - value,
          );
          if (!stay.included) totalBy(payable, currency, value);
        }
      }
      for (const [name, v] of audit) rows.push(name + " · расхождение " + v);
      for (const [currency, v] of total)
        rows.push(
          "Итого " +
            v +
            " " +
            currency +
            " · к оплате на месте " +
            (payable.get(currency) || 0),
        );
      rows.push(...sources);
      rows.archive = rows.slice();
      rows.actions = {
        "Зафиксировать согласованные правила на сервере": async () =>
          "Записана версия " + (await agencyAPI("taxes", x)).ref,
        "Открыть расчёт по коду": async () => {
          const copy = await agencyAPI("taxes/" + encodeURIComponent(x.ref));
          return desk.sheets.get("office-tax").calculate(copy).join(" / ");
        },
      };
      return rows;
    },
  );

  add(
    "conference",
    "Деловая программа и залы",
    {
      layout: ["Формат", "Банкет", ["Лекция", "Банкет", "Круглые столы"]],
      lecture: ["Лекция", 120],
      banquet: ["Банкет", 70],
      tables: ["Круглые столы", 50],
      invited: ["Приглашения", 58],
      badge: ["Подпись бейджа", "Участник 12"],
      speaker: ["Лист спикера", "С1"],
      desks: ["Столы переговоров", 3],
      slots: table(
        "Программа одного дня",
        {
          title: "Название",
          speaker: "Спикер",
          room: "Зал",
          part: ["Секция", ["Весь", "А", "Б"]],
          start: "Начало",
          end: "Конец",
          until: "Демонтаж до",
          actual: "Факт до",
          equipment: "Аппаратура",
          install: "Подготовка, мин",
          chosen: "Моя программа",
        },
        [
          "Доклад",
          "С1",
          "Юг",
          "Весь",
          "12:00",
          "14:00",
          "15:00",
          "14:30",
          "Проектор",
          20,
          true,
        ],
        [
          "Репетиция",
          "С2",
          "Юг",
          "Б",
          "15:00",
          "16:00",
          "16:10",
          "16:00",
          "Микрофоны",
          15,
          false,
        ],
      ),
      meetings: table(
        "Переговоры",
        {
          title: "Название",
          start: "Начало",
          end: "Конец",
          agreed: "Подтверждены",
        },
        ["А", "11:00", "12:00", true],
        ["Б", "11:00", "12:00", true],
        ["В", "11:00", "12:00", true],
        ["Г", "11:00", "12:00", true],
      ),
    },
    (x) => {
      const limit = {
        Лекция: x.lecture,
        Банкет: x.banquet,
        "Круглые столы": x.tables,
      }[x.layout];
      const rows = [
          x.layout +
            " · мест " +
            limit +
            " · дефицит " +
            Math.max(0, x.invited - limit),
        ],
        speaker = [];
      const sorted = [...x.slots].sort((a, b) =>
        a.start.localeCompare(b.start),
      );
      sorted.forEach((s, i) => {
        validate(
          s.start < s.end && s.end <= s.until,
          "Проверьте продолжительность аренды и демонтажа.",
        );
        for (const prev of sorted.slice(0, i)) {
          const same =
            prev.room === s.room &&
            (prev.part === "Весь" || s.part === "Весь" || prev.part === s.part);
          validate(
            !same || (s.start >= prev.until && s.start >= prev.actual),
            s.room + " · пересечение аренды или демонтажа",
          );
          validate(
            !(s.chosen && prev.chosen && s.start < prev.end),
            "Выберите одно из пересекающихся выступлений.",
          );
        }
        rows.push(
          "Технику · " +
            s.equipment +
            " · " +
            s.room +
            " · " +
            hhmm(clock(s.start) - s.install) +
            "–" +
            s.end,
        );
        if (s.speaker === x.speaker)
          speaker.push(
            "Спикеру · " + s.title + " · " + s.start + " · " + s.room,
          );
        if (s.actual > s.end)
          rows.push(
            "На согласование · " +
              s.title +
              " · продление " +
              (clock(s.actual) - clock(s.end)) +
              " мин",
          );
      });
      const until = Array(Math.min(200, x.desks)).fill("");
      for (const m of x.meetings
        .filter((m) => m.agreed)
        .sort((a, b) => a.start.localeCompare(b.start))) {
        validate(m.start < m.end, "Уточните время встречи.");
        const i = until.findIndex((time) => time <= m.start);
        if (i >= 0) until[i] = m.end;
        rows.push(
          m.title + " · " + (i < 0 ? "ждёт назначения" : "стол " + (i + 1)),
        );
      }
      rows.push(...speaker);
      rows.print = ["Временный бейдж", x.badge];
      return rows;
    },
  );

  add(
    "report",
    "Заявки агентств · расчёт по введённым строкам",
    {
      start: ["Открытие офиса", "09:00"],
      end: ["Закрытие", "18:00"],
      date: ["На дату", "2028-05-05"],
      asOf: ["Проверить время ответа на", "18:00"],
      actual: ["По фактическому выезду", true],
      count: ["Прогноз заявок", 40],
      threshold: ["Минимум для выгрузки", 5],
      leads: table(
        "Обезличенные заявки в порядке событий · рабочие дни с понедельника по пятницу",
        {
          id: "Заявка",
          office: "Офис",
          group: "Группа",
          opened: "Обращение",
          at: "Время",
          response: ["Ответ сотрудника", "optional"],
          replied: ["Время ответа", "optional"],
          auto: "Только автоматический ответ",
          status: ["Исход", ["Завершён", "Отменён", "Закрыт", "В работе"]],
          reason: ["Причина", "optional"],
          offered: ["Дата предложения", "optional"],
          sold: ["Сделка", "optional"],
          original: "Выезд по плану",
          departure: "Факт выезда",
          minutes: "Обработка, мин",
        },
        [
          "З1",
          "Центр",
          "Г1",
          "2028-05-02",
          "17:30",
          "2028-05-03",
          "09:15",
          false,
          "Завершён",
          "",
          "2028-05-02",
          "2028-05-10",
          "2028-05-30",
          "2028-06-02",
          12,
        ],
        [
          "З1",
          "Юг",
          "Г1",
          "2028-05-02",
          "17:30",
          "2028-05-03",
          "09:15",
          false,
          "Завершён",
          "",
          "2028-05-02",
          "2028-05-10",
          "2028-05-30",
          "2028-06-02",
          12,
        ],
        [
          "З2",
          "Юг",
          "Г2",
          "2028-05-02",
          "10:00",
          "2028-05-02",
          "11:15",
          true,
          "Закрыт",
          "",
          "2028-05-02",
          "2028-05-02",
          "2028-06-01",
          "2028-06-01",
          12,
        ],
      ),
    },
    (x) => {
      const work = (d) => ![0, 6].includes(new Date(d).getUTCDay());
      const lower = clock(x.start),
        upper = clock(x.end);
      validate(lower < upper, "Проверьте часы работы.");
      const cutOff = stamp(x.date, x.asOf);
      const firstContact = new Map(),
        firstReply = new Map();
      for (const entry of x.leads) {
        const opened = stamp(entry.opened, entry.at);
        if (
          !firstContact.has(entry.id) ||
          firstContact.get(entry.id).at > opened
        )
          firstContact.set(entry.id, {
            at: opened,
            date: entry.opened,
            time: entry.at,
          });
        if (entry.auto) continue;
        validate(
          entry.response && entry.replied,
          entry.id +
            " · укажите ответ сотрудника или отметьте автоматический ответ.",
        );
        const response = stamp(entry.response, entry.replied);
        if (
          response <= cutOff &&
          (!firstReply.has(entry.id) || firstReply.get(entry.id).at > response)
        )
          firstReply.set(entry.id, {
            at: response,
            date: entry.response,
            time: entry.replied,
          });
      }
      const leads = new Map(x.leads.map((l) => [l.id, l])),
        groups = new Map(),
        sales = new Map(),
        offices = new Map(),
        rows = ["Компания · " + leads.size];
      rows.actions = {
        "Причины закрытия заявок сотрудниками за всё время": async () => {
          const result = Object.entries(await agencyAPI("outcomes"));
          return (
            result.map(([reason, n]) => reason + " · " + n).join(" / ") ||
            "Нет закрытых подборов."
          );
        },
      };
      const period = x.date.slice(0, 7) + "-01";
      const previous = day(period, -1).slice(0, 7) + "-01";
      const currentDays = range(period, day(x.date, 1)).filter(work);
      const previousDays = range(previous, period)
        .filter(work)
        .slice(0, currentDays.length);
      const count = (days) =>
        Array.from(leads.values()).filter(
          (l) => l.status === "Завершён" && days.includes(l.sold),
        ).length;
      rows.push(
        "По " +
          previousDays.length +
          " раб. дн. · продажи " +
          count(currentDays.slice(0, previousDays.length)) +
          " и " +
          count(previousDays) +
          " за " +
          previous.slice(0, 7),
      );
      for (const o of new Set(x.leads.map((l) => l.office)))
        offices.set(o, [0, 0]);
      for (const l of leads.values()) {
        const result = offices.get(l.office);
        const opened = firstContact.get(l.id),
          reply = firstReply.get(l.id);
        if (opened.at > cutOff) {
          rows.push(l.id + " · поступит после времени среза");
          continue;
        }
        const until = reply || { at: cutOff, date: x.date, time: x.asOf };
        validate(until.at >= opened.at, l.id + " · ответ раньше обращения.");
        const minutes = sum(
          range(opened.date, day(until.date, 1))
            .filter(work)
            .map((d) =>
              Math.max(
                0,
                Math.min(d === until.date ? clock(until.time) : upper, upper) -
                  Math.max(
                    d === opened.date ? clock(opened.time) : lower,
                    lower,
                  ),
              ),
            ),
        );
        if (reply) {
          rows.push(l.id + " · до ответа " + minutes + " раб. мин");
          result[0]++;
        } else {
          rows.push(
            l.id +
              " · без ответа сотрудника на " +
              x.date +
              " " +
              x.asOf +
              " · " +
              minutes +
              " раб. мин",
          );
        }
        if (l.status === "Завершён") {
          if (reply) result[1]++;
          validate(
            l.offered &&
              l.sold &&
              l.offered >= opened.date &&
              l.offered <= l.sold,
            l.id + " · проверьте даты обращения, предложения и сделки.",
          );
          const days = (stamp(l.sold) - stamp(l.offered)) / 86400;
          rows.push(
            l.id +
              " · " +
              (days === 0
                ? "в день предложения"
                : days <= 7
                  ? "до недели"
                  : "более недели"),
          );
          const dates = groups.get(l.group) || [];
          dates.push(l.departure);
          groups.set(l.group, dates);
          totalBy(sales, (x.actual ? l.departure : l.original).slice(0, 7), 1);
        }
        if (l.status === "Закрыт")
          rows.push(l.id + " · " + (l.reason || "без причины"));
      }
      for (const [name, [all, done]] of offices)
        rows.push(
          name +
            " · " +
            (all ? Math.round((done * 100) / all) + "%" : "нет данных"),
        );
      for (const [group, dates] of groups)
        dates
          .sort()
          .slice(1)
          .forEach((d, i) =>
            rows.push(
              group +
                " · между завершёнными " +
                (stamp(d) - stamp(dates[i])) / 86400 +
                " дн.",
            ),
          );
      const samples = Array.from(leads.values())
        .map((l) => l.minutes)
        .sort((a, b) => a - b);
      const median =
        (samples[Math.floor(samples.length / 2)] +
          samples[Math.floor((samples.length - 1) / 2)]) /
        2;
      rows.push("План · " + (x.count * median) / 60 + " ч");
      rows.print = [
        "Сводка по выездам · группы от " + Math.max(5, x.threshold),
      ];
      for (const [month, n] of sales) {
        rows.push("Выезды · " + month + " · " + n);
        if (n >= Math.max(5, x.threshold)) rows.print.push(month + " · " + n);
      }
      return rows;
    },
  );

  add(
    "feed",
    "Прайсы · сроки поставки и временная цена",
    {
      price: ["Цена из прайса, ₽", 12000],
      manual: ["Временная цена, ₽", 11000],
      until: ["Возврат к прайсу", "2028-05-06"],
      date: ["Проверка", "2028-05-05"],
      files: table(
        "Ожидания по графику партнёра",
        {
          date: "День",
          expected: "Срок",
          received: "Принято",
          missing: "Отсутствует",
          closed: "Выходной",
        },
        ["2028-05-01", "10:00", "10:15", false, false],
        ["2028-05-02", "10:00", "10:00", true, true],
        ["2028-05-03", "10:00", "10:00", true, false],
      ),
    },
    (x) => {
      const rows = [
        "Из прайса · " + price(x.price),
        "Замена вручную до " + x.until + " · " + price(x.manual),
        "В примере на дату · " + price(x.date < x.until ? x.manual : x.price),
      ];
      for (const f of x.files)
        if (
          !f.closed &&
          f.date <= x.date &&
          (f.missing || f.received > f.expected)
        )
          rows.push(
            f.date +
              " · " +
              (f.missing
                ? "пропуск"
                : "опоздание " +
                  (clock(f.received) - clock(f.expected)) +
                  " мин"),
          );
      rows.archive = rows.slice();
      return rows;
    },
  );
})(typeof module === "undefined" ? TripDesk : require("./trip-desk.js"));
