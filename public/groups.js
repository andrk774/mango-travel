"use strict";
const TripGroups = (() => {
  const call = async (action, g, extra = {}) =>
    api("groups", {
      action,
      ...(g ? { team: g.team, revision: g.revision } : {}),
      ...extra,
    });
  async function overview() {
    const list = await api("groups");
    const tours = data.tours.filter((t) => favs.includes(t.id));
    modal(
      "Совместный выбор",
      `<p>Подборка доступна 30 дней. Участники видят программу, общие планы и комментарии. Адреса электронной почты и брони скрыты. Не пишите в группе личные сведения.</p>
      <div class="buttons">${list.map((g, i) => `<button class="soft" data-group="${i}">${esc(g.tours[0].title)} · ${g.decision ? "есть решение" : g.owner ? "моя группа" : "участвую"}</button>`).join("")}</div>
      ${
        tours.length
          ? `<form id="newGroup"><h3>Новая подборка из избранного</h3>${tours.map((t, i) => `<label class="check"><input type="checkbox" name="gTour" value="${t.id}" ${i < 8 ? "checked" : ""}> ${esc(t.title)}</label>`).join("")}
      ${errorBlock}<button type="submit" class="primary">Создать группу</button></form>`
          : ""
      }
      <form id="joinGroup"><h3>Присоединиться</h3>${input("Одноразовый код от организатора", "ticket", "", "required maxlength=80 autocomplete=off")}
      ${errorBlock}<button class="soft" type="submit">Войти по коду</button></form>`,
      true,
    );
    if (tours.length)
      submit("#newGroup", async (_, f) => {
        const tours = new FormData(f).getAll("gTour").map(Number);
        await open((await call("create", null, { tours })).team);
      });
    submit("#joinGroup", async (v) => open((await call("join", null, v)).team));
    for (const b of $$("[data-group]"))
      b.onclick = () =>
        open(list[+b.dataset.group].team).catch((e) => toast(e.message));
  }
  async function open(team, ticket) {
    const g = (await api("groups")).find((x) => x.team === team);
    if (!g) throw Error("Доступ прекращён. Откройте группы заново.");
    const self = g.members.find((m) => m.mine).plan;
    const options = g.tours
      .map((t) => option(t.id, t.title, self.vote || ""))
      .join("");
    const decision = g.decision;
    const command = (key, title, id = "") =>
      `<button type="button" data-group-op="${key}" data-member="${id}" class="soft">${title}</button>`;
    modal(
      "Планы группы",
      `<div class="buttons">${command("back", "Все группы")}${command("reload", "Обновить")}
      ${g.owner && !decision ? command("invite", "Создать приглашение") : ""}</div>
      ${ticket ? `<p>Код на 24 часа. Передайте его одному попутчику. Повторно код не показывается.</p><code style="overflow-wrap:anywhere">${esc(ticket)}</code>` : ""}
      ${decision ? `<h3>Выбор организатора · ${esc(decision.tour.title)}</h3><p>${stamp(decision.stamp)} · версия ${decision.tour.version}</p><p>${esc(decision.tour.program)}</p>` : "<p>Голоса подсчитаются при завершении. Комментарий к конкретному маршруту виден группе сразу. Окончательный выбор делает организатор.</p>"}
      ${g.conflict ? "<p>В группе есть пожелания и спокойного, и активного отдыха.</p>" : ""}
      ${g.meeting ? `<p>Общее начало не раньше ${esc(new Date(g.meeting).toLocaleString("ru-RU"))} по вашему времени.</p>` : ""}
      <p>Даты взяты из исходных программ. Перед бронированием перепроверьте места и цену.</p>
      ${g.tours
        .map(
          (
            t,
          ) => `<details><summary>${esc(t.title)} ${decision ? " · голосов " + g.votes[t.id] : ""}</summary>
        ${g.common[t.id] ? `<p>Подходит всем · ${g.common[t.id].map((d) => dateLabel(d, true)).join(", ") || "нет общих дат"}</p>` : ""}
        ${route(t.program)}</details>`,
        )
        .join("")}
      ${
        !decision
          ? `<form id="voteGroup"><h3>Мой вариант</h3>${field("Голос", '<select name="vote">' + options + "</select>")}
       ${input("Свободен с", "first", self.first || "", "type=date")}${input("По", "last", self.last || "", "type=date")}
       ${input("Прибытие по времени устройства", "arrive", self.arrive ? localDate(self.arrive) : "", "type=datetime-local")}
       ${field(
         "Ритм",
         '<select name="pace">' +
           [
             ["any", "Любой"],
             ["active", "Активный"],
             ["calm", "Спокойный"],
           ]
             .map(([k, name]) => option(k, name, self.pace || "any"))
             .join("") +
           "</select>",
       )}
       ${input("Беру с собой", "equipment", self.equipment || "", "maxlength=160")}
       ${input("День программы", "stop", self.stop || 1, "type=number min=1 max=91 required")}
       ${input("Комментарий для группы", "comment", self.comment || "", "maxlength=400")}
       ${errorBlock}<button type="submit" class="primary">Сохранить голос и план</button></form>`
          : ""
      }
       <h3>Участники</h3>
       ${g.members
         .map(
           (
             m,
             i,
           ) => `<div class="mt-note">№ ${i + 1} · ${m.mine ? "Вы" : m.pending ? "Приглашение" : m.owner ? "Организатор" : "Попутчик"}
       ${m.plan.equipment ? " · Беру " + esc(m.plan.equipment) : ""}
       ${
         m.plan.comment
           ? `<p>${esc(m.plan.title)} · день ${m.plan.stop} · ${esc(m.plan.comment)}</p>
       ${(m.plan.replies || []).map((r) => `<blockquote>№ ${g.members.findIndex((x) => x.id === r.member) + 1} · ${esc(r.comment)}</blockquote>`).join("")}
       ${decision ? "" : `<form id="reply${m.id}">${input("Ответ к этому дню", "comment", "", "required maxlength=400")}${errorBlock}<button class="soft" type="submit">Ответить</button></form>`}`
           : ""
       }
       ${g.owner && !m.mine ? command("revoke", "Отозвать доступ", m.id) : ""}</div>`,
         )
         .join("")}
       ${!decision && g.owner ? `<label>Итоговый выбор<select id="pickGroup">${options}</select></label>${command("decide", "Завершить и показать голоса")}` : ""}
       <p>${g.owner ? command("delete", "Удалить подборку") : command("leave", "Покинуть группу")}</p>`,
      true,
    );
    if (!decision)
      submit("#voteGroup", async (v) => {
        await call("plan", g, {
          ...v,
          vote: +v.vote,
          stop: +v.stop,
          first: v.first || null,
          last: v.last || null,
          arrive: v.arrive ? new Date(v.arrive).toISOString() : null,
        });
        await open(team);
      });
    if (!decision)
      for (const m of g.members.filter((x) => x.plan.comment)) {
        submit("#reply" + m.id, async (v) => {
          await call("reply", g, { member: m.id, comment: v.comment });
          await open(team);
        });
      }
    for (const b of $$("[data-group-op]"))
      b.onclick = async () => {
        const op = b.dataset.groupOp;
        try {
          if (op === "reload") return await open(team);
          if (op === "back") return await overview();
          if (op !== "invite" && !confirm(b.textContent + "?")) return;
          b.disabled = true;
          const r = await call(
            op,
            g,
            op === "decide"
              ? { vote: +$("#pickGroup").value }
              : op === "revoke"
                ? { member: +b.dataset.member }
                : {},
          );
          if (op === "delete" || op === "leave") await overview();
          else await open(team, r.ticket);
        } catch (e) {
          toast(e.message);
          b.disabled = false;
        }
      };
  }
  function localDate(value) {
    const date = new Date(value);
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16);
  }
  return { overview };
})();
