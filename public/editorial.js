"use strict";

const TourEditor = (() => {
  function report(t) {
    const target = document.getElementById("tour-correction");
    if (!target) return;
    target.innerHTML =
      "<summary>Сообщить о неточности</summary><p>Выделите фрагмент в заголовке или описании. Можно вписать отрывок из программы тура. Версия № " +
      t.version +
      "</p>" +
      '<form><label>Точный отрывок<textarea name="excerpt" required minlength="3" maxlength="320"></textarea></label>' +
      '<label>Что проверить · без личных данных<input name="note" minlength="3" maxlength="200" required></label>' +
      '<button class="soft">Отправить редактору</button><p role="status"></p></form>';
    const f = target.querySelector("form"),
      status = f.querySelector("p");
    const capture = () => {
      const selected = window.getSelection();
      const snippet = selected?.toString().trim();
      if (
        snippet &&
        !target.contains(selected.anchorNode) &&
        snippet.length <= 320 &&
        [t.title, t.description, t.includes, t.program].some((s) =>
          s.includes(snippet),
        )
      ) {
        f.elements.excerpt.value = snippet;
      }
    };
    const layout = target.closest(".tour-layout");
    if (layout) {
      layout.addEventListener("pointerup", capture);
      layout.addEventListener("keyup", capture);
    }
    f.onsubmit = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const button = f.querySelector("button");
      if (button.disabled) return;
      button.disabled = true;
      try {
        await api("tours/" + t.id + "/report", {
          version: t.version,
          ...Object.fromEntries(new FormData(f)),
        });
        status.textContent = "Отправлено редактору";
        f.reset();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  }

  function rules(form, refresh) {
    const section = document.createElement("details");
    form.after(section);
    let data = { names: [], events: [] };
    section.innerHTML =
      "<summary>Правила редакции и обращения</summary><p>Эти правила применяются сразу ко всему каталогу. Календарь пропускает только даты заезда в заданном интервале для туров с точным упоминанием события.</p>" +
      '<form data-rule="event"><label>Неповторимое название события<input name="title" required minlength="5" maxlength="100"></label>' +
      '<label>С<input type="date" name="first" required></label><label>По<input type="date" name="last" required></label>' +
      '<label class="check"><input type="checkbox" name="cancelled">Мероприятие отменено</label><button class="soft">Обновить календарь</button></form>' +
      '<form data-rule="name"><label>Вариант названия<input name="alias" required minlength="2" maxlength="80"></label>' +
      '<label>Основное название<input name="preferred" required minlength="2" maxlength="80"></label><button class="soft">Сохранить написание</button></form>' +
      '<p role="status"></p><div data-items></div>';
    const status = section.querySelector('[role="status"]');
    async function update() {
      data = await api("admin/editorial");
      if (!form.isConnected) return;
      section.querySelector("[data-items]").innerHTML =
        "<h4>Календарь</h4>" +
        data.events
          .map(
            (r) =>
              "<p>" +
              esc(r.title) +
              " · " +
              esc(r.first) +
              " — " +
              esc(r.last) +
              (r.cancelled ? " · отменено" : "") +
              "</p>",
          )
          .join("") +
        "<h4>Несоответствия в каталоге</h4>" +
        data.issues
          .map(
            (r) =>
              "<p>№ " +
              r.tour +
              " · " +
              esc(r.title) +
              " · " +
              esc(r.rule) +
              (r.cancelled ? " · отмена" : " · проверьте даты") +
              "</p>",
          )
          .join("") +
        "<h4>Словарь</h4>" +
        data.names
          .map(
            (r, i) =>
              '<p tabindex="-1" id="term-' +
              i +
              '">' +
              esc(r.alias) +
              " → " +
              esc(r.preferred) +
              "</p>",
          )
          .join("") +
        "<h4>Обращения</h4>" +
        data.reports
          .map(
            (r) =>
              "<p>Тур № " +
              r.tour +
              " · версия " +
              r.version +
              " · «" +
              esc(r.excerpt) +
              "» · " +
              esc(r.note) +
              "</p>",
          )
          .join("");
      refresh();
    }
    section.onsubmit = async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const f = e.target,
        op = f.dataset.rule;
      const button = f.querySelector("button");
      if (button.disabled) return;
      button.disabled = true;
      const params = Object.fromEntries(new FormData(f));
      if (op === "event") params.cancelled = f.elements.cancelled.checked;
      try {
        await api("admin/editorial/" + op, params);
        await update();
        status.textContent = "Правило сохранено";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
    update().catch((e) => (status.textContent = e.message));
    return (preview, full) => {
      const doc = full.toLowerCase();
      data.names.forEach(({ alias, preferred }, i) => {
        if (!doc.includes(alias)) return;
        const link = document.createElement("a");
        link.href = "#term-" + i;
        link.textContent = alias + " → " + preferred;
        link.onclick = (e) => {
          e.preventDefault();
          section.open = true;
          section.querySelector(link.hash).focus();
        };
        const p = document.createElement("p");
        p.append(link);
        preview.append(p);
      });
    };
  }
  return { report, rules };
})();
