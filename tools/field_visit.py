"""Офлайн-планирование экскурсии и обезличенная выгрузка броней Mango Router."""
from collections import Counter
from html import escape
from math import isfinite
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import argparse
import re


def positive(value, low=1, high=100000):
    if type(value) is not int or not low<=value<=high:
        raise ValueError("Проверьте целое число")
    return value


def code(s):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,24}",s):
        raise ValueError("Используйте условные коды без имён")
    return s


def instant(local, tz):
    # The offset in the input disambiguates repeated hours at DST transitions.
    t=datetime.fromisoformat(local)
    if t.microsecond or t.utcoffset() is None or t.astimezone(tz).isoformat()!=t.isoformat():
        raise ValueError("Проверьте местные часы и смещение от UTC")
    return int(t.timestamp())


def _current_windows(windows):
    """Resolve revisions before filtering approvals, including cancellation tombstones."""
    versions = {}
    latest = {}
    snapshot = []
    for win in windows:
        if any(flag in win and type(win[flag]) is not bool for flag in ("approved", "cancelled")):
            raise ValueError("Для подтверждения и отмены ожидаются true или false")
        if "id" not in win:
            if "revision" in win or win.get("cancelled") or win.get("status") == "cancelled":
                raise ValueError("Для изменения окна нужны id и revision")
            snapshot.append(win)
            continue
        key = code(win["id"])
        revision = positive(win.get("revision"))
        if versions.setdefault((key, revision), win) != win:
            raise ValueError("Конфликт редакций окна обслуживания")
        latest[key] = max(latest.get(key, 0), revision)
    snapshot.extend(versions[item] for item in latest.items())
    by_room = {}
    for win in snapshot:
        if win.get("cancelled") or win.get("status", "approved") not in ("approved", "confirmed"):
            continue
        if win.get("approved") is True:
            by_room.setdefault(code(win["room"]), []).append(win)
    return by_room


def _plan_with_notices(reservations, windows, measurements):
    by_room = _current_windows(windows)
    current={}
    for r in reservations:
        key=code(r["code"])
        old=current.get(key)
        version=positive(r["revision"])
        if old and version==old["revision"] and old!=r:
            raise ValueError("Два разных изменения с одним номером")
        if not old or old["revision"]<version:
            current[key]=r
    counts=Counter()
    changes=[]
    notifications={}
    for key,r in current.items():
        base=dict(code=key,revision=r["revision"])
        if r["status"]=="cancelled":
            changes.append(dict(**base,cancelled=True))
            continue
        if r["status"]!="confirmed":
            raise ValueError("Нет подтверждения")
        tz=ZoneInfo(r["zone"])
        start,end=(instant(r[k],tz) for k in ("arrival","departure"))
        if start>=end:
            raise ValueError("Проверьте даты заезда и выезда")
        room=code(r["room"])
        changes.append(dict(**base,cancelled=False,start=start,end=end,room=room,
                            limit=positive(r["limit"]),guests=positive(r["guests"])))
        counts[datetime.fromtimestamp(start,tz).replace(minute=0,second=0,microsecond=0).isoformat()]+=1
        for win in by_room.get(room, ()):
            begin, finish = (instant(win[k], tz) for k in ("from", "to"))
            if begin >= finish:
                raise ValueError("Проверьте начало и конец обслуживания")
            # Only disclose the part of the maintenance interval inside this stay.
            interval = max(start, begin), min(end, finish)
            if interval[0] < interval[1]:
                notifications.setdefault(key, set()).add(interval)
    public=[]
    for row in measurements:
        if row.get("approved") is True:
            if row["type"] not in ("Wi-Fi","Ethernet"):
                raise ValueError("Неизвестный тип подключения")
            public.append(dict(area=row["area"],type=row["type"],date=datetime.fromisoformat(row["date"]).date().isoformat(),
                               mbps=positive(row["mbps"],0)))
    plan = {"router":{"schema":"hotel-plan-1","changes":changes},"public":public,
            "arrivals":dict(counts),"notice_queue":list(notifications)}
    return plan, notifications


def hotel_plan(reservations, windows, measurements):
    return _plan_with_notices(reservations, windows, measurements)[0]


def _local_time(timestamp, zone):
    dt = datetime.fromtimestamp(timestamp, zone)
    return f'<time datetime="{dt.isoformat()}">{dt:%d.%m.%Y, %H:%M:%S %z}</time>'


