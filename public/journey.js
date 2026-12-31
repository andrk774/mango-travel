"use strict";
// A scoped instance per screen. The server re-checks all order references, staff
// permissions and the revision on each request. Local tools submit no network data.
window.renderJourney = async function (root) {
  const html = esc,
    sum = money;
  const panels = {
    shift: "Смена",
    funds: "Смета",
    docs: "Документы",
    cases: "Претензии",
    metrics: "Отчёты",
  };
  const issues = {
    room: "Номер",
    noise: "Шум",
    food: "Питание",
    access: "Доступность",
  };
  const reasons = {
    price: "Цена",
    dates: "Даты",
    rooms: "Размещение",
    route: "Маршрут",
    other: "Другое",
  };
  const parts = {
    voucher: "Ваучер",
    policy: "Полис",
    tickets: "Билеты",
    itinerary: "Маршрут",
  };
  const language = {
    ru: "Русский",
    en: "English",
    fr: "Français",
    es: "Español",
    de: "Deutsch",
  };
  const requests = {
    ru: "Просим сохранить номер для позднего заселения.",
    en: "Please hold our room for a late check-in.",
    fr: "Merci de conserver notre chambre pour une arrivée tardive.",
    es: "Por favor, reserve nuestra habitación para una llegada tardía.",
    de: "Bitte halten Sie unser Zimmer für eine späte Anreise frei.",
  };
  const para = (s) => "<p>" + html(s) + "</p>";
  const line = (a, b) =>
    "<div class='jd-line'><b>" +
    html(a) +
    "</b><span>" +
    html(b) +
    "</span></div>";
  const card = (name, body) =>
    "<section class='hub-card'><h2>" +
    html(name) +
    "</h2>" +
    body +
    "</section>";
  const more = (name, body) =>
    "<details><summary>" + html(name) + "</summary>" + body + "</details>";
  const grid = (...v) => '<div class="hub-grid">' + v.join("") + "</div>";
  const section = (name) => root.querySelector(name);
  const list = (items, fn, empty = "Пока нет записей") =>
    items.length ? items.map(fn).join("") : para(empty);
  const field = (k, label, val = "", type = "text", props = "required") =>
    `<label>${html(label)}<input name="${k}" type="${type}" value="${html(val)}" ${props}>${""}</label>`;
  const text = (k, l, val = "") =>
    field(k, l, val, "text", 'required maxlength="100"');
  const ref = (k, l) =>
    field(k, l, "", "text", 'required pattern="[A-Za-z0-9_\\-]{2,42}"');
  const num = (k, l, v = 0, min = 0, max = 500000000) =>
    field(k, l, v, "number", `required step="1" min="${min}" max="${max}"`);
  const yes = (k, l, checked = false) =>
    `<label class="jd-check"><input type="checkbox" name="${k}" ${checked ? "checked" : ""}>${html(l)}</label>`;
  const option = (v, l) => `<option value="${html(v)}">${html(l)}</option>`;
  const pick = (k, l, values) =>
    `<label>${html(l)}<select name="${k}" required>${Object.entries(values)
      .map(([v, label]) => option(v, label))
      .join("")}</select></label>`;
  const button = (key, l) =>
    `<button type="button" class="soft" data-jump="${key}">${html(l)}</button>`;
  const form = (k, fields, label = "Сохранить") =>
    `<form data-jd="${k}">${fields}<button type="submit" class="soft">${html(label)}</button><p role="alert"></p><output aria-live="polite"></output></form>`;
  const slot = (s) => field("target", "", s, "hidden", "");
  const instant = (k, label, v = "") =>
    field(k, label + " · время устройства", v, "datetime-local");
  const at = (n, zone) =>
    new Date(n * 1000).toLocaleString("ru-RU", {
      dateStyle: "short",
      timeStyle: "short",
      timeZone: zone,
    });
  const endDate = (start, n) =>
    new Date(Date.parse(start) + 86400000 * n).toISOString().slice(0, 10);
  const rootId = "journey/";
  let snapshot = await api("journey"),
    staff = snapshot.staff,
    selected =
      snapshot.orders.find((z) => z.code === params.get("trip")) ||
      snapshot.orders[0];
  let tab = params.has("edition")
    ? "docs"
    : params.has("estimate")
      ? "funds"
      : staff
        ? "shift"
        : "docs";
  let o,
    rev = 0,
    busy = false;
  const all = (k) => o.events.filter((e) => e.kind === k);
  const recent = (k) => all(k).at(-1);
  const due = () => snapshot.queue.filter((t) => t.due < snapshot.now);
  const inView = () => root.isConnected;
  const keys = (o) => Array.from({ length: o.people }, (_, i) => i + 1);
  const summary = () =>
    line("После корректировок", sum(o.fin.net)) +
    line("Зачтено в учебной смете", sum(o.fin.applied)) +
    line("Осталось", sum(o.fin.balance)) +
    (o.fin.over ? para("Излишек для ручной сверки · " + sum(o.fin.over)) : "");
  const link = (key, v, title) =>
    `<a class="text" href="?section=journey&amp;trip=${encodeURIComponent(o.code)}&amp;${key}=${v}">${html(title)}</a>`;
  const top =
    () => `<div class="jd-top"><label>Поездка<select id="jd-order">${snapshot.orders.map((t) => option(t.code, t.code + " · " + t.title + " · " + t.start)).join("")}</select></label>${button("refresh", "Обновить")}</div>
     <div class="hub-line" aria-label="Разделы поездки">${Object.keys(panels)
       .filter((k) => staff || !["shift", "metrics"].includes(k))
       .map(
         (k) =>
           `<button type="button" class="${tab === k ? "primary" : "soft"}" data-jump="${k}" aria-pressed="${tab === k}">${panels[k]}</button>`,
       )
       .join("")}</div>`;
  function shift() {
    const flight = recent("departure"),
      cover = recent("cover"),
      bus = recent("bus"),
      hotel = recent("hotel");
    const task = (t) =>
      line(
        t.code + " · " + at(t.due),
        (t.task || t.flight) + " · " + t.contact,
      );
    const promises = o.events.filter(
      (r) =>
        ["promise", "partner"].includes(r.kind) &&
        !all("done").some((t) => t.target === r.id),
    );
    const reminder = (k) =>
      form(
        k,
        text(
          "task",
          k === "promise" ? "Обещанное действие" : "Номер запроса партнёру",
        ) +
          instant("due", "Срок ответа") +
          text("contact", "Служебный контакт"),
        "Добавить",
      );
    const seatList = keys(o)
      .map((i) =>
        o.boarded.includes(i)
          ? para("Место " + i + " · на борту")
          : yes("seat" + i, "Место " + i, staged(o.code).includes(i)),
      )
      .join("");
    return grid(
      card(
        "К концу смены",
        "<h3>Принять на время отпуска · 24 ч</h3>" +
          snapshot.vacation
            .map(
              (x) =>
                `<p><a href="/admin?section=journey&trip=${encodeURIComponent(x.code)}">${html(x.code)} · ${html(x.flight)} · ${html(at(x.departure))}</a></p>`,
            )
            .join("") +
          "<h3>Вылеты до открытия без трансфера · 24 ч</h3>" +
          list(
            snapshot.queue.filter((t) => t.kind === "early"),
            task,
          ) +
          "<h3>Просрочено</h3>" +
          list(due(), task) +
          more(
            "Ближайшие обещания",
            list(
              snapshot.queue.filter(
                (t) => t.kind !== "early" && t.due >= snapshot.now,
              ),
              task,
            ),
          ),
      ),
      card(
        "Контакты по заявке",
        (o.until
          ? line(
              o.call_mine ? "Ваш разговор" : "Коллега звонит",
              "До " + at(o.until),
            ) + (o.call_mine ? form("hangup", "", "Завершить звонок") : "")
          : form("call", "", "Отметить начало звонка")) +
          para(
            "Отметка снимается через пять минут. Обновите раздел, чтобы проверить статус.",
          ) +
          list(
            promises,
            (t) =>
              line(t.task, at(t.due) + " · " + t.contact) +
              form("done", slot(t.id), "Закрыть задачу"),
            "Обещаний нет",
          ) +
          more("Обещание туристу", reminder("promise")) +
          more(
            "Другой контакт до выдачи",
            form(
              "contact",
              pick("via", "Канал", {
                письмо: "Письмо",
                диалог: "Диалог",
                встреча: "Встреча",
                чат: "Чат",
              }) + yes("delivered", "Документы выданы"),
            ),
          ) +
          more("Ждём партнёра", reminder("partner")),
      ),
      card(
        "Вылет и подмена",
        line("Ответственный", o.manager || "Не назначен") +
          (flight
            ? line(
                flight.flight,
                at(flight.departure, flight.office) +
                  " · " +
                  flight.office +
                  " · " +
                  flight.duty,
              )
            : "") +
          (cover ? line("Заместитель", cover.substitute) : "") +
          (cover &&
          cover.substitute === o.account &&
          !all("accept_cover").some((e) => e.accepted === cover.id)
            ? form("accept_cover", "", "Принять заявку")
            : "") +
          (snapshot.team.length > 1
            ? more(
                "Передать коллеге",
                form(
                  "cover",
                  yes(
                    "vacation",
                    "Передача вылета ближайших суток на время отпуска",
                  ) +
                    pick(
                      "substitute",
                      "Кому",
                      Object.fromEntries(
                        snapshot.team
                          .filter((a) => a !== o.account)
                          .map((a) => [a, a]),
                      ),
                    ),
                  "Запросить подтверждение",
                ),
              )
            : para("Для подмены добавьте второго сотрудника.")) +
          more(
            "Уточнить вылет",
            form(
              "departure",
              ref("flight", "Рейс") +
                instant("departure", "Вылет", o.start + "T05:00") +
                text("office", "Часовой пояс офиса", "Europe/Moscow") +
                num("opens", "Открытие, час", 9, 0, 23) +
                text("duty", "Контакт дежурного") +
                yes("arranged", "Трансфер подтверждён") +
                yes("moved", "Уже пересадили"),
            ),
          ) +
          (o.eligible.length
            ? more(
                "Сообщение о замене",
                form(
                  "dispatch",
                  para(
                    "Только в кабинетах указанных заявок. Учитывается рейс и время, пересаженные исключены.",
                  ) +
                    o.eligible.map((c) => yes("to_" + c, c)).join("") +
                    text("text", "Новый порядок посадки"),
                  "Разместить в кабинетах",
                ),
              )
            : ""),
      ),
      card(
        "Связь с отелем",
        (hotel
          ? line(hotel.hotel, hotel.local) +
            (all("hotel_ok").some((r) => r.request === hotel.id)
              ? para("Получен ответ")
              : form("hotel_ok", "", "Отель подтвердил"))
          : "") +
          more(
            "Запланировать звонок",
            form(
              "hotel",
              text("hotel", "Отель") +
                text("zone", "Часовой пояс отеля", "Europe/Moscow") +
                num("opens", "Открытие, час", 8, 0, 23) +
                num("closes", "Закрытие, час", 21, 1, 24) +
                instant("call", "Позвонить"),
            ),
          ),
      ),
      card(
        "Автобус и посадка",
        (bus
          ? line(
              bus.number,
              "Занято при назначении " +
                bus.assigned +
                " мест, кресел " +
                bus.seats_used +
                ", багажа " +
                bus.bags_used,
            )
          : "") +
          more(
            "Распределить группу",
            form(
              "bus",
              ref("number", "Номер автобуса") +
                num("capacity", "Мест всего", 30, 1, 500) +
                num("guides", "Сопровождающих всего", 1) +
                num("child_capacity", "Кресел в автобусе", 5) +
                num("child_need", "Кресел для этой заявки") +
                num("bag_capacity", "Багажных мест всего", 30) +
                num("bags", "Чемоданов этой группы", o.people),
            ),
          ) +
          para(
            "Откройте до потери сети. Отметки хранятся в этой вкладке без имён. После восстановления связи нажмите «Синхронизировать».",
          ) +
          (o.boarded.length === o.people
            ? para("Все на борту")
            : form("board", seatList, "Синхронизировать")) +
          more(
            "Тренировка задержки",
            form(
              "delay",
              para(
                "Снимок маршрута на момент заявки · " +
                  o.training.route +
                  ". Без оповещений и изменения бронирования.",
              ) +
                pick(
                  "exerciseDay",
                  "День задержки",
                  Object.fromEntries(
                    o.training.days.map((s, i) => [
                      i + 1,
                      endDate(o.training.start, i) + " · " + s.slice(0, 80),
                    ]),
                  ),
                ) +
                field(
                  "planned",
                  "Прибытие автобуса по местному времени",
                  "12:00",
                  "time",
                ) +
                num("late", "Опоздание автобуса, мин", 45, 0, 1440) +
                num("spare", "Запас на пересадку, мин", 30, 0, 1440),
              "Разыграть",
            ),
          ),
      ),
      card(
        "Обоснование изменений",
        line("Цена по заявке", sum(o.total)) +
          list(all("adjust"), (r) =>
            line(
              sum(r.proposed),
              {
                fare: "Тариф",
                hotel: "Отель",
                service: "Услуги",
                other: "Другое",
              }[r.reason] +
                " · " +
                r.note,
            ),
          ) +
          more(
            "Предложить цену",
            form(
              "adjust",
              num("proposed", "Сумма, ₽", o.fin.net, 1) +
                pick("reason", "Причина", {
                  fare: "Тариф",
                  hotel: "Отель",
                  service: "Услуги",
                  other: "Другое",
                }) +
                field(
                  "note",
                  "Для редкой ситуации",
                  "",
                  "text",
                  'maxlength="140"',
                ) +
                para(
                  "Запись для проверки. Цена действующей заявки не меняется.",
                ),
            ),
          ) +
          more(
            "Основная причина замены",
            form(
              "destination",
              pick("reason", "Последнее решение заменяет прошлое", reasons),
            ),
          ) +
          more(
            "Не удалось разместить группу",
            form(
              "demand",
              num("adults", "Взрослых", 2, 1, 12) +
                num("children", "Детей", 1, 0, 11) +
                pick("reason", "Причина", reasons),
            ),
          ),
      ),
    );
  }
  const transferStatus = {
    manual: "учебная оплата отмечена сотрудником",
    open: "не оплачен",
    expired: "закрыт без оплаты",
    unknown: "ответ Mango Bank пока не получен",
    pending: "подтвердите учебный счёт в Mango Bank",
    canceled: "счёт отменён",
    succeeded: "учебная оплата подтверждена Mango Bank",
  };
  function funds() {
    const batch = recent("allocate"),
      transfer = recent("transfer"),
      gift = recent("certificate");
    const allOrders = snapshot.orders.filter(
      (t) => t.code !== o.code && t.state === "confirmed",
    );
    const others = Object.fromEntries(allOrders.map((t) => [t.code, t.code]));
    const links = all("topup"),
      q = params.get("estimate");
    return (
      para(
        "Изолированная учебная смета. Денежных операций нет. Статус оплаты самой поездки не меняется.",
      ) +
      (q
        ? card(
            "Проверка ссылки",
            para(
              links.some((r) => r.valid && String(r.id) === q)
                ? "Актуальная учебная сумма · " +
                    sum(links.find((r) => String(r.id) === q).amount)
                : "Ссылка отозвана. Проверьте новый остаток.",
            ),
          )
        : "") +
      grid(
        card(
          "Взносы",
          summary() +
            o.schedule.dates
              .map((d) =>
                line(
                  d.day,
                  "Из " + sum(d.amount / 100) + " осталось " + sum(d.due / 100),
                ),
              )
              .join("") +
            more(
              "Доли группы",
              o.schedule.shares
                .map((v, i) => line("Место " + (i + 1), sum(v / 100)))
                .join(""),
            ) +
            (staff
              ? more(
                  "Внести в учебный график",
                  form(
                    "payment",
                    ref("ref", "Номер операции") +
                      num("amount", "Взнос, ₽", 1, 1),
                  ),
                )
              : "") +
            list(
              links,
              (r) =>
                line(sum(r.amount), r.valid ? "Актуальна" : "Отозвана") +
                link("estimate", r.id, "Проверить ссылку"),
              "Доплат нет",
            ) +
            (staff
              ? more(
                  "Запросить доплату",
                  form(
                    "topup",
                    num("amount", "Сумма, ₽", o.fin.balance, 1),
                    "Создать учебную ссылку",
                  ),
                )
              : ""),
        ),
        card(
          "Сертификат и трансфер",
          (gift
            ? line("Остаток по сертификату " + gift.ref, sum(gift.remaining))
            : "") +
            (staff
              ? more(
                  "Учесть сертификат",
                  form(
                    "certificate",
                    ref("ref", "Номер сертификата") +
                      num("balance", "Баланс, ₽", 5000, 1) +
                      num("amount", "Учесть, ₽", 1000, 1),
                  ),
                )
              : "") +
            (transfer
              ? line(
                  "Отдельный трансфер",
                  [
                    transfer.invoice,
                    sum(transfer.price),
                    transferStatus[transfer.state],
                    transfer.state === "open" && transfer.expires
                      ? "до " + at(transfer.expires)
                      : "",
                  ]
                    .filter(Boolean)
                    .join(" · "),
                ) +
                para(
                  "Дополнительная услуга. Неоплата не отменит основную поездку.",
                ) +
                (!staff &&
                transfer.bank &&
                ["open", "pending", "unknown"].includes(transfer.state)
                  ? form(
                      "bank_transfer",
                      slot(transfer.id),
                      transfer.state === "open"
                        ? "Выставить учебный счёт в Mango Bank"
                        : "Сверить счёт в Mango Bank",
                    )
                  : "")
              : "") +
            (staff &&
            o.state === "confirmed" &&
            (!transfer ||
              ["open", "expired", "canceled"].includes(transfer.state))
              ? more(
                  "Отдельный трансфер",
                  form(
                    "transfer",
                    num("price", "Цена, ₽", transfer?.price || 1000, 1) +
                      num("minutes", "Срок предложения, мин", 1440, 1, 1440) +
                      (transfer?.state === "open"
                        ? yes(
                            "settled",
                            "Отметить учебную оплату действующего счёта",
                          )
                        : field("settled", "", "", "hidden", "")),
                    "Сохранить счёт",
                  ),
                )
              : ""),
        ),
        card(
          "Курсы и источники",
          list(all("exchange"), (e) =>
            line(
              (e.stage === "contract" ? "Договор" : "Расчёт") +
                " · " +
                at(e.stamp),
              sum(e.per_unit / 100) + " · " + e.source,
            ),
          ) +
            (staff
              ? form(
                  "exchange",
                  pick("stage", "Этап", {
                    contract: "Договор",
                    settlement: "Расчёт",
                  }) +
                    num("per_unit", "Копеек за единицу валюты", 9000, 1) +
                    text("source", "Валюта и источник"),
                )
              : ""),
        ),
        staff
          ? card(
              "Разнести платёж",
              (batch
                ? line(batch.ref, "Не распределено " + sum(batch.left))
                : "") +
                form(
                  "allocate",
                  ref("ref", "Номер платежа") +
                    num("total", "Всего, ₽", 3000, 1) +
                    num("part0", "На " + o.code + ", ₽", 1000, 1) +
                    [1, 2]
                      .map(
                        (i) =>
                          pick("extra" + i, "Ещё одна бронь", {
                            "-": "Без второй доли",
                            ...others,
                          }) + num("part" + i, "Доля, ₽"),
                      )
                      .join(""),
                  "Разнести учебный платёж",
                ) +
                more(
                  "Проверить комиссию выписки",
                  form(
                    "statement",
                    num("bps", "Ставка в сотых процента", 150, 0, 10000) +
                      '<label>Строки · сумма и удержание в копейках через пробел<textarea name="rows" required maxlength="8000" rows="4" placeholder="100000 1500"></textarea></label>',
                    "Сверить",
                  ),
                ),
            )
          : "",
      )
    );
  }
  function docs() {
    const v = recent("voucher"),
      versions = all("voucher"),
      courier = recent("courier");
    const old = params.get("edition"),
      active = old && String(v?.id) !== old;
    const acceptance = (kind, id, op) =>
      all(kind).some((r) => r.target === id)
        ? para("Принято туристом")
        : staff
          ? ""
          : form(kind, slot(id), op);
    const titles = {
      hotel: "Отель",
      address: "Адрес",
      contact: "Телефон",
      meeting: "Встреча",
      end: "Возвращение",
      policy_end: "Полис до",
    };
    const seats = Object.fromEntries(keys(o).map((i) => [i, "Место " + i]));
    const previous = (r, i) => {
      const fields = Object.keys(titles).filter(
        (k) => i === 0 || r[k] !== versions[i - 1][k],
      );
      return more(
        "Редакция " +
          (i + 1) +
          " · " +
          at(r.stamp) +
          (all("accept").some((a) => a.target === r.id) ? " · принята" : ""),
        fields.map((k) => line(titles[k], r[k])).join("") +
          link("edition", r.id, "Открыть редакцию"),
      );
    };
    return (
      (active
        ? card(
            "Ваучер заменён",
            para("Текущая версия от " + at(v?.stamp || o.now)) +
              link("edition", v?.id, "Перейти к актуальному"),
          )
        : "") +
      grid(
        card(
          "Комплекты на вылет",
          keys(o)
            .map((i) => {
              const p = all("documents")
                .filter((r) => r.seat === i)
                .at(-1);
              const missing = [
                !p?.ticket ? "билет" : "",
                !p?.insurance ? "полис" : "",
                !p?.permit ? "разрешение" : "",
              ].filter(Boolean);
              return (
                line(
                  "Место " + i + " · до " + (p?.due || o.start),
                  missing.length
                    ? "Нужно · " + missing.join(", ")
                    : "Всё отмечено",
                ) +
                (p?.until
                  ? line(
                      "Справка до " + p.until,
                      p.until < o.start
                        ? "Истечёт до начала"
                        : "Действует на выезд",
                    )
                  : "")
              );
            })
            .join("") +
            (staff
              ? more(
                  "Проверить комплект",
                  form(
                    "documents",
                    pick("seat", "Пассажир", seats) +
                      field("due", "Выдать до", o.start, "date") +
                      yes("ticket", "Билет") +
                      yes("insurance", "Полис") +
                      yes("permit", "Разрешение") +
                      field(
                        "until",
                        "Срок справки по документу",
                        "",
                        "date",
                        "",
                      ),
                  ),
                )
              : "") +
            more(
              "Сверить написание без сохранения",
              form(
                "names",
                para(
                  "Локальная проверка перед выпуском. Обе строки остаются в этой вкладке и не отправляются в систему продажи билетов.",
                ) +
                  field(
                    "original",
                    "Написание для билета",
                    "",
                    "text",
                    'required maxlength="100" autocomplete="off" spellcheck="false"',
                  ) +
                  yes(
                    "verified",
                    staff
                      ? "Турист подтвердил написание"
                      : "Подтверждаю написание для билета",
                  ) +
                  field(
                    "printed",
                    "Написание в проекте билета",
                    "",
                    "text",
                    'required maxlength="100" autocomplete="off" spellcheck="false"',
                  ),
                "Проверить перед выпуском",
              ),
            ),
        ),
        card(
          "Ваучер и заселение",
          (v
            ? '<div id="jd-print"><div id="jd-passenger"></div><h2>' +
              html(v.hotel) +
              "</h2>" +
              Object.keys(titles)
                .slice(1)
                .map((k) => line(titles[k], v[k]))
                .join("") +
              "<div id='jd-languages'></div></div>" +
              (v.missing_days
                ? para(
                    "Без покрытия · с " +
                      endDate(v.policy_end, 1) +
                      " по " +
                      v.end +
                      " · " +
                      v.missing_days +
                      " дн.",
                  )
                : "") +
              (v.end < endDate(o.start, o.nights)
                ? para("Возврат раньше конца брони. Проверьте даты.")
                : "") +
              acceptance("accept", v.id, "Подтвердить редакцию") +
              more(
                "Карточка заселения",
                form(
                  "languages",
                  pick("one", "Язык 1", language) +
                    pick("two", "Язык 2", { en: "English", ...language }),
                  "Показать две фразы",
                ),
              ) +
              form(
                "packet",
                pick("seat", "Комплект для участника", seats),
                "Подготовить лист для места",
              ) +
              button("print", "Печать крупно") +
              versions.map(previous).join("")
            : para("Ждём данные отеля.")) +
            (staff
              ? more(
                  "Выпустить редакцию",
                  form(
                    "voucher",
                    Object.entries(titles)
                      .map(([k, label]) =>
                        ["end", "policy_end"].includes(k)
                          ? field(
                              k,
                              label,
                              v?.[k] || endDate(o.start, o.nights),
                              "date",
                            )
                          : text(k, label, v?.[k] || ""),
                      )
                      .join(""),
                  ),
                )
              : ""),
        ),
        staff
          ? card(
              "Курьер",
              courier
                ? line(
                    courier.tracking,
                    at(courier.stamp) +
                      " · " +
                      courier.contents.map((k) => parts[k]).join(", "),
                  ) + packageForm()
                : packageForm(),
            )
          : "",
      )
    );
  }
  const packageForm = () =>
    form(
      "courier",
      ref("tracking", "Номер отправления") +
        Object.keys(parts)
          .map((k) => yes("pack" + k, parts[k]))
          .join(""),
      "Отметить передачу",
    );
  function cases() {
    const t = recent("terms"),
      q = o.quote;
    const released = all("segment_release").find((e) => e.version === t?.id);
    const disputes = all("dispute");
    const complaints = all("complaint");
    return grid(
      card(
        "Расчёт отмены",
        (t
          ? line(
              "Бесплатно до · отель",
              at(t.free_until, t.zone) + " · " + t.zone,
            ) +
            line(
              "Здесь",
              at(t.free_until) +
                " · " +
                Intl.DateTimeFormat().resolvedOptions().timeZone,
            ) +
            line("Сумма за вычетом коррекций", sum(q.net)) +
            line("Удержание до " + at(q.expires), sum(q.fee)) +
            line("Остаток после удержания", sum(q.net - q.fee)) +
            line(
              "Замена услуги",
              sum(t.alternative) +
                " · разница с возвратом " +
                sum(t.alternative - (q.net - q.fee)),
            ) +
            (o.people === 2
              ? line(
                  "Если остаётся один",
                  t.first_share != null && t.amount !== q.net
                    ? "Обновите доли"
                    : "место 1 · " +
                        sum((t.first_share ?? q.net / 2) + t.single) +
                        " · место 2 · " +
                        sum(q.net - (t.first_share ?? q.net / 2) + t.single) +
                        " · доплата " +
                        sum(t.single),
                )
              : "") +
            line(
              "Снятие сегмента " + t.outward,
              "Пересадки · " + t.connection,
            ) +
            line("Обратный билет", t.inbound) +
            (t.contract ? line("Договор " + t.contract, t.company) : "") +
            (recent("segment")?.target === t.id
              ? line(
                  "Ответ поставщика " + recent("segment").ref,
                  recent("segment").terms,
                ) +
                (released
                  ? line(
                      "Отмечено снятие " + released.outward,
                      "№ " + released.ref + " · " + at(released.stamp),
                    )
                  : staff &&
                      o.state === "confirmed" &&
                      recent("replacement")?.target !== t.id
                    ? more(
                        "Проверить перед снятием",
                        line("Затронутые пересадки", t.connection) +
                          line(
                            "Обратный билет",
                            t.inbound + " · " + recent("segment").terms,
                          ) +
                          para(
                            "Сначала получите подтверждение перевозчика. Запись изменит журнал поездки. Запрос перевозчику не отправляется.",
                          ) +
                          form(
                            "segment_release",
                            slot(recent("segment").id) +
                              ref("ref", "Номер снятия у перевозчика") +
                              yes(
                                "reviewed",
                                "Проверены пересадки и сохранение обратного билета",
                              ),
                            "Отметить снятие первого сегмента",
                          ),
                      )
                    : "")
              : staff &&
                  o.state === "confirmed" &&
                  recent("replacement")?.target !== t.id
                ? more(
                    "Согласование снятия сегмента",
                    form(
                      "segment",
                      slot(t.id) +
                        ref("ref", "Код подтверждения поставщика") +
                        text("terms", "Подтверждённые условия обратного пути"),
                      "Записать подтверждение без снятия",
                    ),
                  )
                : "") +
            (recent("replacement")?.target === t.id
              ? recent("fulfil")?.target === recent("replacement").id
                ? line(
                    "Замена оформлена " + recent("fulfil").ref,
                    recent("fulfil").terms,
                  )
                : staff
                  ? form(
                      "fulfil",
                      slot(recent("replacement").id) +
                        ref("ref", "Номер замены") +
                        text("terms", "Согласованная услуга"),
                      "Подтвердить замену",
                    )
                  : para("Выбрана замена, ожидается подтверждение")
              : !staff && !released && t.alternative && o.state === "confirmed"
                ? form(
                    "replacement",
                    slot(t.id),
                    "Запросить предложенную замену",
                  )
                : "") +
            (!staff && !all("policy_ack").some((a) => a.target === t.id)
              ? form("policy_ack", slot(t.id), "Отметить ознакомление")
              : "") +
            more(
              "История условий",
              all("terms")
                .map(
                  (r) =>
                    line(
                      at(r.stamp) +
                        (all("policy_ack").some((a) => a.target === r.id)
                          ? " · принято"
                          : ""),
                      [
                        r.contract,
                        r.company,
                        "сумма " + sum(r.amount),
                        sum(r.fee),
                        at(r.free_until, r.zone),
                        r.outward,
                        r.connection,
                        r.inbound,
                        "замена " + sum(r.alternative),
                        "доля " + (r.first_share ?? "поровну"),
                        "доплата " + sum(r.single),
                        "проезд " + sum(r.transit || 0),
                        "отель " + sum(r.lodging || 0),
                        r.changed?.length
                          ? "Изменены · " +
                            r.changed
                              .map(
                                (k) =>
                                  ({
                                    contract: "номер",
                                    company: "реквизиты",
                                    trip: "поездка",
                                    amount: "стоимость",
                                    fee: "удержание",
                                    first_share: "доля",
                                    transit: "проезд",
                                    lodging: "проживание",
                                    alternative: "замена",
                                    outward: "рейс",
                                    inbound: "обратно",
                                    connection: "стыковка",
                                    free_until: "срок",
                                    zone: "пояс",
                                    single: "доплата",
                                  })[k] || k,
                              )
                              .join(", ")
                          : "",
                      ]
                        .filter(Boolean)
                        .join(" · "),
                    ) +
                    (r.differences?.company
                      ? line(
                          "Реквизиты",
                          (r.differences.company.before || "—") +
                            " → " +
                            (r.differences.company.after || "—"),
                        )
                      : "") +
                    `<a download href="/api/journey/${encodeURIComponent(o.code)}/contract/${r.id}">Скачать редакцию № ${r.id} и изменения (JSON)</a>`,
                )
                .join(""),
            )
          : para("Условия отмены ещё не переданы.")) +
          para("Пример расчёта. Платёж и возврат здесь не проводятся.") +
          (staff
            ? more(
                "Задать условия",
                form(
                  "terms",
                  instant(
                    "free_until",
                    "Бесплатная отмена до",
                    o.start + "T00:00",
                  ) +
                    text("zone", "Часовой пояс отеля", "Europe/Moscow") +
                    num("fee", "Удержание после срока, ₽") +
                    num("alternative", "Вариант замены, ₽") +
                    num("single", "Доплата за одноместное, ₽") +
                    (o.people === 2
                      ? field(
                          "first_share",
                          "Доля первого, ₽. Пусто — поровну",
                          "",
                          "number",
                          "min=0",
                        )
                      : "") +
                    num("transit", "Из удержания за проезд, ₽") +
                    num("lodging", "Из удержания за проживание, ₽") +
                    field(
                      "contract",
                      "Номер договора",
                      "",
                      "text",
                      "maxlength=100",
                    ) +
                    field(
                      "company",
                      "Реквизиты исполнителя",
                      "",
                      "text",
                      "maxlength=100",
                    ) +
                    text("outward", "Первый сегмент") +
                    text("connection", "Зависимые пересадки") +
                    text("inbound", "Условия обратного билета"),
                ),
              )
            : ""),
      ),
      card(
        "Споры об удержаниях",
        list(
          disputes,
          (r) =>
            line(at(r.stamp) + " · " + sum(r.quote.fee), r.reason) +
            line(
              "Проезд и проживание",
              sum(r.transit || 0) + " · " + sum(r.lodging || 0),
            ) +
            all("reply")
              .filter((z) => z.target === r.id)
              .map(
                (z) =>
                  line("Пересмотр · " + sum(z.adjusted), z.reason) +
                  line(
                    "Проезд · " + sum(z.transit || 0),
                    z.transitReason || "—",
                  ) +
                  line(
                    "Отель · " + sum(z.lodging || 0),
                    z.lodgingReason || "—",
                  ),
              )
              .join("") +
            (staff
              ? form(
                  "reply",
                  slot(r.id) +
                    num("adjusted", "Уточнённая сумма, ₽") +
                    num("transit", "Проезд, ₽", r.transit || 0) +
                    field(
                      "transitReason",
                      "Изменение за проезд",
                      "",
                      "text",
                      "maxlength=100",
                    ) +
                    num("lodging", "Проживание, ₽", r.lodging || 0) +
                    field(
                      "lodgingReason",
                      "Изменение за проживание",
                      "",
                      "text",
                      "maxlength=100",
                    ) +
                    text("reason", "Пояснение"),
                  "Ответить",
                )
              : ""),
        ) +
          (q && !staff
            ? form(
                "dispute",
                field("fee", "", q.fee, "hidden", "") +
                  text("reason", "Причина возражения"),
                "Оспорить расчёт",
              )
            : ""),
      ),
      card(
        "Багаж и отель",
        list(all("luggage"), (r) =>
          line(
            r.search + " · " + r.receipt,
            sum(r.expenses) + " · " + r.evidence.join(", "),
          ),
        ) +
          (!staff
            ? more(
                "Потеря багажа",
                form(
                  "luggage",
                  ref("search", "Номер розыска") +
                    ref("receipt", "Багажная квитанция") +
                    num("expenses", "Дополнительные расходы, ₽") +
                    text("evidence", "Коды чеков через запятую"),
                  "Добавить претензию",
                ),
              )
            : "") +
          list(complaints, (r) =>
            line(r.hotel + " · " + issues[r.issue], r.text),
          ) +
          (!staff
            ? more(
                "Жалоба по отелю",
                form(
                  "complaint",
                  text("hotel", "Отель") +
                    pick("issue", "Тема", issues) +
                    text("text", "Сообщение без личных данных"),
                  "Отправить в агентство",
                ),
              )
            : ""),
      ),
    );
  }
  function metrics() {
    const m = snapshot.metrics;
    const trend = [];
    if (o.trend.length) {
      let cursor = o.trend[0][0];
      const end = new Date(o.now * 1000).toISOString().slice(0, 10),
        map = new Map(o.trend);
      for (
        let i = 0;
        i < 366 && cursor <= end;
        i++, cursor = endDate(cursor, 1)
      )
        trend.push([cursor, map.get(cursor) || 0]);
    }
    const pivot = trend.findIndex(
      (_, i) =>
        i >= 3 &&
        i + 2 < trend.length &&
        trend.slice(i - 3, i).reduce((s, r) => s + r[1], 0) >= 3 &&
        trend.slice(i, i + 3).reduce((s, r) => s + r[1], 0) * 2 <=
          trend.slice(i - 3, i).reduce((s, r) => s + r[1], 0),
    );
    const max = Math.max(1, ...trend.map((r) => r[1]));
    return grid(
      card(
        "Спрос и размещение",
        para("Пустая выдача за 90 дней по месяцу и размеру группы.") +
          list(m.empty, (r) => line(r.month + " · " + r.party + " чел.", r.n)) +
          line("Указанная нехватка семейных номеров", m.demand.rooms || 0) +
          more(
            "Причины замены направления",
            list(Object.entries(m.reasons), ([k, n]) => line(reasons[k], n)),
          ) +
          more(
            "График выбранного заезда",
            para(
              "До 366 дней от первого запроса. Сравниваем соседние трёхдневные периоды при трёх и более заявках в первом.",
            ) +
              para(
                pivot < 0
                  ? "Снижение вдвое не зафиксировано"
                  : "Первый спад вдвое с " + trend[pivot][0],
              ) +
              trend
                .map(
                  ([day, n]) =>
                    line(day, n) +
                    '<progress value="' +
                    n +
                    '" max="' +
                    max +
                    '"></progress>',
                )
                .join(""),
          ),
      ),
      card(
        "Сроки и обращения",
        line(
          "Скоро истекает · последние 10% срока",
          m.feeds
            ? m.expiring +
                " из " +
                m.feeds +
                " · " +
                ((100 * m.expiring) / m.feeds).toFixed(1) +
                "%"
            : "Нет фидов",
        ) +
          line("Устаревших тарифов", m.expired) +
          more(
            "Подтверждения отелей",
            list(m.hotels, (r) =>
              line(
                r.name + " · " + r.count,
                "Медиана " + r.median + " с · P90 " + r.p90 + " с",
              ),
            ),
          ) +
          more(
            "Похожие жалобы без имён",
            list(m.complaints, (r) =>
              line(
                r.hotel + " · " + r.start + " · " + issues[r.issue],
                r.codes.join(", "),
              ),
            ),
          ) +
          more(
            "Контакты до выдачи",
            list(Object.entries(m.all_contacts), ([k, n]) =>
              line(k + " контактов", n + " завершённых броней"),
            ) +
              para("Из них по числу звонков") +
              list(Object.entries(m.contacts), ([k, n]) =>
                line(k + " звонков", n + " завершённых броней"),
              ),
          ),
      ),
      card(
        "Баланс агентства",
        para(
          "По завершённым заказам с отметкой расчёта. Из цены вычтены возвраты и корректировки без повторного учёта пересечения. Требуют сверки перед расчётом · " +
            m.pending_overlap +
            ". Заказы без указанной себестоимости в маржу не входят.",
        ) +
          list(Object.entries(m.agents), ([partner, v]) =>
            more(
              partner,
              line("Вознаграждение", sum(v[0])) +
                line("Авансы", sum(v[1])) +
                line("К перечислению", sum(v[3])) +
                line("Переселение", sum(v[2])) +
                line("Маржа после переселения", sum(v[4])) +
                line("Без себестоимости", v[5]),
            ),
          ) +
          more(
            "Маржа заезда по поставщику",
            list(m.departures, (g) =>
              line(
                g.partner +
                  " · тур " +
                  g.tour +
                  " · " +
                  g.start +
                  " · броней " +
                  g.orders,
                g.after == null
                  ? "Расчёт отложен. На сверке " +
                      g.pending +
                      " · без себестоимости " +
                      g.missing
                  : "До замены " +
                      sum(g.before) +
                      " · переселение " +
                      sum(g.relocation) +
                      " · итог " +
                      sum(g.after),
              ),
            ),
          ) +
          more(
            "Оценить выбранную заявку",
            form(
              "economy",
              num("reward", "Вознаграждение, ₽") +
                num("advance", "Аванс, ₽") +
                num("relocation", "Переселение, ₽") +
                field(
                  "overlap",
                  "Пересечение возвратов и корректировок, ₽",
                  "",
                  "number",
                  "min=0",
                ),
            ),
          ),
      ),
      card(
        "Загрузка и чартер",
        list(m.forecast, (r) =>
          line(
            "Тур " + r.tour + " · " + r.start,
            "План " + r.plan + " · факт " + (r.actual ?? "после выезда"),
          ),
        ) +
          form(
            "forecast",
            num("seats", "Прогноз занятых мест", o.people),
            "Сохранить прогноз заезда",
          ) +
          more(
            "Чартерный блок",
            form(
              "charter",
              num("capacity", "Кресел", 120, 1, 1000) +
                num("buy", "Стоимость блока, ₽", 3000000, 1) +
                num("price", "Стоимость места, ₽", 35000, 1) +
                num("cost", "Затраты на одного, ₽", 2000),
              "Найти порог",
            ),
          ),
      ),
    );
  }
  function staged(code) {
    try {
      const state = JSON.parse(sessionStorage.getItem("journey.board." + code));
      return Array.isArray(state) ? state.filter(Number.isInteger) : [];
    } catch {
      return [];
    }
  }
  function remember(ids) {
    const path = "journey.board." + o.code;
    try {
      if (!ids.length) sessionStorage.removeItem(path);
      else sessionStorage.setItem(path, JSON.stringify(ids));
    } catch {
      throw Error(
        "Хранилище вкладки недоступно. Синхронизируйте список при подключении.",
      );
    }
  }
  function local(k, d, out) {
    if (k === "packet") {
      const r = all("documents")
        .filter((x) => x.seat === d.seat)
        .at(-1);
      const labels = [
        r?.ticket ? "Билет" : "",
        r?.permit ? "Разрешение" : "",
        r?.insurance ? "Полис" : "",
      ].filter(Boolean);
      section("#jd-passenger").textContent =
        "Место " +
        d.seat +
        " · " +
        (labels.length ? labels.join(", ") : "Документы не отмечены");
      out.textContent =
        "В печать войдут только сведения по выбранному месту и общий ваучер.";
    } else if (k === "delay") {
      const gap = d.spare - d.late;
      const day = +d.exerciseDay - 1,
        arrival = endDate(o.training.start, day);
      const atMinute = (m) =>
        new Date(Date.parse(arrival + "T" + d.planned + "Z") + m * 60000)
          .toISOString()
          .slice(0, 16)
          .replace("T", " ");
      out.textContent =
        "Тренировка · " +
        o.training.route +
        " · рассылка отключена. " +
        o.training.days
          .map(
            (step, i) =>
              endDate(o.training.start, i) +
              " · " +
              step +
              (i === day
                ? " · Автобус " +
                  atMinute(d.late) +
                  " · пересадка " +
                  atMinute(d.spare)
                : ""),
          )
          .join(" → ") +
        " · " +
        keys(o)
          .map((n) => "Пассажир " + n)
          .join(", ") +
        " · " +
        "Тренировка · " +
        o.start +
        " · группа из " +
        o.people +
        " условных мест. " +
        (gap < 0
          ? "Не хватает " + -gap + " мин. Согласуйте подмену без рассылки."
          : "Запас " + gap + " мин.");
    } else if (k === "names") {
      if (!d.verified || !d.original || !d.printed)
        throw Error("Проверьте обе строки и подтвердите написание.");
      const [a, b] = alignPassengerNames(d.original, d.printed);
      const diff = Array.from(
        { length: Math.max(a.length, b.length) },
        (_, i) =>
          a[i] !== b[i]
            ? i + 1 + " · " + (a[i] || "—") + " / " + (b[i] || "—")
            : "",
      ).filter(Boolean);
      out.textContent = diff.length
        ? "Сначала исправьте проект билета. Различия по позициям · " +
          diff.join(", ")
        : "Написание совпадает";
      if (diff.length) {
        for (const word of [a, b]) {
          const row = document.createElement("p");
          for (let i = 0; i < Math.max(a.length, b.length); i++) {
            const mark = document.createElement(
              a[i] === b[i] ? "span" : "mark",
            );
            mark.textContent = word[i] ?? "□";
            row.append(mark);
          }
          out.append(row);
        }
      }
    } else if (k === "statement") {
      const rows = d.rows.trim().split(/\n/);
      if (rows.length > 200) throw Error("До 200 строк");
      const discrepancies = [];
      rows.forEach((v, i) => {
        if (!/^\d{1,10}\s+\d{1,10}$/.test(v.trim()))
          throw Error("Проверьте строку " + (i + 1));
        const [gross, fee] = v.trim().split(/\s+/).map(Number);
        const delta = fee - Math.round((gross * d.bps) / 10000);
        if (delta)
          discrepancies.push(
            "Строка " + (i + 1) + " · разница " + sum(delta / 100),
          );
      });
      out.textContent = discrepancies.join(" · ") || "Расхождений нет";
    } else if (k === "charter") {
      const margin = d.price - d.cost;
      if (margin <= 0)
        throw Error("Вклад от продажи должен быть положительным");
      const n = Math.ceil(d.buy / margin);
      out.textContent =
        "Порог · " +
        n +
        " кресел. " +
        (n > d.capacity
          ? "Выше вместимости."
          : "Загрузка " + ((n * 100) / d.capacity).toFixed(1) + "%.");
    } else if (k === "languages") {
      if (d.one === d.two) throw Error("Выберите два разных языка.");
      const box = section("#jd-languages");
      box.replaceChildren(
        ...[d.one, d.two].map((key) => {
          const line = document.createElement("p");
          line.lang = key;
          line.textContent = recent("voucher").address + " · " + requests[key];
          return line;
        }),
      );
      out.textContent = "Готово к печати";
    } else return false;
    return true;
  }
  function values(f) {
    const k = f.dataset.jd,
      d = { kind: k };
    for (const el of f.elements) {
      if (!el.name) continue;
      const v = el.value;
      if (el.type === "checkbox") d[el.name] = el.checked;
      else if (el.type === "datetime-local") d[el.name] = Date.parse(v) / 1000;
      else
        d[el.name] =
          el.type === "number" || ["target", "fee", "seat"].includes(el.name)
            ? Number(v)
            : v.trim();
    }
    if (k === "transfer") d.settled = d.settled === true;
    if (k === "terms" && !f.elements.first_share?.value) delete d.first_share;
    if (k === "economy" && !f.elements.overlap?.value) delete d.overlap;
    if (k === "dispatch")
      return {
        kind: k,
        text: d.text,
        codes: o.eligible.filter((c) => d["to_" + c]),
      };
    if (k === "board")
      return { kind: k, seats: keys(o).filter((i) => d["seat" + i]) };
    if (k === "courier")
      return {
        kind: k,
        tracking: d.tracking,
        contents: Object.keys(parts).filter((c) => d["pack" + c]),
      };
    if (k === "allocate") {
      const items = [{ code: o.code, amount: d.part0 }];
      for (let i = 1; i < 3; i++) {
        const code = d["extra" + i],
          amount = d["part" + i];
        if (code === "-" && amount)
          throw Error("Выберите бронь для каждой доли.");
        if (code !== "-") items.push({ code, amount });
      }
      return { kind: k, ref: d.ref, total: d.total, items };
    }
    if (k === "luggage")
      d.evidence = d.evidence.split(",").map((t) => t.trim());
    if (k === "documents" && !d.until) d.until = null;
    return d;
  }
  function render(notice = "") {
    if (!inView()) return;
    const contents = { shift, funds, docs, cases, metrics };
    root.innerHTML =
      '<section class="jd">' +
      top() +
      '<p role="status">' +
      html(notice) +
      "</p>" +
      (snapshot.limited ? para("Показаны последние 500 заявок.") : "") +
      line(
        o.title + " · " + o.start,
        statusNames[o.state] + " · " + o.people + " чел.",
      ) +
      all("notice")
        .map((t) => card("Изменение рейса " + t.flight, para(t.text)))
        .join("") +
      contents[tab]() +
      "</section>";
    section("#jd-order").value = o.code;
    journeyShare(root, o, snapshot, tab);
  }
  async function refresh(code, notice = "") {
    const version = ++rev;
    const value = await api(rootId + encodeURIComponent(code));
    if (version !== rev || !inView()) return;
    o = value;
    render(notice);
  }
  root.onchange = (e) => {
    if (busy) return;
    if (e.target.id === "jd-order") {
      const code = e.target.value;
      e.target.value = o.code;
      refresh(code).catch((e) => toast(e.message));
    }
    if (e.target.closest('[data-jd="board"]')) {
      try {
        remember(values(e.target.form).seats);
      } catch (err) {
        toast(err.message);
      }
    }
  };
  root.oninput = (e) => {
    if (e.target.form?.dataset.jd === "names") {
      if (e.target.name === "original")
        e.target.form.elements.verified.checked = false;
      e.target.form.querySelector("[role=alert]").textContent = "";
    }
    const out = e.target.form?.querySelector("output");
    if (out) out.textContent = "";
  };
  root.onclick = async (e) => {
    const key = e.target.closest("[data-jump]")?.dataset.jump;
    if (!key || busy) return;
    if (key === "print") {
      window.print();
      return;
    }
    if (key === "refresh") {
      busy = true;
      try {
        snapshot = await api("journey");
        await refresh(o.code);
      } catch (err) {
        toast(err.message);
      } finally {
        busy = false;
      }
      return;
    }
    if (
      !Object.hasOwn(panels, key) ||
      (!staff && ["metrics", "shift"].includes(key))
    )
      return;
    tab = key;
    render();
  };
  root.onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    if (busy || !f.dataset.jd) return;
    const button = f.querySelector("[type=submit]"),
      alert = f.querySelector("[role=alert]");
    const key = o.code,
      current = rev;
    busy = true;
    button.disabled = true;
    alert.textContent = "";
    try {
      const d = values(f);
      if (local(d.kind, d, f.querySelector("output"))) return;
      if (d.kind === "board") {
        if (!d.seats.length) throw Error("Выберите места.");
        remember(d.seats);
        if (!navigator.onLine)
          throw Error(
            "Без сети. Отметки сохранены до синхронизации в этой вкладке.",
          );
      }
      if (d.kind === "dispatch" && !d.codes.length)
        throw Error("Выберите получателей.");
      if (d.kind === "bank_transfer") {
        if (
          !confirm(
            "Сверить учебный счёт за трансфер в Mango Bank? Реальные деньги не списываются.",
          )
        )
          return;
        const result = await api(
          rootId + encodeURIComponent(key) + "/transfer/" + d.target,
          {},
        );
        if (inView() && current === rev)
          await refresh(key, transferStatus[result.state]);
        return;
      }
      const updated = await api(rootId + encodeURIComponent(key), {
        rev: o.rev,
        data: d,
      });
      if (!inView() || current !== rev) return;
      o = updated;
      if (d.kind === "board") remember([]);
      let notice = "Сохранено";
      try {
        snapshot = await api("journey");
      } catch {
        notice = "Запись сохранена. Обновите раздел, чтобы сверить сводку.";
      }
      render(notice);
    } catch (err) {
      alert.textContent = err.message;
    } finally {
      busy = false;
      button.disabled = false;
    }
  };
  if (selected) await refresh(selected.code);
  else
    root.innerHTML = para(
      "Выберите тур и создайте заявку для доступа к документам.",
    );
  if (!selected) journeyShare(root, null, snapshot, "docs");
};

