"use strict";
const WalkGuide = (function () {
  const same = (a, b) => a.lat === b.lat && a.lon === b.lon;
  function geometry(pts) {
    const x = pts.map((p) => p.lon),
      y = pts.map((p) => p.lat),
      lo = Math.min(...x),
      bottom = Math.min(...y),
      dx = Math.max(...x) - lo,
      dy = Math.max(...y) - bottom;
    return (p) => [
      Math.round(18 + (dx ? (444 * (p.lon - lo)) / dx : 222)),
      Math.round(18 + (dy ? 224 * (1 - (p.lat - bottom) / dy) : 112)),
    ];
  }
  const svg = (body, desc) =>
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 260" aria-label="${esc(desc)}" width="100%"><rect width="100%" height="100%" rx="14" fill="#ebf4ef"/>${body}</svg>`;
  function dot(x, y, color, num) {
    return `<circle cx="${x}" cy="${y}" r="12" fill="${color}" stroke="white"/><text x="${x}" y="${y + 5}" text-anchor="middle" fill="white" font-size="14">${num}</text>`;
  }
  function compare(list, diff) {
    const routes = list.map((x) => x.t.points || []),
      all = routes.flat();
    if (routes.length < 2 || !all.length) return "";
    const position = geometry(all),
      common = (p) => routes.every((q) => q.some((x) => same(x, p)));
    const visible = all.filter(
        (p, i) =>
          !(diff && common(p)) && all.findIndex((x) => same(x, p)) === i,
      ),
      color = (i) => ["#036454", "#935227", "#4653bc", "#6a3c68"][i % 4];
    if (!visible.length) return "";
    return `<div><h3>Схема остановок</h3><p>Круг с номером на всех маршрутах выделен чёрным. Сравнение по координатам, схема без масштаба.</p>${svg(routes.map((route, i) => `<polyline fill="none" stroke="${color(i)}" stroke-width="3" stroke-dasharray="${i ? `${2 * i} 4` : "none"}" points="${route.map(position).join(" ")}"/>`).join("") + visible.map((pt, i) => dot(...position(pt), common(pt) ? "#17252c" : color(routes.findIndex((q) => q.some((x) => same(x, pt)))), i + 1)).join(""), "Порядок остановок")}${list
      .map(
        ({ t }, i) =>
          `<p>${esc(t.title)} · ${
            routes[i]
              .map((pt) => visible.findIndex((x) => same(x, pt)) + 1)
              .filter(Boolean)
              .join(" → ") || "—"
          }</p>`,
      )
      .join(
        "",
      )}<ol>${visible.map((p) => `<li>${esc(p.label)} · ${common(p) ? "общая" : "различается"}</li>`).join("")}</ol></div>`;
  }
  function schedule(v, date) {
    if (!v.work) return null;
    return (
      v.work.includes(String(new Date(date).getUTCDay() || 7)) &&
      !v.holidays
        ?.split(",")
        .map((x) => x.trim())
        .includes(date)
    );
  }
  const rad = Math.PI / 180;
  // NOAA fractional-year approximation. Select the UTC sunset that falls on the local date.
  function sunset(date, p, zone) {
    const fmt = new Intl.DateTimeFormat("sv-SE", {
      timeZone: zone,
      dateStyle: "short",
      timeStyle: "short",
      hourCycle: "h23",
    });
    for (const shift of [0, -1, 1]) {
      const midnight = Date.parse(date) + shift * 86400000,
        year = new Date(midnight).getUTCFullYear(),
        jan = Date.UTC(year, 0, 1),
        g = (2 * Math.PI * (midnight - jan)) / (Date.UTC(year + 1, 0, 1) - jan),
        eq =
          229.18 *
          (0.000075 +
            0.001868 * Math.cos(g) -
            0.032077 * Math.sin(g) -
            0.014615 * Math.cos(2 * g) -
            0.040849 * Math.sin(2 * g)),
        d =
          0.006918 -
          0.399912 * Math.cos(g) +
          0.070257 * Math.sin(g) -
          0.006758 * Math.cos(2 * g) +
          0.000907 * Math.sin(2 * g) -
          0.002697 * Math.cos(3 * g) +
          0.00148 * Math.sin(3 * g),
        ha = Math.acos(
          Math.cos(90.833 * rad) / (Math.cos(p.lat * rad) * Math.cos(d)) -
            Math.tan(p.lat * rad) * Math.tan(d),
        );
      if (!Number.isFinite(ha)) continue;
      const local = fmt.format(
        new Date(
          midnight + Math.round(720 - 4 * p.lon + (4 * ha) / rad - eq) * 60000,
        ),
      );
      if (local.slice(0, 10) === date) return local.slice(-5);
    }
    return null;
  }
  function hotel(d) {
    const rooms = [
      ["Дорога", d.road],
      ["Двор", d.yard],
      ["Сцена", d.stage],
    ].filter((x) => x[1]);
    if (!d.block && d.entry == null && d.canteen == null && !rooms.length)
      return "";
    const text = (x, y, v) =>
      `<text x="${x}" y="${y}" text-anchor="middle" font-size="16">${esc(v)}</text>`;
    return (
      `<h3>${esc(d.block || "Корпус")} · схема связей без масштаба</h3>` +
      svg(
        `<path d="M75 64H405" stroke="#147b66" stroke-width="3"/>` +
          [
            [75, "Вход", d.entry],
            [240, "Корпус"],
            [405, "Столовая", d.canteen],
          ]
            .map(
              ([x, label, n]) =>
                dot(x, 64, "#005e54", "•") +
                text(x, 38, label) +
                text(x, 100, n == null ? "" : n + " м"),
            )
            .join("") +
          rooms
            .map(
              ([k], i) =>
                `<path d="M240 76 L${80 + i * 160} 164" stroke="#7b5e49"/>` +
                dot(80 + i * 160, 166, "#765729", i + 1) +
                text(80 + i * 160, 206, k),
            )
            .join(""),
        "Корпус, пути до входа и столовой, направления окон",
      ) +
      rooms.map(([k, v], i) => `<p>${i + 1}. ${k} · ${esc(v)}</p>`).join("")
    );
  }
  function station(s) {
    if (!s) return "";
    return `<h3>Выход к месту встречи</h3><ol>${s
      .split(">")
      .filter((x) => x.trim())
      .map((x) => `<li>${esc(x)}</li>`)
      .join("</ol>↓<ol>")}</ol>`;
  }
  function download(name, content) {
    const a = document.createElement("a"),
      href = URL.createObjectURL(
        new Blob(
          [
            `<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src data:; style-src 'unsafe-inline'"><title>Mango Travel</title><style>body{margin:1rem auto;padding:1rem;font:17px/1.55 system-ui;max-width:48rem;color:#153f34;overflow-wrap:anywhere}audio{max-width:100%}h2{border-top:1px solid;padding-top:1rem}</style><body>${content}</body></html>`,
          ],
          { type: "text/html;charset=utf-8" },
        ),
      );
    a.href = href;
    a.download = name + ".html";
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
  }
  function attach(root, r) {
    const d = r.doc,
      stops = d.days || [],
      dates = (day) =>
        new Date(Date.parse(r.day) + (day - 1) * 86400000)
          .toISOString()
          .slice(0, 10),
      venues = d.venues || [];
    const card = document.createElement("section");
    card.className = "hub-card";
    card.id = "walk";
    const audioUrl = (s) =>
      `/api/brief/${r.id}/${r.day}/audio/${s.day}?rev=${d.rev}`;
    const dayText = (s) => {
      const sun =
        s.lat != null && s.back ? sunset(dates(s.day), s, d.zone) : null;
      return `<h3>${dates(s.day)} · ${esc(s.title)}</h3>${[
        s.city,
        s.local,
        s.phrase,
        s.first,
        s.task && "Задание · " + s.task,
        s.back &&
          `Возвращение ${s.back} · ${sun ? `закат около ${sun} по ${d.zone} · ${s.back < sun ? "до заката" : "к закату или позже"} (оценка без учёта рельефа)` : "закат не рассчитан"}`,
        "Расшифровка · " + r.narration[s.day],
      ]
        .filter(Boolean)
        .map((x) => `<p>${esc(x)}</p>`)
        .join("")}`;
    };
    const venueText = (v) => {
      const open = schedule(v, dates(v.day));
      return `${esc(v.name)} · ${esc(v.kind)} · ${esc(v.area)} · ${dates(v.day)}${open === null ? "" : open ? ` · открыто ${esc(v.opens)}–${esc(v.closes)}` : " · выходной"} · ${esc(v.source)} (${esc(v.checked)})`;
    };
    card.innerHTML = `<h2>Путевой лист</h2><p>${esc(d.source)} · ${esc(d.checked)}</p>${hotel(d)}${station(d.exit)}
  ${d.minimum ? `<label>${esc(d.airport)} · минимум ${d.minimum} мин, источник — ${esc(d.airportSource)}<input name="connectionMinutes" type=number min=0 placeholder="Время стыковки в минутах"></label><output id="walk-gap"></output>` : ""}
  ${
    stops.length || venues.length
      ? `<div class="bf-grid"><label>День<select name="day"><option value="">Все дни</option>${[
          ...new Set([...stops, ...venues].map((v) => v.day)),
        ]
          .sort((a, b) => a - b)
          .map((x) => `<option value="${x}">${dates(x)}</option>`)
          .join(
            "",
          )}</select></label><label>Район<select name="area"><option value="">Все районы</option>${[...new Set(venues.map((v) => v.area))].map((x) => `<option>${esc(x)}</option>`).join("")}</select></label>
  <label>Подборка<select name="type"><option value="">Все точки</option><option>Тень</option><option>Вода</option><option>В дождь</option><option>Обед</option></select></label>
  <label>Обед с<input type=time name="start" value="12:00"></label><label>До<input type=time name="end" value="13:00"></label></div>
  <label>Масштаб схемы<input type=range name="scale" min=100 max=400 value=100></label>
  <div style="overflow:auto" id="walk-chart"></div><div id="walk-list"></div><div id="walk-images"></div>
  ${stops.map((s) => dayText(s) + `<audio controls preload="none" aria-label="Слушать день ${s.day}" src="${audioUrl(s)}"></audio><label>Заменить озвучку в файле своей записью WAV<input type=file accept=".wav" data-voice="${s.day}"></label>`).join("")}`
      : ""
  }
  <p>Синтез речи на сервере по тексту каждой остановки. Собственные записи остаются на устройстве. Лимит звука на один файл 16 МБ.</p>
  <label><input type=checkbox id="walk-voice" checked> Включить озвучку для прослушивания без сети</label>
  <label><input type=checkbox id="walk-single"> Скачать только выбранный день</label>
  <button type=button class=soft id="walk-save">Скачать для чтения без сети</button><p role=alert></p>
  <label>Семейный ориентир<input name="meet" maxlength=160 placeholder="У фонтана"></label><label>Дата и время встречи<input type=datetime-local name="when" value="${r.day}T12:00"></label><button type=button class=soft id="walk-family">Скачать карточку встречи</button>`;
    root.append(card);
    const $ = (q) => card.querySelector(q),
      value = (k) => $(`[name="${k}"]`).value,
      err = $("[role=alert]");
    if (d.minimum)
      $("[name=connectionMinutes]").oninput = (e) => {
        const x = e.target.valueAsNumber;
        $("#walk-gap").textContent = !(x >= 0)
          ? ""
          : (x < d.minimum
              ? `Стыковка короче минимальной на ${d.minimum - x} мин`
              : "Минимум выдержан") + ` · ${d.airportSource}`;
      };
    const matches = (v) => {
      if (
        (value("day") && +value("day") !== v.day) ||
        (value("area") && value("area") !== v.area)
      )
        return false;
      const open = schedule(v, dates(v.day));
      switch (value("type")) {
        case "Тень":
          return ["парк", "крытый переход"].includes(v.kind);
        case "Вода":
          return v.kind === "питьевой фонтанчик";
        case "В дождь":
          return (
            ["в помещении", "музей", "крытый переход"].includes(v.kind) &&
            open !== false
          );
        case "Обед":
          return (
            v.kind === "кафе" &&
            open &&
            value("start") >= v.opens &&
            value("end") <= v.closes &&
            value("end") > value("start")
          );
        default:
          return true;
      }
    };
    const points = [...stops, ...venues].filter((x) => x.lat != null);
    function chart(list, interactive) {
      if (!list.length) return "";
      const pos = geometry(points);
      return svg(
        `<polyline fill="none" stroke="#678e80" stroke-width="2" points="${stops
          .filter((s) => s.lat != null)
          .map(pos)
          .join(" ")}"/>` +
          list
            .map((v, i) => {
              const [x, y] = pos(v),
                circle = dot(
                  x,
                  y,
                  v.kind === "питьевой фонтанчик"
                    ? "#18599a"
                    : v.kind
                      ? "#196837"
                      : "#933511",
                  i + 1,
                );
              return interactive && !v.kind
                ? `<g role="button" tabindex="0" data-stop="${v.day}" aria-label="${esc(v.title)}">${circle}</g>`
                : circle;
            })
            .join(""),
        "Схема района, север сверху, без масштаба",
      );
    }
    function draw() {
      if (!$("#walk-chart")) return;
      const list = points.filter((v) =>
        v.kind ? matches(v) : !value("day") || +value("day") === v.day,
      );
      $("#walk-chart").innerHTML =
        `<div style="width:${+value("scale")}%">${chart(list, true)}</div>`;
      $("#walk-list").innerHTML =
        `<p>Схема без масштаба. Нажмите номер остановки, чтобы открыть фотографии дня.</p><ol>${list.map((v) => `<li>${v.kind ? venueText(v) : esc(v.title)}</li>`).join("")}</ol>${list.some((v) => v.kind) ? "" : "Нет дополнительных мест по этим условиям."}`;
      $("#walk-images").replaceChildren();
    }
    if ($("#walk-chart")) {
      card.onchange = (e) => {
        if (e.target.closest(".bf-grid") || e.target.name === "scale") draw();
      };
      $("#walk-chart").onclick = (e) => {
        const b = e.target.closest("[data-stop]");
        if (!b) return;
        const pics = d.pictures
          .map((p, i) =>
            p.day === +b.dataset.stop
              ? `<button type=button data-zoom="${r.id}-${r.day}" data-index="${i}"><img src="/api/brief-thumb/${p.media}" alt="${esc(p.alt)}"></button>`
              : "",
          )
          .join("");
        $("#walk-images").innerHTML = pics || "Для этой точки нет фотографий.";
      };
      $("#walk-chart").onkeydown = (e) => {
        if (["Enter", " "].includes(e.key)) {
          e.preventDefault();
          e.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
        }
      };
      draw();
    }
    $("#walk-family").onclick = () => {
      const orient = value("meet").trim(),
        time = value("when");
      if (!orient || !time) {
        err.textContent = "Укажите ориентир и время встречи.";
        return;
      }
      err.textContent = "";
      download(
        "meeting",
        `<h1>Встретимся здесь</h1><h2>${esc(orient)}</h2><p>${esc(time.replace("T", " "))} · ${esc(d.zone)}</p>`,
      );
    };
    $("#walk-save").onclick = async () => {
      try {
        let sum = 0,
          block = "";
        const selected = $("#walk-single").checked ? +value("day") : 0;
        if ($("#walk-single").checked && !selected)
          throw Error("Сначала выберите день.");
        const voiced = $("#walk-voice").checked;
        $("#walk-save").disabled = true;
        for (const s of stops) {
          if (selected && selected !== s.day) continue;
          block += dayText(s);
          if (!voiced) continue;
          let f = $(`[data-voice="${s.day}"]`)?.files[0];
          if (!f) {
            err.textContent = "Озвучиваю день " + s.day;
            const res = await fetch(audioUrl(s));
            if (!res.ok)
              throw Error((await res.json()).detail || "Озвучка недоступна");
            f = await res.blob();
          }
          sum += f.size;
          if (
            sum > 16 * 1024 * 1024 ||
            !/^RIFF....WAVE/s.test(
              String.fromCharCode(
                ...new Uint8Array(await f.slice(0, 12).arrayBuffer()),
              ),
            )
          )
            throw Error("Нужен WAV до 16 МБ в сумме. Можно сохранить по дням.");
          const raw = new Uint8Array(await f.arrayBuffer());
          let str = "";
          for (let n = 0; n < raw.length; n += 8192)
            str += String.fromCharCode(...raw.subarray(n, n + 8192));
          block += `<audio controls src="data:audio/wav;base64,${btoa(str)}"></audio>`;
        }
        err.textContent = "";
        const included = selected
          ? points.filter((p) => p.day === selected)
          : points;
        download(
          "walk",
          `<h1>${esc(r.title)}</h1><p>${esc(d.source)} · ${esc(d.checked)}</p>` +
            station(d.exit) +
            hotel(d) +
            chart(included, false) +
            `<ol>${included.map((v) => `<li>${v.kind ? venueText(v) : esc(v.title)}</li>`).join("")}</ol>` +
            block,
        );
      } catch (e) {
        err.textContent = e.message;
      } finally {
        $("#walk-save").disabled = false;
      }
    };
  }
  async function panorama(src, alt, btn) {
    const img = new Image();
    img.src = src;
    try {
      await img.decode();
    } catch {
      return false;
    }
    if (
      !btn.isConnected ||
      Math.abs(img.naturalWidth / img.naturalHeight - 2) > 0.025
    )
      return false;
    const d = document.createElement("dialog");
    d.className = "bf-dialog";
    d.innerHTML = `<button type=button data-close>Закрыть</button><p>${esc(alt)} · вращайте стрелками</p><canvas width=600 height=320 style="max-width:100%" tabindex=0 aria-label="${esc(alt)}"></canvas><p aria-live=polite></p>`;
    const c = d.querySelector("canvas"),
      ctx = c.getContext("2d"),
      buf = document.createElement("canvas");
    buf.width = 2048;
    buf.height = 1024;
    const source = buf.getContext("2d");
    source.drawImage(img, 0, 0, 2048, 1024);
    const src32 = new Uint32Array(
        source.getImageData(0, 0, 2048, 1024).data.buffer,
      ),
      out = ctx.createImageData(c.width, c.height),
      dst = new Uint32Array(out.data.buffer);
    let yaw = 0,
      tilt = 0;
    function paint() {
      const cos = Math.cos(tilt * rad),
        sin = Math.sin(tilt * rad);
      for (let j = 0, i = 0; j < 320; j++) {
        const y = (160 - j) / 300,
          z = cos - y * sin,
          h = y * cos + sin;
        for (let k = 0; k < 600; k++) {
          const x = (k - 300) / 300,
            u =
              (2048 * (0.5 + (Math.atan2(x, z) + yaw * rad) / (2 * Math.PI)) +
                2048) &
              2047,
            v = Math.max(
              0,
              Math.min(
                1023,
                Math.floor(
                  1024 * (0.5 - Math.atan2(h, Math.hypot(x, z)) / Math.PI),
                ),
              ),
            );
          dst[i++] = src32[v * 2048 + u];
        }
      }
      ctx.putImageData(out, 0, 0);
      d.lastElementChild.textContent = `Поворот ${yaw}° · наклон ${tilt}°`;
    }
    c.onkeydown = (e) => {
      if (!e.key.startsWith("Arrow")) return;
      e.preventDefault();
      yaw =
        (yaw +
          (e.key === "ArrowRight" ? 15 : e.key === "ArrowLeft" ? -15 : 0) +
          360) %
        360;
      tilt = Math.max(
        -80,
        Math.min(
          80,
          tilt + (e.key === "ArrowUp" ? 10 : e.key === "ArrowDown" ? -10 : 0),
        ),
      );
      paint();
    };
    d.querySelector("button").onclick = () => d.close();
    d.onclose = () => {
      d.remove();
      btn.focus({ preventScroll: true });
    };
    document.body.append(d);
    d.showModal();
    paint();
    c.focus();
    return true;
  }
  return { compare, attach, panorama, sunset, schedule };
})();