def guest_card(reservations, windows, measurements, booking):
    """Render a portable, script-free guest guide for one current booking."""
    plan, notices = _plan_with_notices(reservations, windows, measurements)
    row=next((r for r in plan["router"]["changes"] if r["code"]==code(booking)),None)
    if row is None or row["cancelled"]:
        raise ValueError("Нет действующей брони")
    original=next(r for r in reservations if r["code"]==booking and r["revision"]==row["revision"])
    departure=datetime.fromisoformat(original["departure"]).strftime("%d.%m.%Y, %H:%M %z")
    html = [
        '<!doctype html><html lang="ru"><meta charset="utf-8">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'">""",
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>Гостевой Wi-Fi · Mango Travel</title><main>',
        '<h1>Как подключиться к Wi-Fi</h1>',
        f'<p>Помещение {escape(row["room"])} · выезд {departure}, местное время.</p>',
        '<ol><li>При заезде уточните у администратора имя гостевой сети.</li>',
        '<li>Выберите эту сеть в настройках Wi-Fi. Получите личный пароль у администратора.</li>',
        '<li>Если все места заняты, отключите одно из своих устройств.</li></ol>',
        f'<p>Гостей {row["guests"]}. Одновременно можно подключить {row["limit"]} устройств.</p>',
    ]
    if booking in notices:
        zone = ZoneInfo(original["zone"])
        html.append('<h2>Плановое обслуживание сети</h2><p>Возможны перебои Wi-Fi. '
                    'Указано местное время в пределах вашего проживания.</p><ul>')
        for begin, finish in sorted(notices[booking]):
            html.append(f'<li>С {_local_time(begin, zone)} до {_local_time(finish, zone)}</li>')
        html.append('</ul>')
    if plan["public"]:
        html.append('<h2>Замеры на объекте</h2><ul>')
        for m in plan["public"]:
            html.append(f'<li>{escape(m["area"])} · {m["date"]} · {m["type"]} · {m["mbps"]} Мбит/с</li>')
        html.append('</ul>')
    return "".join(html)+f'<p>Редакция брони {row["revision"]}. После переселения или изменения расписания получите новую памятку.</p></main></html>'


def lesson(data):
    people=positive(data["people"])
    min_age=positive(data["youngest"],0,120)
    sets=(people+positive(data["pair"])-1)//data["pair"]
    lessons=[]
    for stop in data["stops"]:
        code(stop["id"])
        resource=stop["model"]
        if resource not in ("led","rc","start"):
            raise ValueError("Модель отсутствует в офлайн-наборе")
        total=positive(stop["setup"],0)+positive(stop["minutes"])
        if total>positive(stop["window"]):
            raise ValueError("Занятие не помещается в отведённое время")
        mode="practice"
        if min_age<positive(stop["minimum"],0,120):
            mode="demo"
        elif not set(stop["requires"])<=set(data["available"]):
            mode="simulation"
        lessons.append(dict(stop=stop["id"],model=resource,minutes=total,mode=mode))
    needs=Counter(code(n) for n in data.get("needs",[]))
    if not set(needs)<={"seating","ramp","captions","large_print"}:
        raise ValueError("Выберите потребности из списка")
    returned=set(data.get("returned",[]))
    if not returned<=set(range(1,sets+1)):
        raise ValueError("Неизвестный комплект")
    journal=[]
    for reading in data.get("readings",[]):
        t=datetime.fromisoformat(reading["time"])
        if t.tzinfo is None or reading["unit"] not in ("°C","%","mA","V") or type(reading["value"]) not in (int,float) or not isfinite(reading["value"]):
            raise ValueError("Нужны время, величина и единица")
        journal.append(dict(source="Mango Studio",time=t.astimezone(timezone.utc).isoformat(),
                            value=reading["value"],unit=reading["unit"]))
    return dict(schema="studio-trip-1",sets=sets,outstanding=sets-len(returned),access=dict(needs),lessons=lessons,journal=journal)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("hotel","lesson","card"))
    cli.add_argument("file",type=Path)
    cli.add_argument("--booking")
    args=cli.parse_args()
    data=json.loads(args.file.read_text())
    if args.action=="card":
        if not args.booking:
            cli.error("Укажите --booking")
        print(guest_card(**data,booking=args.booking))
        raise SystemExit(0)
    result=hotel_plan(**data) if args.action=="hotel" else lesson(data)
    print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
