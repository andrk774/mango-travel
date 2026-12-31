function help() {
  modal(
    "Помощь",
    `<div class="faq">${[
      [
        "Как оставить заявку?",
        "Выберите тур, дату и число участников. Заполните контакты и отправьте заявку. Её номер появится на экране.",
      ],
      [
        "Как проверить статус?",
        "Откройте «Мои заявки» в браузере, где отправили форму. Если входили в кабинет, используйте тот же аккаунт.",
      ],
      [
        "Когда бронируются места?",
        "Если для тура доступен временный резерв, его срок виден в заявке. Партнёрские туры требуют отдельного подтверждения оператором.",
      ],
      [
        "Что входит в цену?",
        "Состав услуг указан в описании каждого тура. Цена указана на одного человека. Дорога до точки встречи оплачивается отдельно, если в программе не указано иное.",
      ],
      [
        "Как отменить поездку?",
        "В разделе «Мои заявки» отмените новую заявку или заявку в работе. После подтверждения свяжитесь с менеджером.",
      ],
    ]
      .map(([q, r]) => `<details><summary>${q}</summary><p>${r}</p></details>`)
      .join(
        "",
      )}</div><a href="/account" class="soft">Мои заявки</a><p>${esc(data.support)}</p>`,
  );
}
Object.assign(actions, {
  refreshCatalog: () => refreshPage(),
  close: () => dlg.close(),
  login: () => login(),
  staff: () => login(false, true),
  register: () => login(true),
  logout: async () => {
    try {
      await api("logout", {});
    } catch {
      throw Error("Сервер не подтвердил выход. Проверьте связь и повторите выход.");
    }
    go("/");
  },
  menu: () =>
    modal(
      "Меню",
      `<div class="menu"><a href="/catalog">Каталог туров</a><button data-a="countries">Направления</button><a href="/favorites">Избранное</a><a href="/account">Мои заявки</a><button data-a="about">О нас</button><button data-a="help">Помощь</button><a href="/admin">Сотрудникам</a></div>`,
    ),
  countries: () =>
    modal(
      "Направления",
      `<div class="locations">${[...new Map(data.tours.map((t) => [t.country, t.image])).entries()].map(([name, img]) => link("/catalog?q=" + encodeURIComponent(name), `<img alt="" src="${photo(img)}">${esc(name)}${ic("ChevronRight", 16)}`)).join("") || "Пока нет туров"}</div>`,
      true,
    ),
  about: () =>
    modal(
      "О Mango Travel",
      `<p>В Mango Travel можно сравнить маршруты, выбрать дату, посмотреть программу по дням и передать заявку менеджеру.</p><p>${data.demo ? "Сейчас открыт демонстрационный каталог. Все цены, программы и даты приведены для примера." : esc(data.company)}</p><p>${esc(data.support)}</p><button class="primary" data-a="match">Подобрать тур</button>`,
    ),
  help,
  privacy: () =>
    modal(
      "Обработка данных",
      `<p>${esc(data.company) || "Mango Travel"} использует имя, телефон, почту и пожелания для обработки заявки и связи с вами. Доступ к контактам через панель имеют только сотрудники.</p><p>Cookie хранит идентификатор сеанса. Для анализа выбора даты мы связываем просмотр тура и заявку по случайному коду вкладки. Для оценки спроса сохраняются этапы выбора цены и страховки. Для группового поиска без результатов в аналитику попадают только диапазоны бюджета и числа туристов, месяц и код вкладки. Записи без заявок очищаются при новых событиях после 90 дней без активности. В деморежиме расчёт страховки передаёт Mango Bank только параметры поездки после отдельного согласия. Избранное гостя остаётся в браузере. По вашему выбору в нём сохраняется зашифрованная копия ваучера с контактами встречи. Выход из кабинета стирает её. Скачанные вручную файлы удаляйте самостоятельно. Черновик паузы интернета хранится в кабинете до удаления или окончания брони. Для удаления заявки и отзыва согласия обратитесь к оператору. ${esc(data.support)}</p>${data.demo ? "<p>Деморежим. Используйте вымышленные данные.</p>" : ""}`,
    ),
  fav: favorite,
  compare,
  match,
  next: () => setSlide(slide + 1),
  prev: () => setSlide(slide - 1),
  slide: (b) => setSlide(+b.dataset.id),
  destination,
  guests,
  place: (b) => {
    filters.q = b.dataset.id;
    filters.date = "";
    searchChanged();
  },
  when: (b) => {
    if (dropdown(b, " ")) {
      const available = calendarDates().sort();
      calendarMonth = day(
        available.includes(filters.date)
          ? filters.date
          : available[0] || data.today,
      );
      calendarMonth.setDate(1);
      calendar();
      if (pop.getBoundingClientRect().bottom > innerHeight)
        pop.scrollIntoView({ block: "nearest" });
    }
  },
  month: (b) => {
    calendarMonth.setMonth(calendarMonth.getMonth() + +b.dataset.id);
    calendar();
  },
  day: (b) => {
    filters.date = b.dataset.id;
    searchChanged();
  },
  duration: (b) =>
    dropdown(
      b,
      `<div class="choices">${Object.entries(durations)
        .map(
          ([v, label]) =>
            `<button data-a="range" data-id="${v}">${label}${filters.duration === v ? ic("Check", 16) : ""}</button>`,
        )
        .join("")}</div>`,
    ),
  range: (b) => {
    filters.duration = b.dataset.id;
    searchChanged();
  },
  adjust: (b) =>
    ($("#amount").textContent = Math.max(
      1,
      Math.min(12, +$("#amount").textContent + +b.dataset.id),
    )),
  acceptGuests: () => {
    filters.people = +$("#amount").textContent;
    searchChanged();
  },
  search: () => {
    if (location.pathname === "/catalog") {
      catalog();
      $("#results").scrollIntoView({ block: "center", behavior: "smooth" });
    } else go("/catalog" + (query() ? "?" + query() : ""));
  },
  category: (b) => {
    filters.category = b.dataset.id;
    catalog();
  },
  reset: () => {
    tripPlanner.reset();
    filters = initial();
    catalog();
  },
  budget: () => {
    modal(
      "Цена за человека",
      `<form id="limit">${input("Максимум, ₽", "budget", filters.budget, "type=number min=1 max=10000000")}<button type="submit" class="primary full">Применить</button></form>`,
    );
    submit("#limit", (v) => {
      filters.budget = v.budget;
      dlg.close();
      catalog();
    });
  },
  share: async () => {
    if (navigator.share)
      await navigator.share({ url: location.href, title: document.title });
    else {
      try {
        await navigator.clipboard.writeText(location.href);
        toast("Ссылка скопирована");
      } catch {
        modal(
          "Ссылка на тур",
          `<input readonly value="${esc(location.href)}">`,
        );
      }
    }
  },
  cancel: async (b) => {
    const o = orders.find((o) => o.code === b.dataset.id);
    const {estimate}=await api("journey/"+encodeURIComponent(o.code)+"/cancellation");
    const terms=estimate?"\nРасчётное удержание "+money(estimate.fee)+". После корректировок "+money(estimate.net)+". Расчёт до "+stamp(estimate.expires)+". Списаний и автоматических возвратов нет.":"";
    if (confirm("Отменить заявку " + o.code + "?"+terms)) {
      await api("orders/" + o.code + "/change", {
        state: "cancelled",
        cancellation: estimate,
        version: o.version,
      });
      await account();
    }
  },
  print: () => window.print(),
  document: (b) => showDocument(orders.find((o) => o.code === b.dataset.id)),
  pay: (b) => pay(b.dataset.id),
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-a]");
  if (!pop.contains(e.target) && !e.target.closest(".field")) pop.hidden = true;
  if (!b || b.disabled) return;
  try {
    await actions[b.dataset.a](b);
  } catch (err) {
    if (err.name !== "AbortError") {
      if (dlg.open) alert(err.message);
      else toast(err.message);
    }
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") pop.hidden = true;
});
window.addEventListener("resize", () => {
  if (pop.offsetWidth && pop.getBoundingClientRect().right > innerWidth)
    pop.style.left = "10px";
});
async function init() {
  data = await api("home");
  await tripVault.sync(data.vault).catch(() => {});
  lastCatalogSync = new Date();
  favs = data.role ? data.favorites : readLocal();
  nav();
  const p = location.pathname;
  if (p === "/mini" && data.mini && window.Telegram?.WebApp?.initData)
    return initMini();
  if (p === "/catalog" || p === "/mini") catalog();
  else if (p === "/admin") await office();
  else if (p === "/account") await account();
  else if (p === "/favorites") favorites();
  else if (p.startsWith("/tour/"))
    detail(data.tours.find((t) => t.id === +p.split("/")[2]));
  else homePage();
  if (params.has("privacy")) actions.privacy();
  paintFav();
  mangoCompare.watchCards();
  freshness();
  if ("serviceWorker" in navigator)
    navigator.serviceWorker.register("/sw.js").catch(() => {});
}
let lastCatalogSync = null;
let refreshInProgress = false;
function freshness() {
  let node = document.getElementById("catalog-freshness");
  if (!node) {
    node = document.createElement("div");
    node.id = "catalog-freshness";
    node.className = "wrap";
    node.setAttribute("role", "status");
    main.prepend(node);
  }
  node.innerHTML = `<p>${navigator.onLine === false ? "Нет соединения. Данные на экране могут быть устаревшими." : lastCatalogSync ? "Каталог получен " + esc(lastCatalogSync.toLocaleTimeString("ru-RU")) + ". Цена и наличие подтверждаются при оформлении." : "Каталог ещё не получен."} <button type="button" class="text" data-a="refreshCatalog" ${refreshInProgress ? "disabled" : ""}>Обновить</button></p>`;
}
async function refreshPage() {
  if (refreshInProgress) return;
  refreshInProgress = true;
  main.setAttribute("aria-busy", "true");
  if (!data) main.innerHTML = wrap('<p role="status">Загружаем каталог…</p>');
  else freshness();
  try { await init(); }
  catch (e) {
    if (data) { toast("Обновление не удалось. На экране предыдущие данные."); return; }
  main.innerHTML = wrap(
    noResult(
      "CloudSun",
      "Страница пока недоступна",
      esc(e.message),
      link(location.href, "Повторить", "primary"),
    ),
  );
  } finally { refreshInProgress = false; main.setAttribute("aria-busy", "false"); if (data) freshness(); }
}
window.addEventListener("offline", () => { if (data) freshness(); });
window.addEventListener("online", () => { if (data) freshness(); });
refreshPage();
