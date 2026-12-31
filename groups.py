"""Private travel shortlists. One-use invitations are consumed by an account."""

import hashlib
import json
import secrets
import time
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt


def migrate(c):
    c.execute("""CREATE TABLE IF NOT EXISTS trip_groups(
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES accounts ON DELETE CASCADE,
        snapshot TEXT NOT NULL, expires INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
        decision TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS trip_members(
        id INTEGER PRIMARY KEY AUTOINCREMENT, team TEXT NOT NULL REFERENCES trip_groups ON DELETE CASCADE,
        member INTEGER REFERENCES accounts ON DELETE CASCADE, ticket TEXT UNIQUE, until INTEGER,
        plan TEXT, UNIQUE(team,member))""")
    c.execute("CREATE INDEX IF NOT EXISTS trip_by_member ON trip_members(member)")
    c.execute("""CREATE TABLE IF NOT EXISTS group_replies(
        id INTEGER PRIMARY KEY,
        topic INTEGER NOT NULL REFERENCES trip_members ON DELETE CASCADE,
        speaker INTEGER NOT NULL REFERENCES trip_members ON DELETE CASCADE,
        body TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS by_comment ON group_replies(topic)")


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal[
        "create",
        "invite",
        "join",
        "plan",
        "revoke",
        "decide",
        "delete",
        "leave",
        "reply",
    ]
    team: str = Field(default="", max_length=32)
    revision: StrictInt = Field(default=0, ge=0, le=2**31)
    ticket: str = Field(default="", max_length=80)
    member: StrictInt = Field(default=0, ge=0, le=2**53 - 1)
    tours: list[StrictInt] = Field(default_factory=list, max_length=8)
    vote: StrictInt = 0
    first: date | None = None
    last: date | None = None
    arrive: datetime | None = None
    pace: Literal["active", "calm", "any"] = "any"
    equipment: str = Field(default="", max_length=160)
    comment: str = Field(default="", max_length=400)
    stop: StrictInt = Field(default=1, ge=1, le=91)


def reject(message="Обновите список групп или проверьте приглашение."):
    raise HTTPException(409, message)


def summary(c, row, uid):
    tours = json.loads(row["snapshot"])
    members = []
    owner = row["owner"] == uid
    result = {str(t["id"]): 0 for t in tours}
    plans = []
    decision = json.loads(row["decision"]) if row["decision"] else None
    for item in c.execute(
        "SELECT * FROM trip_members WHERE team=? AND (member IS NOT NULL OR until>unixepoch()) ORDER BY id",
        (row["id"],),
    ):
        if not item["member"] and not owner:
            continue
        mine = item["member"] == uid
        plan = json.loads(item["plan"]) if item["plan"] else {}
        if plan:
            plans.append(plan)
            result[str(plan["vote"])] += 1
        public = {
            k: plan[k]
            for k in ("pace", "equipment", "arrive", "first", "last")
            if k in plan
        }
        if mine or decision:
            public.update(plan)
        elif plan.get("comment"):
            # The comment references the tour. Keep the vote private until closure.
            public.update(
                comment=plan["comment"], stop=plan["stop"], title=plan["title"]
            )
        if plan.get("comment"):
            public["replies"] = [
                {"member": r[0], "comment": r[1]}
                for r in c.execute(
                    "SELECT speaker,body FROM group_replies WHERE topic=? ORDER BY id",
                    (item["id"],),
                )
            ]
        members.append(
            dict(
                id=item["id"],
                mine=mine,
                owner=item["member"] == row["owner"],
                pending=item["member"] is None,
                plan=public,
            )
        )
    ready = len(plans) == sum(not m["pending"] for m in members)
    common = {}
    if ready and all(p["first"] and p["last"] for p in plans):
        first = max(p["first"] for p in plans)
        last = min(p["last"] for p in plans)
        for t in tours:
            common[str(t["id"])] = [
                day
                for day in t["dates"]
                if day >= max(first, date.today().isoformat())
                and (date.fromisoformat(day) + timedelta(days=t["nights"])).isoformat()
                <= last
            ]
    arrivals = [datetime.fromisoformat(p["arrive"]) for p in plans if p.get("arrive")]
    return dict(
        team=row["id"],
        revision=row["revision"],
        owner=owner,
        tours=tours,
        members=members,
        conflict={"active", "calm"} <= {p["pace"] for p in plans},
        common=common,
        meeting=max(arrivals).isoformat()
        if ready and len(arrivals) == len(plans)
        else None,
        decision=decision,
        votes=decision["votes"] if decision else None,
    )


def register(app, db, session, limit):
    def who(c, request):
        uid = session(request, c)["user_id"]
        if not uid:
            raise HTTPException(401, "Войдите в кабинет для работы с группами.")
        return uid

    @app.get("/api/groups")
    def groups(request: Request):
        with db() as c:
            uid = who(c, request)
            rows = c.execute(
                """SELECT g.* FROM trip_groups g JOIN trip_members m ON g.id=m.team
                              WHERE m.member=? AND g.expires>? ORDER BY g.expires DESC""",
                (uid, int(time.time())),
            )
            return [summary(c, r, uid) for r in rows]

    @app.post("/api/groups")
    def change(d: Action, request: Request):
        limit(request, "group", 100, 600)
        with db(True) as c:
            uid = who(c, request)
            now = int(time.time())
            c.execute("DELETE FROM trip_groups WHERE expires<=?", (now,))
            c.execute(
                "DELETE FROM trip_members WHERE member IS NULL AND until<=?", (now,)
            )
            if (
                d.action in {"join", "create"}
                and c.execute(
                    "SELECT count(*) FROM trip_members WHERE member=?", (uid,)
                ).fetchone()[0]
                >= 15
            ):
                reject("Доступно до 15 подборок на пользователя.")
            if d.action == "create":
                if (
                    not d.tours
                    or len(set(d.tours)) != len(d.tours)
                    or any(not 0 < x < 2**53 for x in d.tours)
                ):
                    reject("Выберите от одного до восьми разных туров.")
                snapshots = []
                for key in d.tours:
                    t = c.execute(
                        """SELECT id,title,nights,program,dates,version FROM tours
                                WHERE active=1 AND id=?""",
                        (key,),
                    ).fetchone()
                    if not t:
                        reject("Тур больше не опубликован.")
                    snapshots.append(dict(t, dates=json.loads(t["dates"])))
                team = secrets.token_hex(16)
                c.execute(
                    "INSERT INTO trip_groups(id,owner,snapshot,expires) VALUES(?,?,?,?)",
                    (
                        team,
                        uid,
                        json.dumps(snapshots, ensure_ascii=False),
                        now + 30 * 86400,
                    ),
                )
                c.execute(
                    "INSERT INTO trip_members(team,member) VALUES(?,?)", (team, uid)
                )
                return dict(team=team)
            if d.action == "join":
                token = hashlib.sha256(d.ticket.encode()).hexdigest()
                invite = c.execute(
                    "SELECT * FROM trip_members WHERE ticket=? AND until>?",
                    (token, now),
                ).fetchone()
                if (
                    not invite
                    or c.execute(
                        "SELECT 1 FROM trip_members WHERE team=? AND member=?",
                        (invite["team"], uid),
                    ).fetchone()
                ):
                    reject()
                c.execute(
                    "UPDATE trip_members SET ticket=NULL,member=?,until=NULL WHERE id=?",
                    (uid, invite["id"]),
                )
                c.execute(
                    "UPDATE trip_groups SET revision=revision+1 WHERE id=?",
                    (invite["team"],),
                )
                return dict(team=invite["team"])
            row = c.execute(
                "SELECT * FROM trip_groups WHERE id=?", (d.team,)
            ).fetchone()
            if (
                not row
                or not c.execute(
                    "SELECT 1 FROM trip_members WHERE team=? AND member=?",
                    (d.team, uid),
                ).fetchone()
            ):
                raise HTTPException(403, "Нет доступа к группе.")
            if d.revision != row["revision"]:
                reject("Состав группы или голоса изменились. Обновите список.")
            if d.action not in {"plan", "leave", "reply"} and row["owner"] != uid:
                raise HTTPException(403, "Только для организатора.")
            if row["decision"] and d.action not in {"delete", "revoke", "leave"}:
                reject("Решение уже принято.")
            result = {}
            if d.action == "reply":
                topic = c.execute(
                    "SELECT plan FROM trip_members WHERE id=? AND team=?",
                    (d.member, d.team),
                ).fetchone()
                if (
                    not d.comment
                    or not topic
                    or not json.loads(topic[0] or "{}").get("comment")
                ):
                    reject("Укажите текст и существующий комментарий в этой группе.")
                if (
                    c.execute(
                        "SELECT count(*) FROM group_replies WHERE topic=?", (d.member,)
                    ).fetchone()[0]
                    >= 50
                ):
                    reject("В обсуждении уже 50 ответов.")
                c.execute(
                    "INSERT INTO group_replies(topic,speaker,body) SELECT ?,id,? FROM trip_members WHERE team=? AND member=?",
                    (d.member, d.comment, d.team, uid),
                )
            if d.action == "invite":
                if (
                    c.execute(
                        "SELECT count(*) FROM trip_members WHERE team=?", (d.team,)
                    ).fetchone()[0]
                    >= 12
                ):
                    reject("До 12 участников с учётом приглашений.")
                token = secrets.token_urlsafe(32)
                c.execute(
                    "INSERT INTO trip_members(team,ticket,until) VALUES(?,?,?)",
                    (d.team, hashlib.sha256(token.encode()).hexdigest(), now + 86400),
                )
                result["ticket"] = token
            if d.action in {"revoke", "leave"}:
                clause = "member=?" if d.action == "leave" else "id=?"
                value = uid if d.action == "leave" else d.member
                if not c.execute(
                    "DELETE FROM trip_members WHERE team=? AND member IS NOT ? AND "
                    + clause,
                    (d.team, row["owner"], value),
                ).rowcount:
                    reject()
            if d.action in {"plan", "decide"}:
                chosen = next(
                    (x for x in json.loads(row["snapshot"]) if x["id"] == d.vote), None
                )
                if not chosen:
                    reject("Выберите тур группы.")
                if d.action == "plan":
                    if bool(d.first) != bool(d.last) or (d.first and d.first > d.last):
                        reject("Укажите обе границы отпуска по порядку.")
                    if d.arrive and d.arrive.tzinfo is None:
                        reject("Укажите часовой пояс прибытия.")
                    if d.comment and d.stop > len(chosen["program"].splitlines()):
                        reject("В программе нет такого дня.")
                    plan = d.model_dump(
                        mode="json",
                        include={
                            "vote",
                            "first",
                            "last",
                            "arrive",
                            "pace",
                            "equipment",
                            "comment",
                            "stop",
                        },
                    )
                    plan["title"] = chosen["title"]
                    me = c.execute(
                        "SELECT id,plan FROM trip_members WHERE team=? AND member=?",
                        (d.team, uid),
                    ).fetchone()
                    before = json.loads(me["plan"] or "{}")
                    if any(
                        before.get(k) != plan.get(k)
                        for k in ("vote", "stop", "comment")
                    ):
                        c.execute(
                            "DELETE FROM group_replies WHERE topic=?", (me["id"],)
                        )
                    c.execute(
                        "UPDATE trip_members SET plan=? WHERE team=? AND member=?",
                        (json.dumps(plan, ensure_ascii=False), d.team, uid),
                    )
                else:
                    tally = {str(t["id"]): 0 for t in json.loads(row["snapshot"])}
                    for (plan,) in c.execute(
                        "SELECT plan FROM trip_members WHERE team=? AND plan IS NOT NULL",
                        (d.team,),
                    ):
                        tally[str(json.loads(plan)["vote"])] += 1
                    c.execute(
                        "UPDATE trip_groups SET decision=? WHERE id=?",
                        (
                            json.dumps(
                                dict(tour=chosen, stamp=now, votes=tally),
                                ensure_ascii=False,
                            ),
                            d.team,
                        ),
                    )
                    c.execute(
                        "DELETE FROM trip_members WHERE team=? AND member IS NULL",
                        (d.team,),
                    )
            if d.action == "delete":
                c.execute("DELETE FROM trip_groups WHERE id=?", (d.team,))
            else:
                c.execute(
                    "UPDATE trip_groups SET revision=revision+1 WHERE id=?", (d.team,)
                )
            return result
