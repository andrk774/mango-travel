"use strict";
function tripNavigation(base, current = "") {
  const sections = [["suppliers", "Бронь и расчёты"]];
  if (data.role) sections.push(["service", "Сервис поездки"]);
  return `<nav class="hub-nav" aria-label="Сопровождение заявок">
    ${sections.map(([id,title]) =>
      `<a href="${base}?section=${id}" ${current === id ? 'aria-current="page"' : ''}>${title}</a>`).join("")}
    ${current ? link(base, base === "/admin" ? "Все разделы" : "Мои заявки") : ""}
  </nav>`;
}
async function tripSection(base) {
  const section = params.get("section");
  if (!["service", "suppliers"].includes(section)) return false;
  const supplier = section === "suppliers";
  main.innerHTML = wrap(`<div class="mango-hub">
    <h1>${supplier ? "Бронь и расчёты" : "Сервис поездки"}</h1>
    ${tripNavigation(base,section)}
    <div id="mt-hub"><p role="status">Получаем данные…</p></div></div>`);
  const root = $("#mt-hub");
  try {
    await (supplier ? window.renderSupplierSafety : window.renderTravelService)(root);
  } catch(error) {
    root.replaceChildren();
    const alert = document.createElement("p");
    alert.setAttribute("role","alert");
    alert.textContent = error.message;
    root.append(alert);
  }
  return true;
}