// Align inserted and omitted letters to avoid reporting a whole suffix as changed.
function alignPassengerNames(original, printed) {
  const [a, b] = [original, printed].map((v) =>
    Array.from(v.trim().normalize("NFC").toUpperCase()),
  );
  if (a.length > 300 || b.length > 300) throw Error("Проверьте длину имени.");
  const matrix = Array.from({ length: a.length + 1 }, (_, i) =>
    Array.from({ length: b.length + 1 }, (_, j) => i + j),
  );
  for (let i = 1; i <= a.length; i++)
    for (let j = 1; j <= b.length; j++)
      matrix[i][j] = Math.min(
        matrix[i - 1][j] + 1,
        matrix[i][j - 1] + 1,
        matrix[i - 1][j - 1] + Number(a[i - 1] !== b[j - 1]),
      );
  const left = [],
    right = [];
  let i = a.length,
    j = b.length;
  while (i || j) {
    if (
      i &&
      j &&
      matrix[i][j] === matrix[i - 1][j - 1] + Number(a[i - 1] !== b[j - 1])
    ) {
      left.push(a[--i]);
      right.push(b[--j]);
    } else if (i && matrix[i][j] === matrix[i - 1][j] + 1) {
      left.push(a[--i]);
      right.push(null);
    } else {
      left.push(null);
      right.push(b[--j]);
    }
  }
  return [left.reverse(), right.reverse()];
}
