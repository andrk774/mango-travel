"""Printable drafts. Generated in memory from the agreed order snapshot."""

from io import BytesIO
from datetime import date, timedelta, datetime, timezone
from html import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from storage import BASE, DEMO

pdfmetrics.registerFont(TTFont("Mango", str(BASE / "public/fonts/DejaVuSans.ttf")))


def pdf(o, kind):
    buf = BytesIO()
    out = SimpleDocTemplate(
        buf,
        leftMargin=44,
        rightMargin=44,
        topMargin=46,
        bottomMargin=48,
        title="Mango Travel " + o["code"],
    )
    parts = []

    def add(text, size=11, color="#17313e", space=9):
        text = "".join(x for x in str(text) if ord(x) >= 32 or x == "\n")
        parts.append(
            Paragraph(
                escape(text).replace("\n", "<br/>"),
                ParagraphStyle(
                    "travel",
                    fontName="Mango",
                    fontSize=size,
                    leading=size * 1.45,
                    textColor=HexColor(color),
                    spaceAfter=space,
                ),
            )
        )

    def h(text):
        add(text, 14, "#00695f")

    add(
        "MANGO   /   TRAVEL      •      "
        + o["code"]
        + ("      •      ДЕМО" if DEMO else ""),
        11,
        "#00695f",
        20,
    )
    add("Проект договора" if kind == "contract" else "Маршрутная путёвка", 24)
    add(
        f"Копия сформирована {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}. "
        f"Версия заявки: {o.get('version', 'не указана')}. Статус: {o.get('state', 'не указан')}. "
        "Сохранённый файл не обновляется. Перед поездкой уточните изменения маршрута и статуса у менеджера.",
        9,
        "#53646d",
    )
    add(
        "Черновик для проверки. Не заменяет подписанный договор, официальную электронную путёвку или документ от поставщика.",
        10,
        "#995100",
    )
    h(o["title"])
    until = date.fromisoformat(o["start"]) + timedelta(days=o["nights"])
    add(
        f"{o['route']}   •   {o['start']} — {until.isoformat()}\\nУчастников — {o['people']}. Стоимость группы — {o['total']:,} ₽.".replace(
            ",", " "
        ).replace("\\n", "\n")
    )
    if kind=="voucher" and o.get("logistics"):
        info=o["logistics"]
        add("Номер · "+("подтверждён" if info["room"] else "не подтверждён"))
        add("Парковка · "+("подтверждена" if info["parking"] else "не подтверждена"))
        if info["pickup"]:
            add("Личное место посадки · "+info["pickup"])
        if info["port"]:
            add("Порт · "+info["port"]+" · "+("встреча подтверждена" if info["dock_ready"] else "нужно согласовать встречу"))
    add("Заказчик — " + o["name"])
    add("Продавец — " + (o["seller"] or "_________________") + "   " + o["support"])
    if o["supplier"]:
        add(
            "Поставщик — "
            + o["supplier"]
            + "   Бронь — "
            + (o["reference"] or "ожидается")
        )
    if kind == "contract":
        h("Предмет и расчёты")
        add(
            "Продавец обязуется организовать указанные ниже услуги для заказчика в согласованные даты. Заказчик оплачивает услуги в порядке, установленном сторонами."
        )
        add(
            "Срок и порядок расчёта _____________________________\nУсловия изменения, отмены и возврата _______________\nТуроператор, регистрационные и иные обязательные сведения ________________________________________"
        )
    h("Программа")
    for i, p in enumerate(o["program"].splitlines(), 1):
        add(f"День {i}   ·   {p}")
    h("В стоимость входит")
    add(o["includes"])
    if kind == "contract":
        add(
            "\nПодписи сторон\n\nПродавец __________________   Заказчик __________________"
        )
    out.build(parts)
    return buf.getvalue()


def calendar(o):
    def clean(v):
        return (
            v.replace("\\", "\\\\")
            .replace("\r", "")
            .replace("\n", r"\n")
            .replace(";", r"\;")
            .replace(",", r"\,")
        )

    start = date.fromisoformat(o["start"])
    end = start + timedelta(days=o["nights"] + 1)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Mango Travel//RU",
        "BEGIN:VEVENT",
        "UID:" + o["code"] + "@mango.travel",
        "DTSTAMP:"
        + datetime.fromtimestamp(o["updated"], timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "SEQUENCE:" + str(o["version"]),
        "DTSTART;VALUE=DATE:" + start.strftime("%Y%m%d"),
        "DTEND;VALUE=DATE:" + end.strftime("%Y%m%d"),
        "SUMMARY:" + clean(o["title"]),
        "LOCATION:" + clean(o["route"]),
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    result = []
    for line in lines:
        part = ""
        for ch in line:
            if len((part + ch).encode()) > 75:
                result.append(part)
                part = " "
            part += ch
        result.append(part)
    return "\r\n".join(result) + "\r\n"
