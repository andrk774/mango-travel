"use strict";

// All planning data stays in the open tour. No reservations or provider
// confirmations are made from these forms.
const RouteChecks = (() => {
  const cases = {};
  const add = (id, title, fields, run) => {
    cases[id] = { title, fields, run };
  };
  const n = (label, value, min = 0, max = 100000) => ({
    label,
    value,
    type: "number",
    min,
    max,
  });
  const flag = (label, value = false) => ({ label, value, type: "checkbox" });
  const text = (label, value) => ({ label, value, type: "text" });
  const day = (label, value) => ({ label, value, type: "date" });
  const time = (label, value) => ({ label, value, type: "time" });
  const stamp = (label, value) => ({ label, value, type: "datetime-local" });
  const money = (v) =>
    v.toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " ₽";
  const minutes = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
  const require = (ok, msg) => {
    if (!ok) throw Error(msg);
  };
  const sum = (arr) => arr.reduce((a, b) => a + b, 0);
  const series = (s, min = 0, max = 10000) =>
    s.split(",").map((x) => {
      require(/^-?\d+$/.test(x.trim()) &&
        +x >= min &&
        +x <= max, "Проверьте целые значения в списке через запятую.");
      return Number(x);
    });
  const utc = (local, offset) => Date.parse(local + "Z") - offset * 60000;
  const local = (ms, offset) =>
    new Date(ms + offset * 60000).toISOString().slice(0, 16).replace("T", " ");
  const zone = (label, value) => n(label + " · минут от UTC", value, -720, 840);
  const same = (a, b) =>
    a.toLocaleLowerCase("ru-RU").trim() === b.toLocaleLowerCase("ru-RU").trim();

  add(
    "train",
    "Поезд и пересадка",
    {
      city: text("Город", "Москва"),
      station: text("Вокзал по билету", "Казанский вокзал"),
      start: stamp("От вашей станции по билету", "2028-02-27T22:00"),
      from: zone("Часы отправления", 180),
      finish: stamp("Прибытие по билету", "2028-02-28T08:00"),
      to: zone("Часы прибытия", 300),
      stop: n("Стоянка, мин", 2, 1, 600),
      first: text("Поезд до смены номера", "110"),
      second: text("Далее поезд", "111"),
      through: flag("Подтверждён сквозной вагон", true),
      change: n("Переход после отправления, мин", 120, 1),
      gap: n("Вне вагона, мин", 20),
      night: day("Ночь в спальном вагоне · день начала", "2028-02-27"),
      hotel: flag("В ту же ночь оплачено проживание в гостинице"),
      bed: flag("Прошу нижнюю полку"),
      luggage: flag("Везу велосипед"),
      allowed: flag("Место для велосипеда подтверждено"),
      carriage: n("Вагон по билету", 3, 1, 40),
      count: n("Вагонов в составе", 10, 1, 40),
      reverse: flag("Нумерация с хвоста"),
    },
    (x) => {
      const start = utc(x.start, x.from),
        finish = utc(x.finish, x.to),
        total = (finish - start) / 60000;
      require(total > 0 && total < 60 * 24 * 30, "Проверьте время и смещения.");
      const change = !same(x.first, x.second) && !x.through;
      require(!change ||
        x.change + x.gap < total, "Переход вне интервала пути.");
      require(x.carriage <= x.count, "Проверьте номер вагона.");
      const nightStart = utc(x.night + "T22:00", x.from),
        nightEnd = nightStart + 8 * 3600000;
      const windows = (
        change
          ? [
              [start, start + x.change * 60000],
              [start + (x.change + x.gap) * 60000, finish],
            ]
          : [[start, finish]]
      )
        .map(([a, b]) => [Math.max(a, nightStart), Math.min(b, nightEnd)])
        .filter(([a, b]) => a < b);

      return {
        Посадка: x.city + " · " + x.station + " · " + x.start.replace("T", " "),
        "В пути": total + " мин",
        "К выходу":
          x.stop <= 3
            ? "Короткая стоянка. Приготовиться к " +
              local(Math.max(start, finish - 5 * 60000), x.to)
            : "Стоянка " + x.stop + " мин",
        Пересадка: change ? "Нужна смена вагона" : "Без смены вагона",
        "Непрерывные окна отдыха в вагоне": change
          ? x.change + " мин и " + (total - x.change - x.gap) + " мин"
          : total + " мин",
        "Положение от головы": x.reverse
          ? x.count + 1 - x.carriage
          : x.carriage,
        Полка: x.bed
          ? "Пожелание · нижняя, требуется подтверждение"
          : "Без пожеланий",
        Велосипед: x.luggage
          ? x.allowed
            ? "По введённым данным место есть"
            : "Запросите место у перевозчика"
          : "Не заявлен",
        "Ночь в вагоне с 22 до 6 по времени отправления":
          windows
            .map(
              ([a, b]) =>
                local(a, x.from) +
                " — " +
                local(b, x.from) +
                " · " +
                (b - a) / 60000 +
                " мин",
            )
            .join(" / ") || "Нет пересечения",
        Гостиница:
          x.hotel && windows.length
            ? "Проверьте двойную оплату этой ночи"
            : x.hotel
              ? "Только гостиница"
              : "Не отмечена",
      };
    },
  );
  add(
    "bike",
    "Этап веломаршрута",
    {
      lengths: text("Участки в км через запятую", "12,8,20"),
      surface: text("Покрытия через запятую", "Асфальт,гравий,грунт"),
      heights: text("Высоты в метрах от старта по границам", "50,100,40,130"),
      forbidden: n("Номер закрытого участка, 0 если нет", 2),
      detour: flag("Объезд согласован"),
      without: text("Участки без сопровождения, 0 если нет", "1,3"),
      points: text("Подтверждённые зарядки после участков, 0 если нет", "1"),
      range: n("Запас хода, км", 25, 1),
      bikes: n("Велосипедов", 10, 1),
      space: n("Мест на стоянке", 8),
      slow: n("Медленная группа, км/ч", 10, 1, 70),
      fast: n("Быстрая группа, км/ч", 15, 1, 70),
      date: day("День этапа", "2028-03-05"),
      days: text("Дни работы мастерской от 1 до 7", "1,2,3,4,5"),
    },
    (x) => {
      const legs = series(x.lengths, 1),
        surface = x.surface.split(",").map((s) => s.trim()),
        h = series(x.heights, -500, 9000);
      const charge = series(x.points, 0, legs.length),
        carry = series(x.without, 0, legs.length);
      require(surface.length === legs.length &&
        surface.every(Boolean) &&
        h.length ===
          legs.length +
            1, "Каждому участку нужно покрытие, высот должно быть на одну больше.");
      require(x.forbidden <= legs.length &&
        x.slow <= x.fast, "Проверьте номер и скорости.");
      const day = new Date(x.date).getUTCDay() || 7,
        problem = [];
      let km = 0,
        prior = 1;
      legs.forEach((v, i) => {
        km += v;
        if (charge.includes(i + 1) || i + 1 === legs.length) {
          if (km > x.range)
            problem.push("№ " + prior + "–" + (i + 1) + " · " + km + " км");
          km = 0;
          prior = i + 2;
        }
      });
      return {
        Запрет: x.forbidden
          ? "№ " +
            x.forbidden +
            (x.detour
              ? " · используйте согласованный объезд"
              : " · нужен согласованный объезд")
          : "По вводу нет",
        "Зарядки вне запаса хода": problem.join(", ") || "Нет",
        Всего: sum(legs) + " км",
        Покрытие: legs.map((v, i) => surface[i] + " · " + v + " км").join(", "),
        "Суммарный подъём":
          sum(legs.map((_, i) => Math.max(0, h[i + 1] - h[i]))) + " м",
        "Высшая точка": Math.max(...h) + " м",
        "Багаж везти самостоятельно": carry.filter(Boolean).join(", ") || "Нет",
        Мастерская: series(x.days, 1, 7).includes(day)
          ? "Рабочий день"
          : "В этот день закрыта",
        "Нехватка мест": Math.max(0, x.bikes - x.space),
        "Ожидание на каждой встрече": legs
          .map(
            (v) =>
              Math.ceil((v * 60 * (x.fast - x.slow)) / (x.slow * x.fast)) +
              " мин",
          )
          .join(", "),
      };
    },
  );
  add(
    "museum",
    "Выставка и билеты",
    {
      date: day("День посещения", "2028-03-20"),
      first: day("Выставка с", "2028-01-01"),
      last: day("Последний день", "2028-03-18"),
      arrive: time("Приход", "17:30"),
      limit: time("Последний вход", "17:00"),
      close: time("Закрытие", "18:00"),
      people: n("Туристы", 10, 1),
      capacity: n("Мест на сеанс", 8, 1),
      price: n("Полный билет, ₽", 500),
      benefit: n("Скидка на группу, ₽", 500),
      proof: flag("Льгота подтверждена"),
      width: n("Ширина сумки, см", 45),
      max: n("Допустимо, см", 35),
      locker: text("Гардероб", "У главного входа"),
      photo: flag("Фото разрешено", true),
      flash: flag("Вспышка разрешена"),
      audio: text("Язык аудиогида", "Русский"),
      guide: text("Язык гида", "Итальянский"),
    },
    (x) => {
      require(x.first <= x.last &&
        x.limit <= x.close &&
        x.benefit <=
          x.price * x.people, "Сверьте даты, время допуска и сумму скидки.");
      const pending = x.benefit && !x.proof;
      return {
        Выставка:
          x.date < x.first || x.date > x.last
            ? "Вне срока · исключить из программы"
            : "В срок выставки",
        Вход:
          x.arrive > x.limit || x.arrive >= x.close
            ? "Невозможен · перенесите визит"
            : "До окончания допуска",
        "Нужно сеансов": Math.ceil(x.people / x.capacity),
        "Итого по группе": money(
          x.price * x.people - (x.proof ? x.benefit : 0),
        ),
        "Неподтверждённая льгота": money(pending ? x.benefit : 0),
        Гардероб: x.width > x.max ? x.locker : "Размер в пределах ограничения",
        Фото: !x.photo
          ? "Запрещено"
          : x.flash
            ? "Разрешено со вспышкой"
            : "Только без вспышки",
        Аудиогид: x.audio,
        Экскурсовод: x.guide,
      };
    },
  );
  add(
    "pass",
    "Музейный абонемент и залы",
    {
      fee: n("Абонемент, ₽", 900),
      included: text("Музеи в программе через запятую", "А,Б"),
      visits: text("Выбранные музеи", "А,Б,В"),
      costs: text("Цены по порядку, ₽", "500,700,300"),
      artist: text("Автор", "Шишкин"),
      rooms: text("Залы с работами этого автора", "3,4,5"),
      closed: text("Залы на ремонте, 0 если нет", "4"),
    },
    (x) => {
      const incl = x.included.split(",").map((s) => s.trim()),
        visit = x.visits.split(","),
        prices = series(x.costs);
      require(visit.length === prices.length &&
        visit.every((v) => v.trim()), "Для каждого музея укажите цену.");
      const closed = series(x.closed),
        rooms = series(x.rooms, 1).filter((n) => !closed.includes(n));
      return {
        "Без абонемента": money(sum(prices)),
        "С абонементом": money(
          x.fee +
            sum(prices.filter((_, i) => !incl.some((z) => same(z, visit[i])))),
        ),
        [x.artist + " · доступные залы"]:
          rooms.join(", ") || "Все залы закрыты",
      };
    },
  );
  add(
    "meal",
    "Питание в день выезда",
    {
      date: day("Выезд", "2028-02-01"),
      breakfast: time("Начало завтрака", "07:00"),
      depart: time("Начало экскурсии", "06:30"),
      included: flag("Завтрак включён", true),
      lunch: flag("Обед включён в экскурсию"),
      cancelled: flag("Экскурсия отменена"),
      allergens: flag("Кухня подтвердила состав и аллергены"),
      stop: time("Остановка в столовой", "15:15"),
      pause: time("Перерыв с", "15:00"),
      resume: time("Перерыв до", "15:30"),
      order: stamp("Момент запроса", "2028-01-31T19:00"),
      limit: stamp("Заказ до", "2028-01-31T18:00"),
      menu: text("Тип меню для кухни", "Вегетарианское"),
      count: n("Порций", 2, 1, 1000),
      month: n("Сезон сбора с месяца", 6, 1, 12),
      last: n("По месяц", 8, 1, 12),
    },
    (x) => {
      const pickup = x.included && !x.cancelled && x.breakfast >= x.depart;
      const m = Number(x.date.slice(5, 7));
      const active =
        x.month <= x.last
          ? m >= x.month && m <= x.last
          : m >= x.month || m <= x.last;
      require(x.pause <= x.resume, "Сверьте перерыв столовой.");
      const report = {
        Завтрак: !x.included
          ? "Самостоятельно"
          : pickup
            ? "Включён · запросите сухой паёк"
            : "Включён",
        Обед: x.lunch && !x.cancelled ? "С экскурсией" : "Самостоятельно",
        "Проверка состава": x.allergens
          ? "Получено подтверждение кухни. Уточните риск перекрёстного контакта."
          : "Состав неизвестен. Обязательно уточните у кухни.",
        Столовая:
          x.stop >= x.pause && x.stop < x.resume
            ? "Закрыта на перерыв"
            : "Вне перерыва · сверьте график",
        "Срок запроса":
          x.order > x.limit
            ? "Приём завершён · свяжитесь с представителем"
            : "Можно уточнить у кухни",
        "Текст запроса для кухни":
          x.date + " · " + x.menu + " · " + x.count + " порц.",
      };
      if (active) report["По сезону"] = "Уточните возможность сбора ягод";
      return report;
    },
  );
  add(
    "car",
    "Автотур и парковка",
    {
      enter: stamp("Заезд · часы стоянки", "2028-06-10T20:00"),
      leave: stamp("Выезд · часы стоянки", "2028-06-11T08:00"),
      rate: n("Цена дня или суток, ₽", 500),
      vehicle: n("Автомобиль с боксом, см", 220, 1),
      garage: n("Высота въезда, см", 200, 1),
      distance: n("Общий пробег, км", 250),
      usage: n("Литров на 100 км", 8),
      price: n("Цена литра, ₽", 60),
      toll: n("Плата по пути туда, ₽", 300),
      back: n("Плата обратно, ₽", 0),
      hotel: flag("Номер отеля подтверждён", true),
      parking: flag("Стоянка подтверждена"),
      rental: flag("Арендованный автомобиль", true),
      permitted: flag("Маршрут в разрешённой зоне"),
      returnAt: time("Возврат ключей", "01:00"),
      from: time("Офис открыт с", "09:00"),
      to: time("До", "19:00"),
      box: flag("Ящик для ключей подтверждён"),
    },
    (x) => {
      // Calendar dates are civil labels. Charge days exclude the instant of exit.
      const start = utc(x.enter, 0),
        end = utc(x.leave, 0);
      require(end > start &&
        x.from < x.to, "Проверьте интервал парковки и часы офиса.");
      const calendar =
          Math.floor((end - 1) / 86400000) - Math.floor(start / 86400000) + 1,
        days = Math.ceil((end - start) / 86400000);
      const fuel = (x.distance * x.usage * x.price) / 100;
      const result = {
        Въезд:
          x.vehicle >= x.garage
            ? "Недостаточный запас высоты"
            : "По высоте проходит",
        "Календарные дни": calendar + " · " + money(calendar * x.rate),
        "Сутки по введённым часам": days + " · " + money(days * x.rate),
        Топливо: money(fuel),
        "Дорога с платными участками": money(fuel + x.toll + x.back),
        Номер: x.hotel ? "По вашим данным подтверждён" : "Не подтверждён",
        Парковка: x.parking
          ? "По вашим данным подтверждена"
          : "Не подтверждена",
      };
      if (x.rental) {
        result["Территория"] = x.permitted
          ? "В разрешённой зоне"
          : "Сначала согласуйте выезд";
        result["Возврат"] =
          x.returnAt >= x.from && x.returnAt < x.to
            ? "В офисе"
            : x.box
              ? "В ящик"
              : "Вне часов офиса · подтвердите ящик для ключей";
      }
      return result;
    },
  );

  add(
    "port",
    "Круиз и береговой трансфер",
    {
      old: text("Подтверждённый порт встречи", "Сочи"),
      port: text("Нынешний порт", "Новороссийск"),
      leave: stamp("Отход по судовым часам", "2028-03-05T18:00"),
      ship: zone("Судно", 180),
      shore: zone("Порт", 240),
      duration: n("Стоянка, мин", 240, 1, 4320),
      landing: n("Выход, мин", 30),
      boarding: n("Запас на посадку, мин", 30),
      tender: flag("Высадка на рейде"),
      wait: n("Дополнительно на катер, мин", 20),
      passengers: n("Пассажирских билетов", 5, 1, 100),
      vehicle: flag("Нужно перевезти автомобиль", true),
      reserved: flag("Есть отдельная бронь автомобиля"),
      blocked: flag("Обзор из каюты ограничен"),
      days: n("Дней в море до порта", 2, 0, 60),
    },
    (x) => {
      const extra = x.tender ? x.wait : 0;
      const instant = utc(x.leave, x.ship) - (x.boarding + extra) * 60000;
      const time = x.duration - x.landing - x.boarding - extra;
      const result = {
        "Место встречи": same(x.old, x.port)
          ? "Порт не изменился"
          : "Порт изменился · заново подтвердите встречу",
        "Крайнее возвращение · судно": local(instant, x.ship),
        "Тот же момент · порт": local(instant, x.shore),
        Катер: extra + " мин",
        "На берегу": time > 0 ? time + " мин" : "Для выхода нет времени",
        "Билеты пассажиров": x.passengers,
        "Перевозка автомобиля": x.vehicle
          ? x.reserved
            ? "Отдельно подтверждена"
            : "Место не подтверждено"
          : "Не требуется",
        Каюта: x.blocked ? "Обзор ограничен" : "Ограничение не указано",
      };
      if (x.days) {
        result["В море"] = x.days + " дн. без береговых экскурсий";
        result["Связь"] =
          "Морская сеть может стоить дороже роуминга. Уточните тариф до выхода в море.";
      }
      return result;
    },
  );

  add(
    "fitting",
    "Прокат и примерка",
    {
      people: n("Участников", 5, 1, 100),
      desks: n("Стоек", 2, 1, 100),
      start: time("Начало", "09:00"),
      length: n("На примерку, мин", 15, 1, 180),
      out: n("Провоз своего комплекта туда, ₽", 1500),
      back: n("Обратно, ₽", 1500),
      rent: n("Аренда за день, ₽", 600),
      days: n("Дней аренды", 4, 1, 90),
      elsewhere: flag("Сдать в другом пункте"),
      extra: n("Стоимость возврата в другом пункте, ₽", 500),
    },
    (x) => {
      const count = Math.ceil(x.people / x.desks),
        plan = [];
      require(minutes(x.start) + x.length * count <=
        1440, "Не хватает времени в день выдачи.");
      for (let i = 0; i < count; i++) {
        const t = minutes(x.start) + i * x.length;
        plan.push(
          String(Math.floor(t / 60)).padStart(2, "0") +
            ":" +
            String(t % 60).padStart(2, "0") +
            " · № " +
            (1 + i * x.desks) +
            "–" +
            Math.min(x.people, (i + 1) * x.desks),
        );
      }
      return {
        Интервалов: count,
        "Расписание по номерам участников": plan.join(" / "),
        "Провоз своего туда и обратно": money(x.out + x.back),
        "Доплата за возврат": money(x.elsewhere ? x.extra : 0),
        "Аренда на человека": money(
          x.rent * x.days + (x.elsewhere ? x.extra : 0),
        ),
      };
    },
  );

  add(
    "mealplan",
    "Питание на каждый день",
    {
      first: day("Первый день", "2028-06-10"),
      breakfasts: text("Дни с завтраком через запятую", "1,2,3"),
      excursions: text("Дни с экскурсионным обедом", "1,2"),
      removed: text("Отменённые экскурсии · 0, если нет", "2"),
      days: n("Дней", 3, 1, 90),
      group: text(
        "Подтверждённые блюда и порции · по строке через ;",
        "Борщ 3;Плов 2;Борщ 4",
      ),
      hour: time("Обед с", "13:00"),
      duration: n("Продолжительность обеда, мин", 40, 1, 180),
      coords: text(
        "Учебные координаты через ; · широта, долгота",
        "55.748,37.608;55.749,37.61",
      ),
      locations: text(
        "Столовые · название, адрес | часы работы | перерыв или нет",
        "Чайная, Невская 3|09:00-18:00|13:30-14:00;Обед, Мира 1|09:00-19:00|нет",
      ),
    },
    (x) => {
      const start = Date.parse(x.first + "T00:00:00Z");
      const [breakfast, lunch, cancel] = [
        x.breakfasts,
        x.excursions,
        x.removed,
      ].map((s) => new Set(series(s, 0, x.days)));
      const result = {};
      for (let i = 1; i <= x.days; i++) {
        const label = new Date(start + (i - 1) * 86400000)
          .toISOString()
          .slice(0, 10);
        result[label] =
          "Завтрак " +
          (breakfast.has(i) ? "включён" : "самостоятельно") +
          " · обед " +
          (lunch.has(i) && !cancel.has(i)
            ? "включён в экскурсию"
            : lunch.has(i)
              ? "самостоятельно · экскурсия отменена"
              : "самостоятельно");
      }
      const dishes = new Map();
      for (const item of x.group.split(";")) {
        const m = item.trim().match(/^(.+?)\s+([1-9]\d{0,2})$/u);
        require(m, "Для каждого блюда укажите название и число подтверждённых порций.");
        const k = m[1].trim().toLocaleLowerCase("ru-RU");
        dishes.set(k, (dishes.get(k) || 0) + Number(m[2]));
      }
      result["Заявка на кухню"] =
        Array.from(dishes, ([d, v]) => d + " × " + v).join(" · ") +
        " · всего " +
        sum([...dishes.values()]);
      function hours(s) {
        require(/^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$/.test(
          s,
        ), "Часы работы и перерыва укажите как 09:00-18:00.");
        const [a, b] = s.split("-").map(minutes);
        require(a < b, "Интервал в пределах одного дня.");
        return [a, b];
      }
      const at = minutes(x.hour),
        end = at + x.duration;
      positions(x.coords, x.locations.split(";").length);
      x.locations.split(";").forEach((row, i) => {
        const [name, schedule, pause] = row.split("|").map((v) => v.trim());
        require(name && pause, "Укажите адрес и часы работы каждой столовой.");
        const [a, b] = hours(schedule);
        const [p, q] = pause === "нет" ? [0, 0] : hours(pause);
        result["Столовая " + (i + 1)] =
          name +
          " · " +
          (a <= at && end <= b && (p >= end || q <= at)
            ? "открыта всё время обеда"
            : "закрыта в это время");
      });
      return result;
    },
  );

  add(
    "roadbook",
    "Дорожная памятка для двух водителей",
    {
      arrival: stamp("Планируемый въезд", "2028-07-01T11:00"),
      start: day("Первый день ограничений", "2028-06-05"),
      end: day("Последний день", "2028-07-04"),
      from: time("Закрыто с", "08:00"),
      to: time("До", "18:00"),
      source: text(
        "Источник правила · сверьте перед поездкой",
        "Учебная схема центра",
      ),
      legs: text("Минуты между площадками через запятую", "60,45,135,60"),
      drivers: text("Водитель 1 или 2 на каждом участке", "1,1,2,1"),
      limit: n("Остановки не реже, мин", 120, 10, 480),
      selected: n("Памятка для водителя", 2, 1, 2),
    },
    (x) => {
      const legs = series(x.legs, 1, 1440),
        crew = series(x.drivers, 1, 2);
      require(legs.length === crew.length &&
        x.start <= x.end &&
        x.from <
          x.to, "Проверьте число участков, даты и часы ограничения в пределах дня.");
      const date = x.arrival.slice(0, 10),
        hour = x.arrival.slice(11);
      const block =
        x.start <= date && date <= x.end && x.from <= hour && hour < x.to;
      const plan = [],
        stops = [];
      let elapsed = 0;
      legs.forEach((v, i) => {
        if (crew[i] !== x.selected) return;
        if (crew[i - 1] !== x.selected) elapsed = 0;
        if (elapsed + v > x.limit) {
          stops.push(
            "Перед № " +
              (i + 1) +
              (v > x.limit
                ? " · последняя площадка перед длинным участком, найдите дополнительную остановку"
                : " · перерыв"),
          );
          elapsed = 0;
        }
        elapsed += v;
        plan.push(
          "№ " +
            (i + 1) +
            " · " +
            v +
            " мин" +
            (i && crew[i - 1] !== x.selected
              ? " · смена у начала участка"
              : ""),
        );
      });
      return {
        "Въезд по указанному правилу":
          (block ? "ограничен" : "вне ограничения") +
          " · " +
          x.from +
          "–" +
          x.to +
          " · " +
          x.source,
        "За рулём": plan.join(" / ") || "Нет участков",
        Площадки: stops.join(" / ") || "Интервал не превышен",
      };
    },
  );

  add(
    "cabins",
    "Палубы и повторные заходы",
    {
      cabins: text(
        "Каюты · номер | сверху | снизу | рядом | обзор",
        "24|лифт|сцена|выход на палубу|мешает шлюпка;26|каюта|каюта|лифт|открытый",
      ),
      chosen: text("Номер каюты", "24"),
      port: text("Порт", "Сочи"),
      first: day("Первая экскурсия", "2028-05-01"),
      second: day("Повторное посещение", "2028-05-07"),
      removed: day("Отмена экскурсии на дату", "2028-05-01"),
    },
    (x) => {
      const result = {};
      const chambers = new Set();
      for (const line of x.cabins.split(";")) {
        const values = line.split("|").map((v) => v.trim());
        const [id, above, below, near, view] = values;
        require(values.length === 5 &&
          values.every(Boolean) &&
          !chambers.has(id), "Введите разные номера и все сведения по каютам.");
        chambers.add(id);
        result["Обзор из № " + id] = view;
        if (id === x.chosen.trim())
          result["Соседи № " + id] =
            "сверху " + above + " · снизу " + below + " · рядом " + near;
      }
      require(chambers.has(x.chosen.trim()) &&
        x.second > x.first, "Сверьте номер и даты повторного захода.");
      for (const d of [x.first, x.second])
        result[x.port + " · " + d] =
          x.removed === d ? "Экскурсия отменена" : "Экскурсия в плане";
      return result;
    },
  );

  function positions(value, count) {
    const points = value.split(";").map((line) => {
      const pair = line.split(",").map((s) => s.trim());
      require(pair.length === 2 &&
        pair.every((s) => s && Number.isFinite(+s)) &&
        Math.abs(+pair[0]) <= 90 &&
        Math.abs(+pair[1]) <= 180, "Проверьте широту и долготу.");
      return { lat: +pair[0], lon: +pair[1] };
    });
    require(points.length ===
      count, "Укажите по одной паре координат на адрес.");
    return unroll(points);
  }

  function canteens(target, raw, result) {
    const points = positions(raw.coords, raw.locations.split(";").length);
    const x0 = Math.min(...points.map((p) => p[1])),
      y0 = Math.max(...points.map((p) => p[0]));
    const w = Math.max(...points.map((p) => p[1])) - x0,
      h = y0 - Math.min(...points.map((p) => p[0]));
    const canvas = document.createElement("canvas");
    canvas.width = 580;
    canvas.height = 320;
    canvas.style.width = "100%";
    canvas.setAttribute(
      "aria-label",
      "Схема расположения столовых по координатам. Крестом отмечены закрытые.",
    );
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#e1f2ef";
    ctx.fillRect(0, 0, 580, 320);
    ctx.font = "bold 22px system-ui";
    ctx.textAlign = "center";
    ctx.fillStyle = "#124a5f";
    ctx.fillText("↑ Север", 290, 29);
    for (const [i, [y, x]] of points.entries()) {
      const sx = w ? 42 + (495 * (x - x0)) / w : 290,
        sy = h ? 70 + (200 * (y0 - y)) / h : 160;
      const label = result["Столовая " + (i + 1)];
      const open = label.endsWith("открыта всё время обеда");
      ctx.fillStyle = open ? "#106348" : "#992d13";
      ctx.beginPath();
      ctx.arc(sx, sy, 30, 0, 2 * Math.PI);
      ctx.fill();
      ctx.fillStyle = "white";
      ctx.fillText(String(i + 1) + (open ? " ✓" : " ×"), sx, sy + 8);
    }
    target.append(canvas);
    raw.coords.split(";").forEach((coords, i) => {
      const a = document.createElement("a");
      a.textContent = "Показать в навигаторе · № " + (i + 1);
      a.href = "geo:" + coords.split(",").map(Number).join(",");
      const p = document.createElement("p");
      p.append(a);
      target.append(p);
    });
  }

  function unroll(points) {
    const coords = [];
    for (const { lat, lon } of points) {
      const prev = coords.at(-1);
      let lng = lon;
      if (prev) lng += 360 * Math.round((prev[1] - lng) / 360);
      coords.push([lat, lng]);
    }
    return coords;
  }
  function distance(a, b) {
    const r = Math.PI / 180;
    const h =
      Math.sin((r * (a.lat - b.lat)) / 2) ** 2 +
      Math.cos(r * a.lat) *
        Math.cos(r * b.lat) *
        Math.sin((r * (a.lon - b.lon)) / 2) ** 2;
    return 12742 * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  function assess(t, lat, lon) {
    const point = { lat, lon };
    const closest = Math.min(...t.points.map((p) => distance(point, p)));
    const swapped =
      Math.abs(lon) <= 90 &&
      t.points.some((p) => distance({ lat: lon, lon: lat }, p) < 10);
    return closest > 150
      ? "Нужна ручная проверка" + (swapped ? " · возможно, перепутаны оси" : "")
      : "Расстояние по прямой до ближайшей точки · " +
          closest.toFixed(2) +
          " км";
  }

  function evaluate(id, raw = {}) {
    const { fields, run } = cases[id],
      values = {};
    for (const [key, f] of Object.entries(fields)) {
      let v = raw[key] ?? f.value;
      if (f.type === "number") {
        require(v !== "" &&
          Number.isSafeInteger(+v) &&
          +v >= f.min &&
          +v <= f.max, "Проверьте «" + f.label + "».");
        v = Number(v);
      }
      if (f.type === "text")
        require(v.trim().length && v.length <= 200, "Заполните «" +
          f.label +
          "».");
      if (f.type === "datetime-local" || f.type === "date")
        require(Number.isFinite(Date.parse(v)) &&
          /^(19|20|21)\d\d-/.test(v), "Проверьте дату.");
      values[key] = v;
    }
    return run(values);
  }

  function tracks(t, data) {
    require(Array.isArray(data) &&
      data.length &&
      data.length <= 500, "Ожидается от 1 до 500 участков.");
    require(t?.points
      ?.length, "Нет контрольных точек у тура. Нужна ручная проверка.");
    let total = 0;
    function verify(path) {
      require(Array.isArray(path) &&
        path.length >= 2, "Нужно хотя бы две точки на участок.");
      total += path.length;
      require(total <= 10000, "Не больше 10 тысяч точек.");
      for (const p of path) {
        require(Number.isFinite(p?.lat) &&
          Number.isFinite(p?.lon) &&
          Math.abs(p.lat) <= 90 &&
          Math.abs(p.lon) <= 180, "Проверьте диапазоны широты и долготы.");
        if (!t.points.some((q) => distance(p, q) <= 150))
          throw Error(
            "Точка " +
              p.lat +
              ", " +
              p.lon +
              " вне области маршрута. " +
              assess(t, p.lat, p.lon),
          );
      }
    }
    const days = new Map();
    for (const [i, s] of data.entries()) {
      require(Number.isInteger(s?.day) &&
        s.day > 0 &&
        s.day <= 365 &&
        typeof s.closed === "boolean", "Проверьте день и отметку о запрете.");
      verify(s.points);
      const day = days.get(s.day) || {
        day: s.day,
        parts: [],
        km: 0,
        closed: [],
        blocked: false,
      };
      if (s.closed) {
        day.closed.push(i + 1);
        if (!s.detour) day.blocked = true;
        else {
          verify(s.detour);
          require(distance(s.detour[0], s.points[0]) < 0.1 &&
            distance(s.detour.at(-1), s.points.at(-1)) <
              0.1, "Объезд должен соединять те же точки с допуском до 100 м.");
          require(s.detour.length !== s.points.length ||
            s.detour.some(
              (p, i) => distance(p, s.points[i]) > 0.001,
            ), "Объезд повторяет закрытый участок.");
        }
      }
      const path = s.closed ? s.detour : s.points;
      if (path) {
        for (let j = 1; j < path.length; j++)
          day.km += distance(path[j - 1], path[j]);
        day.parts.push(path);
      }
      days.set(s.day, day);
    }
    return [...days.values()].sort((a, b) => a.day - b.day);
  }
  function gpx(d, approved) {
    require(!d.blocked &&
      (!d.closed.length || approved), "Нужен согласованный объезд.");
    const xml = d.parts
      .map(
        (path) =>
          "<trkseg>" +
          path
            .map(
              (p) =>
                '<trkpt lat="' +
                p.lat.toFixed(7) +
                '" lon="' +
                p.lon.toFixed(7) +
                '"/>',
            )
            .join("") +
          "</trkseg>",
      )
      .join("");
    return (
      '<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="Mango Travel" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>День ' +
      d.day +
      "</name>" +
      xml +
      "</trk></gpx>"
    );
  }
  function importBike(t) {
    const file = document.getElementById("bike-track");
    if (!file) return;
    const box = file.parentElement.nextElementSibling;
    let pending = 0;
    file.onchange = async () => {
      const id = ++pending;
      box.replaceChildren();
      try {
        const f = file.files[0];
        if (!f) return;
        require(f.size <= 1048576, "Файл больше 1 МБ.");
        const source = await f.text();
        if (id !== pending) return;
        for (const d of tracks(t, JSON.parse(source))) {
          const row = document.createElement("p");
          row.textContent =
            "День " +
            d.day +
            " · " +
            (d.blocked ? "нет объезда" : d.km.toFixed(2) + " км");
          box.append(row);
          const confirm = document.createElement("input");
          if (d.closed.length) {
            const warning = document.createElement("strong");
            warning.textContent =
              " · Запрет на участках № " + d.closed.join(", ");
            row.append(warning);
            if (d.blocked) continue;
            confirm.type = "checkbox";
            const label = document.createElement("label");
            label.className = "check";
            label.append(confirm, "Объезд согласован");
            row.append(label);
          }
          const save = document.createElement("button");
          save.type = "button";
          save.className = "soft";
          save.textContent = "Выбрать и скачать GPX";
          save.disabled = !!d.closed.length;
          confirm.onchange = () => (save.disabled = !confirm.checked);
          save.onclick = () => {
            const link = document.createElement("a");
            link.download = "day-" + d.day + ".gpx";
            link.href = URL.createObjectURL(
              new Blob([gpx(d, confirm.checked)], {
                type: "application/gpx+xml",
              }),
            );
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
          };
          row.append(save);
        }
      } catch (e) {
        if (id === pending)
          box.textContent =
            e instanceof SyntaxError ? "Проверьте синтаксис JSON." : e.message;
      }
    };
  }

  function bind(t) {
    importBike(t);
    const panel = document.getElementById("route-checks");
    if (!panel) return;
    const select = panel.querySelector("select"),
      form = panel.querySelector("form"),
      target = panel.querySelector("output");
    for (const [key, s] of Object.entries(cases))
      select.add(new Option(s.title, key));
    select.onchange = () => {
      const fields = form.querySelector(".mt-window");
      target.replaceChildren();
      fields.replaceChildren();
      for (const [key, f] of Object.entries(cases[select.value].fields)) {
        const label = document.createElement("label"),
          input = document.createElement("input");
        input.type = f.type;
        input.name = key;
        label.textContent = f.label;
        if (f.type === "checkbox") {
          label.className = "check";
          input.checked = f.value;
          label.prepend(input);
        } else {
          input.required = true;
          input.value = f.value;
          if (f.type === "number") {
            input.min = f.min;
            input.max = f.max;
          }
          if (f.type === "text") input.maxLength = 200;
          label.append(input);
        }
        fields.append(label);
      }
    };
    form.oninput = () => target.replaceChildren();
    form.onsubmit = (e) => {
      e.preventDefault();
      target.replaceChildren();
      try {
        const raw = Object.fromEntries(
          [...form.querySelectorAll("input")].map((n) => [
            n.name,
            n.type === "checkbox" ? n.checked : n.value,
          ]),
        );
        const result = evaluate(select.value, raw);
        for (const [k, v] of Object.entries(result)) {
          const p = document.createElement("p");
          p.textContent = k + " · " + v;
          target.append(p);
        }
        if (select.value === "mealplan") canteens(target, raw, result);
      } catch (err) {
        target.textContent = err.message;
      }
    };
    select.onchange();
    const geo = document.getElementById("check-coords");
    if (geo) {
      geo.oninput = () => geo.querySelector("output").replaceChildren();
      geo.onsubmit = (e) => {
        e.preventDefault();
        geo.querySelector("output").textContent = assess(
          t,
          Number(geo.elements.lat.value),
          Number(geo.elements.lon.value),
        );
      };
    }
  }
  return { tracks, gpx, bind, evaluate, cases, distance, unroll, assess };
})();
if (typeof module !== "undefined") module.exports = RouteChecks;
