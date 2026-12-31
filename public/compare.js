// The tab ID supports retry-safe analytics. The event payload has no name or contact.
const mangoCompare = (() => {
  const token = () =>
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) =>
      v.toString(16).padStart(2, "0"),
    ).join("");
  const memory = new Map();
  function read(key) {
    try {
      return sessionStorage.getItem("mc." + key);
    } catch {
      return memory.get(key);
    }
  }
  function store(key, value) {
    memory.set(key, value);
    try {
      sessionStorage.setItem("mc." + key, value);
    } catch {}
  }
  const saved = read("journey");
  const journey = /^[0-9a-f]{32}$/.test(saved || "") ? saved : token();
  store("journey", journey);
  const incoming = params.get("utm_source");
  if (incoming)
    store(
      "source",
      ["email", "telegram", "social", "agency", "search"].includes(incoming)
        ? incoming
        : "other",
    );
  const visit = (t) => ({
    journey,
    tour_id: t.id,
    source: t.promo?.source || read("source") || "direct",
  });
  let calendarView = Boolean(parseInt(journey.at(-1), 16) % 2);
  const events = new Set();
  function track(tours, event, start = null) {
    const rows = [];
    for (const tour of tours) {
      const key = tour.id + ":" + event + ":" + start;
      if (events.has(key)) continue;
      rows.push({ ...visit(tour), event, start });
      events.add(key);
    }
    for (let i = 0; i < rows.length; i += 50) {
      api("compare/events", rows.slice(i, i + 50)).catch(() => {});
    }
  }
  // Exact dates and head counts require separate opt-in in the planner.
  function emptySearch(f,details={}) {
    if (f.people < 2 || !navigator.onLine) return;
    const month = /^20[0-9]{2}-(0[1-9]|1[0-2])-/.test(f.date)
      ? f.date.slice(0, 7)
      : "any";
    const max = Number(f.budget);
    const budget = !(max > 0)
      ? "any"
      : max <= 50000
        ? "low"
        : max <= 100000
          ? "mid"
          : max <= 200000
            ? "high"
            : "premium";
    const party =
      f.people === 2
        ? "2"
        : f.people <= 4
          ? "3-4"
          : f.people <= 8
            ? "5-8"
            : "9-12";
    const extra=details.consent&&details.people>details.children&&month!=="any"?{...details,start:f.date}:{};
    const key = [month, budget, party,JSON.stringify(extra)].join(":");
    if (events.has(key)) return;
    events.add(key);
    api("compare/no-results", { journey, month, budget, party,...extra }).catch(() =>
      events.delete(key),
    );
  }
  function whenVisible(node, action) {
    if (!node || !window.IntersectionObserver) return;
    const watcher = new IntersectionObserver((entries) => {
      if (!node.isConnected) {
        watcher.disconnect();
        return;
      }
      if (
        entries.some(
          (entry) => entry.isIntersecting && entry.intersectionRect.height > 0,
        )
      ) {
        watcher.disconnect();
        action();
      }
    });
    watcher.observe(node);
    return () => watcher.disconnect();
  }
  function bindForm(t, id) {
    const f = $("#book");
    const send = (event) =>
      api("compare/events", [{ ...visit(t), event, form: id }]).catch(() => {});
    send("start_form");
    const stop = whenVisible(f.querySelector(".mc-change"), () =>
      send("price_seen"),
    );
    const agree = $("#mc-agree");
    const decline = $("#mc-decline");
    let declined = false;
    if (agree) {
      agree.onchange = () => {
        if (agree.checked) send("price_agreed");
      };
      decline.onclick = () => {
        if (f.querySelector("[type=submit]").disabled) return;
        declined = true;
        send("price_declined");
        dlg.close();
        toast("Вы отказались от новой цены.");
      };
    }
    dlg.addEventListener(
      "close",
      () => {
        stop?.();
        if (f.isConnected && !declined) send("exit");
      },
      { once: true },
    );
  }
  let observer;
  function watchCards() {
    observer?.disconnect();
    const tours = new Map(data.tours.map((t) => [t.id, t]));
    if (!window.IntersectionObserver) return;
    observer = new IntersectionObserver((items) => {
      const visible = [];
      for (const it of items) {
        if (!it.isIntersecting) continue;
        observer.unobserve(it.target);
        const t = tours.get(+it.target.dataset.tourId);
        if (t) visible.push(t);
      }
      track(visible, "view");
    });
    $$("[data-tour-id]").forEach((e) => observer.observe(e));
  }
  // Record only the amount the traveller actually saw on the clicked card.
  const key = (id, start, count) => [id, start, count].join(".");
  document.addEventListener("click", (e) => {
    const link = e.target.closest("a[data-trip-price]");
    if (!link) return;
    const url = new URL(link.href);
    const start = url.searchParams.get("date") || url.searchParams.get("start");
    if (start)
      store(
        key(url.pathname.split("/")[2], start, url.searchParams.get("people")),
        link.dataset.tripPrice,
      );
  });
  function selection(t, start, n) {
    const amount = fare(t, start) * n;
    const id = key(t.id, start, n);
    let previous = Number(read(id));
    if (
      !Number.isSafeInteger(previous) ||
      previous < 1 ||
      previous > 120000000
    ) {
      store(id, String(amount));
      previous = amount;
    }
    return { ...visit(t), previous, accepted: amount };
  }
  function changeNote(t, start, n, confirm = false) {
    const { previous, accepted } = selection(t, start, n);
    if (previous === accepted) return "";
    return `<div class="mc-change">Стоимость тура изменилась для группы<br>
      <s>${money(previous)}</s> → <b>${money(accepted)}</b>
      ${confirm ? '<label class="check"><input id="mc-agree" type="checkbox" required>Согласен с новой суммой за тур</label><button type="button" id="mc-decline" class="text">Отказаться из-за новой цены</button>' : ""}</div>`;
  }
  function bindDates(t) {
    const f = $("#choose");
    const select = f.elements.start;
    const calendar = $("#mc-month");
    const groups = [
      ...new Set(
        Array.from(select.options, (o) => o.value.slice(0, 7)).filter(Boolean),
      ),
    ];
    let month = select.value.slice(0, 7) || groups[0];
    function refresh() {
      $$("#mc-layout button").forEach((b, i) =>
        b.setAttribute("aria-pressed", String(Boolean(i) === calendarView)),
      );
      calendar.hidden = !calendarView;
      if (!calendarView) return;
      const index = groups.indexOf(month);
      const d = day(month + "-01");
      const end = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
      const count = +f.elements.people.value;
      const cells = Array.from({ length: end }, (_, i) => {
        const date = month + "-" + String(i + 1).padStart(2, "0");
        if (!(t.slots[date] >= count)) return `<span>${i + 1}</span>`;
        const label =
          dateLabel(date, true) + " · " + money(count * fare(t, date));
        return `<button type="button" data-date="${date}" aria-label="${label}" title="${label}" aria-pressed="${select.value === date}">${i + 1}</button>`;
      }).join("");
      calendar.innerHTML = `<div class="row"><button type="button" data-shift="-1" aria-label="Предыдущий месяц с заездами" ${index <= 0 ? "disabled" : ""}>${ic("ChevronLeft", 18)}</button>
      <b>${d.toLocaleDateString("ru-RU", { year: "numeric", month: "long" })}</b>
      <button type="button" data-shift="1" aria-label="Следующий месяц с заездами" ${index >= groups.length - 1 ? "disabled" : ""}>${ic("ChevronRight", 18)}</button></div>
      <div class="mc-grid">${["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((day) => "<small>" + day + "</small>").join("")}${"<i></i>".repeat((d.getDay() + 6) % 7)}${cells}</div>
      <small>Выделены дни с местами для всей группы</small>`;
    }
    $("#mc-layout").onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      calendarView = b.value === "calendar";
      refresh();
    };
    calendar.onclick = (e) => {
      const b = e.target.closest("button");
      if (!b || b.disabled) return;
      if (b.dataset.date) {
        select.value = b.dataset.date;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      } else {
        month = groups[groups.indexOf(month) + Number(b.dataset.shift)];
        refresh();
      }
    };
    f.addEventListener("change", () => {
      month = select.value.slice(0, 7) || groups[0];
      refresh();
    });
    refresh();
  }
  const dates = `<div id="mc-layout" aria-label="Вид выбора заезда"><button type="button" value="list">Список</button><button type="button" value="calendar">Календарь</button></div>
  <div id="mc-month" hidden></div>`;
  let stopPrice;
  function dateWarning(t, start, n, bad) {
    const wanted = start || params.get("start") || filters.date;
    const reason =
      wanted && !Object.hasOwn(t.slots, wanted) ? "invalid_date" : "capacity";
    track([t], bad ? reason : "click", start || null);
    stopPrice?.();
    const price = $("#mc-price");
    if (!price) return;
    price.innerHTML = start ? changeNote(t, start, n) : "";
    stopPrice = whenVisible(price.querySelector(".mc-change"), () =>
      track([t], "price_display"),
    );
  }
  function insurancePanel(t, start, n) {
    if (!data.compare_insurance) return "";
    if (day(start) - day(data.today) > 730.5 * 86400000)
      return "<p>Страховки можно сравнить за 730 дней до выезда.</p>";
    return `<section class="mc-insurance"><div class="mc-mark">Mango Compare · Демо</div>
      <h3>Страховка на поездку</h3>
      <p>${esc(t.country)} · ${dateLabel(start, true)} · ${nights(t.nights)} · ${people(n)}</p>
      <small>По желанию. Это учебный расчёт. Полис не оформляется, стоимость тура не меняется.</small>
      <label class="check"><input type="checkbox" id="mc-consent">Разрешаю передать Mango Bank страну, даты, число взрослых и возраст детей для сравнения и проверки страховки.</label>
      <button type="button" class="soft" id="mc-quote" disabled>Сравнить страховки</button>
      <div id="mc-offers" aria-live="polite"></div></section>`;
  }
  function bindInsurance(t, start, n) {
    const form = $("#book"),
      consent = $("#mc-consent"),
      button = $("#mc-quote"),
      target = $("#mc-offers");
    if (!consent) return () => null;
    let quote,
      stopObserving,
      cycle = 0;
    const step = (q, stage) =>
      api("compare/insurance-step", { id: q.id, stage }).catch(() => {});
    target.onchange = (e) => {
      if (quote && e.target.name === "mc-option" && e.target.value)
        step(quote, "chosen");
    };
    dlg.addEventListener("close", () => stopObserving?.(), { once: true });
    function reset() {
      cycle++;
      stopObserving?.();
      quote = null;
      target.replaceChildren();
      button.disabled = !consent.checked;
    }
    form.elements.ages?.addEventListener("input", () => { if (!renewConsent()) reset(); });
    form.addEventListener("mc-expired", () => renewConsent(true));
    consent.onchange = reset;
    function renewConsent(force = false) {
      if (!quote || (!force && quote.expires > tsNow())) return false;
      consent.checked = false;
      reset();
      target.textContent = "Срок предложения истёк. Для повторного расчёта подтвердите согласие заново.";
      return true;
    }
    button.onclick = async () => {
      if (renewConsent()) return;
      reset();
      if (!consent.checked) return;
      const current = cycle;
      const input = form.elements.ages?.value.trim();
      const ages = input ? input.split(",").map(Number) : [];
      if (
        (input && !/^\s*\d{1,2}(\s*,\s*\d{1,2})*\s*$/.test(input)) ||
        ages.some((a) => a > 17) ||
        ages.length >= n
      ) {
        target.textContent = "Проверьте возраст детей и число взрослых.";
        return;
      }
      button.disabled = true;
      target.textContent = "Сравниваем предложения…";
      try {
        const q = await api("compare/quote", {
          tour_id: t.id,
          version: t.version,
          start,
          people: n,
          ages,
          consent: true,
        });
        if (current !== cycle || !form.isConnected) return;
        quote = q;
        q.offers.sort((a, b) => a.price - b.price);
        target.innerHTML = `<p>Расчёт на группу до ${esc(stamp(q.expires))}</p>
          <label class="mc-offer"><input type="radio" name="mc-option" value="" checked> Без страховки</label>
          ${q.offers
            .map(
              (
                o,
                i,
              ) => `<label class="mc-offer"><input type="radio" name="mc-option" value="${i}">
            <span><strong>${esc(o.title)} · ${money(o.price)}</strong>
            <small>Покрытие ${money(o.coverage)} · франшиза ${money(o.deductible)}</small>
            <small>${esc(o.note)}</small></span></label>`,
            )
            .join("")}`;
        stopObserving = whenVisible(
          target.querySelector(".mc-offer strong"),
          () => step(q, "seen"),
        );
      } catch (e) {
        if (current === cycle) target.textContent = e.message;
      } finally {
        if (current === cycle) button.disabled = !consent.checked;
      }
    };
    return () => {
      if (consent.checked && button.disabled)
        throw Error("Дождитесь расчёта страховки или снимите согласие.");
      const v = form.querySelector('input[name="mc-option"]:checked')?.value;
      if (!v) return null;
      if (renewConsent() || !quote || !consent.checked)
        throw Error("Повторите расчёт страховки или выберите «Без страховки».");
      const o = quote.offers[+v];
      return {
        id: quote.id,
        version: quote.version,
        provider: o.provider,
        price: o.price,
        consent: true,
      };
    };
  }
  function policy(o) {
    const p = o.policy;
    if (!p) return "";
    const state =
      o.state === "cancelled"
        ? "Заявка отменена"
        : p.status === "issued"
          ? "Отмечена выдача в деморежиме"
          : "Ожидается отметка сотрудника";
    return `<p class="mt-note">Mango Compare · учебная страховка<br><b>${esc(p.title)} · ${money(p.amount)}</b> отдельно от тура. ${state}. Реальный полис не оформляется.</p>`;
  }
  function sponsor(t) {
    if (!t.promo || t.promo.until < data.today) return "";
    return `<div class="mc-ad"><b>Реклама</b> · ${esc(t.promo.text)} · до ${dateLabel(t.promo.until, true)}</div>`;
  }
  return {
    watchCards,
    emptySearch,
    bindForm,
    token,
    selection,
    changeNote,
    bindDates,
    dates,
    dateWarning,
    invalidDate: (t) => track([t], "invalid_date"),
    insurancePanel,
    bindInsurance,
    policy,
    sponsor,
  };
})();
