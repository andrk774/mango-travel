"use strict";
(() => {
  const get = (id) => document.getElementById(id);
  const form = get("unlock");
  const status = (message) => { get("status").textContent = message; };
  let url, generation = 0;
  function lock() {
    generation++;
    if (url) URL.revokeObjectURL(url);
    url = null;
    form.reset();
    form.hidden = get("document").hidden = get("remove").hidden = true;
    for (const field of ["title", "route", "meeting", "support", "status"])
      get(field).textContent = "";
    get("download").removeAttribute("href");
    get("download").removeAttribute("download");
  }
  async function refresh() {
    lock();
    try {
      const available = !!(await tripVault.read()).box;
      form.hidden = get("remove").hidden = !available;
      status(available ? "Введите пароль, заданный при сохранении." : "Сохранённых копий нет.");
    } catch {
      status("Браузер не разрешил доступ к хранилищу.");
    }
  }
  form.onsubmit = async (e) => {
    e.preventDefault();
    const version = ++generation;
    const password = form.querySelector("input").value;
    form.reset();
    try {
      const v = await tripVault.unlock(password);
      if (generation !== version) return;
      status("Последняя сверка · " + new Date(v.checked * 1000).toLocaleString("ru-RU"));
      get("title").textContent = v.code + " · " + v.title;
      get("route").textContent = v.route + " · " + v.departure;
      const m = v.meeting;
      get("meeting").textContent = m
        ? "Встречающий · " + [m.representative, m.place, m.moment, m.backup].join(" · ")
        : "При сохранении встречающий ещё не был назначен.";
      get("support").textContent = v.support ? "Поддержка · " + v.support : "";
      const bytes = Uint8Array.from(atob(v.pdf), (ch) => ch.charCodeAt(0));
      url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
      get("download").href = url;
      get("download").download = v.code + "-voucher.pdf";
      form.hidden = true;
      get("document").hidden = false;
    } catch {
      if (version === generation) status("Не удалось открыть копию. Проверьте пароль.");
    }
  };
  get("remove").onclick = async () => {
    lock();
    try { await tripVault.remove(); await refresh(); }
    catch { status("Не удалось удалить копию. Очистите данные сайта в браузере."); }
  };
  get("lock").onclick = refresh;
  tripVault.onChange(refresh);
  addEventListener("pagehide", lock);
  addEventListener("pageshow", refresh);
})();
