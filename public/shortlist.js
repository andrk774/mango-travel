"use strict";
const shortlist = (function () {
  function changes(list) {
    if (!data.role) return "";
    const updates = list.flatMap((t) => {
      const old = data.saved_programs?.[t.id];
      if (old == null || old === t.program) return [];
      const a = old.split("\n"),
        b = t.program.split("\n");
      const rows = Array.from(
        { length: Math.max(a.length, b.length) },
        (_, i) =>
          a[i] === b[i]
            ? ""
            : `<li>День ${i + 1} · <del>${esc(a[i] || "нет записи")}</del> → <ins>${esc(b[i] || "нет записи")}</ins></li>`,
      );
      return [
        `<article><h3><a href="/tour/${t.id}">${esc(t.title)}</a></h3><ul>${rows.join("")}</ul></article>`,
      ];
    });
    return updates.length
      ? `<section class="bf-diff"><h2>Изменения с последнего просмотра тура</h2>${updates.join("")}</section>`
      : "";
  }
  function seen(t) {
    if (
      !data.role ||
      !favs.includes(t.id) ||
      data.saved_programs?.[t.id] == null
    )
      return;
    // Do not silently clear a newer version when a previous tab opens an older programme.
    api(`favorites/${t.id}/seen?version=${t.version}`, {})
      .then(() => {
        delete data.saved_programs[t.id];
      })
      .catch(() => {});
  }
  function pin(list, n) {
    if (list.length < 2) return;
    const node = document.createElement("details");
    node.id = "bf-pin";
    node.className = "mt-planner";
    node.innerHTML = `<summary>Закрепить тур для сравнения</summary><label>Опорный тур<select>${list.map(({ t }) => `<option value="${t.id}">${esc(t.title)}</option>`).join("")}</select></label><div class="bf-scroll" tabindex="0" aria-label="Таблица туров, прокрутка по горизонтали"></div>`;
    const scroller = node.querySelector(".bf-scroll");
    let rendered;
    function draw() {
      const first = Number(node.querySelector("select").value);
      const order = list
        .slice()
        .sort((a, b) => Number(b.t.id === first) - Number(a.t.id === first));
      const lines = [
        ["Страна и курорт", ({ t }) => t.country + " · " + t.place],
        ["Ночей", ({ t }) => t.nights],
        ["Заезд", ({ first }) => (first ? dateLabel(first, true) : "Нет мест")],
        [
          "За группу",
          ({ total }) => (Number.isFinite(total) ? money(total) : "Нет мест"),
        ],
        [
          "На человека",
          ({ first, t }) => (first ? money(fare(t, first)) : "Нет мест"),
        ],
        ["Услуги", ({ t }) => t.includes],
      ];
      const table =
        `<table aria-label="Сравнение на ${n} человек"><thead><tr>${order.map(({ t }, i) => `<th scope="col">${i ? "" : "Закреплён · "}${esc(t.title)}</th>`).join("")}</tr></thead><tbody>${lines
          .filter(
            ([, show]) =>
              !$("#diffOnly")?.checked || new Set(order.map(show)).size > 1,
          )
          .map(
            ([title, show]) =>
              `<tr>${order.map((item) => `<td><small>${esc(title)}</small>${esc(show(item))}</td>`).join("")}</tr>`,
          )
          .join("")}</tbody></table>`;
      // A queued toggle can run after a selection change. Keep the current
      // DOM and horizontal position when the rendered comparison is identical.
      if (table === rendered) return;
      scroller.innerHTML = table;
      scroller.scrollLeft = 0;
      rendered = table;
    }
    node.querySelector("select").onchange = draw;
    node.ontoggle = () => {
      if (node.open) draw();
    };
    $("#dialog .mc-table").before(node);
  }
  function km(a, b) {
    const rad = (x) => (x * Math.PI) / 180;
    const h =
      Math.sin(rad(a.lat - b.lat) / 2) ** 2 +
      Math.cos(rad(a.lat)) *
        Math.cos(rad(b.lat)) *
        Math.sin(rad(a.lon - b.lon) / 2) ** 2;
    return Math.asin(Math.sqrt(Math.min(1, h))) * 12742;
  }
  function nearby(r, results) {
    const a = r.doc,
      tours = new Map(data.tours.map((t) => [t.id, t])),
      base = tours.get(r.id),
      n = r.details.people || 1;
    if (
      !base ||
      r.available >= n ||
      !a.region ||
      a.lat == null ||
      a.lon == null ||
      !Object.hasOwn(base.slots, r.day)
    )
      return "";
    const rows = results
      .flatMap((x) => {
        const b = x.doc,
          t = tours.get(x.id);
        if (
          !t ||
          x.id === r.id ||
          x.day !== r.day ||
          x.available < n ||
          t.search_only ||
          t.country !== base.country ||
          t.place === base.place ||
          !(t.slots[x.day] >= n) ||
          b.lat == null ||
          b.lon == null ||
          b.region?.toLowerCase() !== a.region.toLowerCase()
        )
          return [];
        const distance = km(a, b);
        if (distance > 100) return [];
        return [{ t, distance }];
      })
      .sort((a, b) => a.distance - b.distance);
    if (!rows.length) return "";
    const basePrice = fare(base, r.day);
    return `<section class="hub-card bf-nearby"><h2>Рядом в том же регионе</h2><p>Не хватает мест на ${esc(r.day)} для ${people(n)}. Сравнение по указанным координатам отелей, расстояния по прямой.</p>${rows
      .slice(0, 5)
      .map(({ t, distance }) => {
        const delta = fare(t, r.day) - basePrice;
        return `<p><a href="/tour/${t.id}?start=${r.day}&people=${n}">${esc(t.title)}</a> · ${esc(t.place)} вместо ${esc(base.place)} · ${Math.ceil(distance)} км · ${nights(t.nights)} · ${money(fare(t, r.day))} за человека · ${delta ? money(Math.abs(delta)) + (delta > 0 ? " дороже" : " дешевле") : "та же цена"}</p>`;
      })
      .join("")}</section>`;
  }
  return { nearby, changes, pin, seen };
})();
