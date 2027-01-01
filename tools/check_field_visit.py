"""Локальная проверка. Соседние каталоги mango-router и mango-studio."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from field_visit import lesson,hotel_plan,instant,guest_card
from zoneinfo import ZoneInfo

root=Path(__file__).resolve().parents[2]
def router(plans,now):
    body=json.dumps({"plans":plans,"now":now,"cleanup":1800})
    script="const m=require('./web/measurements.js');console.log(JSON.stringify(m.evaluate('hotel',require('fs').readFileSync(0,'utf8'))))"
    return json.loads(subprocess.check_output(["node","-e",script],input=body,text=True,cwd=root/"mango-router"))


a=dict(code="XYZ",revision=1,arrival="2030-01-01T12:00:00+03:00",
       departure="2030-01-02T09:00:00+03:00",guests=4,limit=2,room="A",
       zone="Europe/Moscow",person="PRIVATE",status="confirmed")
b=dict(a,room="B",revision=2)
c=dict(a,status="cancelled",revision=3)
current=instant(a["arrival"],ZoneInfo("Europe/Moscow"))
win=dict(room="A",approved=True,**{"from":a["arrival"],"to":a["departure"]})
measure=dict(area="Конференц-зал",date="2030-01-01",mbps=75,type="Wi-Fi",approved=True,ip="PRIVATE")
first=hotel_plan([a],[win],[measure,dict(measure,approved=False)])
assert first["notice_queue"]==["XYZ"] and len(first["public"])==1
assert "PRIVATE" not in json.dumps(first) and sum(first["arrivals"].values())==1
assert router([first],current-1)["Очередь"][0]["Состояние"]=="ожидает"
assert router([first],current+21*3600)["Очередь"][0]["Состояние"]=="истекла"
second=hotel_plan([a,b],[win],[])
assert second["notice_queue"]==[]
data=router([second,first],current)
assert data["Очередь"][0]["Помещение"]=="B" and data["Очередь"][0]["Нужна очередь устройств"]
cancel=hotel_plan([c],[],[])
assert not router([first,cancel,second],current)["Очередь"]
for start in ("08:15","09:20","09:30"):
    later=dict(a,code="U",arrival="2030-01-02T"+start+":00+03:00",departure="2030-01-02T15:00:00+03:00")
    result=router([hotel_plan([a,later],[],[])],current)["Очередь"][0]
    assert (result["Состояние"]=="пересечение")==(start!="09:30")
print("PASS Travel → Router · hotel time, revision, transfer, cancellation, privacy, cleanup")

stop=dict(model="led",setup=10,minutes=30,window=40,id="hall",requires=["socket"],minimum=12)
course=dict(people=17,youngest=9,pair=2,available=[],stops=[stop,dict(stop,id="rc",model="rc",minimum=8)],
            returned=list(range(1,9)),needs=["ramp","seating","ramp"],
            readings=[dict(time=a["arrival"],value=21.3,unit="°C")])
plan=lesson(course)
assert plan["sets"]==9 and plan["outstanding"]==1 and plan["access"]["ramp"]==2
assert plan["journal"][0]["source"]=="Mango Studio"
with TemporaryDirectory() as tmp:
    path=Path(tmp)/"visit.json"
    path.write_text(json.dumps(plan))
    output=json.loads(subprocess.check_output(["node",root/"mango-studio/tools/field-trip.cjs",path]))
    assert output[0]["mode"]=="demo" and "330 Ω" in output[0]["result"]
    assert output[1]["mode"]=="simulation" and "1 ms" in output[1]["result"]
try:
    lesson(dict(course,stops=[dict(stop,window=39)]))
except ValueError:
    pass
else:
    raise AssertionError("Превышено окно")
print("PASS Travel → Studio · field class, ages, offline models, inventory and accessibility")

html=guest_card([a,dict(b,code="SECOND")],[win],[measure,dict(measure,area="PRIVATE",approved=False),
    dict(measure,area="<script>demo</script>")],"XYZ")
assert all(v not in html for v in ("PRIVATE","<script>","SECOND","XYZ","http://","https://","<img"))
assert "обслуживание" in html and "Конференц-зал" in html and "4. Одновременно можно подключить 2" in html
try:
    guest_card([a,c],[],[],"XYZ")
except ValueError:
    pass
else:
    raise AssertionError("Памятка отменённой брони")
print("PASS offline guest card, public measurements, maintenance, no private details")

# Same room, different stays. A third booking occupies an unrelated room.
prior = dict(a, code="PRIOR", arrival="2030-01-01T08:00:00+03:00", departure=a["arrival"])
later = dict(a, code="LATER", arrival=a["departure"], departure="2030-01-02T16:00:00+03:00")
other = dict(a, code="SECOND", room="B")
guests = [a, prior, later, other]
night = dict(win, id="UPLINK_PRIVATE", revision=1, contact="SECRET",
             **{"from": "2030-01-01T23:50:00+03:00", "to": "2030-01-02T00:20:00+03:00"})
noon = dict(win, id="NOON", revision=1, to="2030-01-01T12:10:00+03:00")
windows = [night, noon, night, dict(win, approved=False)]
assert hotel_plan(guests, windows, [])["notice_queue"] == ["XYZ"]
for booking in ("PRIOR", "LATER", "SECOND"):
    page = guest_card(guests, windows, [], booking)
    assert "<time" not in page and "обслуживание" not in page
page = guest_card(guests, windows, [], "XYZ")
assert page.count("<time ") == 4
assert page.index(noon["from"]) < page.index(night["from"]) < page.index(night["to"])
assert "02.01.2030, 00:20:00 +0300" in page
assert not any(secret in page for secret in ("SECRET", "PRIVATE", "XYZ", "SECOND", "PRIOR", "LATER", "NOON"))
assert "UPLINK_PRIVATE" not in json.dumps(hotel_plan(guests, windows, []))

# Both endpoints are clipped. Do not expose another guest's part of the outage.
long_window = dict(win, **{"from": prior["arrival"], "to": later["departure"]})
page = guest_card(guests, [long_window], [], "XYZ")
assert prior["arrival"] not in page and later["departure"] not in page
assert a["arrival"] in page and a["departure"] in page
moved = dict(night, revision=2, room="B")
assert hotel_plan(guests, [moved, night], [])["notice_queue"] == ["SECOND"]
assert "<time" not in guest_card(guests, [moved, night], [], "XYZ")
for change in ({"cancelled": True}, {"status": "cancelled"}, {"approved": False}):
    withdrawn = dict(change, id=night["id"], revision=3)
    removed = [withdrawn, night, moved, withdrawn]
    assert hotel_plan(guests, removed, [])["notice_queue"] == []
    assert "<time" not in guest_card(guests, removed, [], "SECOND")
    assert guest_card(guests, removed + [noon], [], "XYZ").count("<time ") == 2

# A repeated hour is still an ordered interval in absolute time.
berlin = dict(a, zone="Europe/Berlin", arrival="2030-10-27T01:00:00+02:00",
              departure="2030-10-27T06:00:00+01:00")
repeat = dict(win, **{"from": "2030-10-27T02:45:00+02:00", "to": "2030-10-27T02:15:00+01:00"})
page = guest_card([berlin], [repeat], [], "XYZ")
assert "02:45:00 +0200" in page and "02:15:00 +0100" in page
for invalid in ([night, dict(night, room="B")], [dict(night, to=night["from"])],
                [dict(night, approved="true")], [dict(night, approved=1)],
                [dict(night, to=a["arrival"])], [dict(win, to="2030-01-02T02:00:00+04:00")],
                [dict(win, to="2030-01-02T02:00:00")], [dict(win, revision=2)]):
    try:
        guest_card(guests, invalid, [], "XYZ")
    except ValueError:
        pass
    else:
        raise AssertionError("Недопустимое окно обслуживания")
print("PASS maintenance notices · dates, timezone, half-open stays, revisions, withdrawal, privacy")

# Render the exact input in the operator guide and update it after cancellation.
guide = (root / "mango-travel/docs/FIELD_VISIT.md").read_text(encoding="utf-8")
hotel, withdrawal = [json.loads(section.split("```")[0]) for section in guide.split("```json\n")[1:]]
with TemporaryDirectory() as tmp:
    source = Path(tmp) / "hotel.json"
    command = [sys.executable, Path(__file__).with_name("field_visit.py"), "card", source, "--booking", "R1"]
    source.write_text(json.dumps(hotel))
    page = subprocess.check_output(command, text=True)
    assert "23:50:00 +0300" in page and "00:20:00 +0300" in page
    assert "NET1" not in page and "R1" not in page
    hotel["windows"].append(withdrawal)
    source.write_text(json.dumps(hotel))
    page = subprocess.check_output(command, text=True)
    assert "<time" not in page and "обслуживание" not in page
print("PASS CLI · guest card from guide before and after cancellation")
