"""Track discrepancies. A review never mutates an order, policy or payment."""

import math
import time


def migrate(c):
    if "cancel_rule" not in {r[1] for r in c.execute("PRAGMA table_info(tours)")}:
        c.execute(
            "ALTER TABLE tours ADD COLUMN cancel_rule TEXT NOT NULL DEFAULT 'unknown'"
        )
    for statement in [
        """CREATE TABLE IF NOT EXISTS price_observations(
            tour_id INTEGER PRIMARY KEY REFERENCES tours ON DELETE CASCADE,
            feed_key TEXT NOT NULL, missing_since INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS forecast_terms(
            code TEXT PRIMARY KEY REFERENCES orders(code) ON DELETE CASCADE,
            rule TEXT NOT NULL, paid_at INTEGER)""",
        """CREATE TABLE IF NOT EXISTS refund_settled(
            ref TEXT PRIMARY KEY REFERENCES refunds(key) ON DELETE CASCADE,
            stamp INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS review_cases(
            id INTEGER PRIMARY KEY,code TEXT NOT NULL REFERENCES orders(code) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('refund','policy')),reason TEXT NOT NULL,
            opened INTEGER NOT NULL, since INTEGER NOT NULL, first_decision INTEGER,
            decided INTEGER, closed INTEGER, reopened INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 1, UNIQUE(code,kind))""",
        "CREATE INDEX IF NOT EXISTS review_order ON refunds(code,status)",
        "CREATE TABLE IF NOT EXISTS review_dirty(code TEXT PRIMARY KEY)",
        """CREATE TRIGGER IF NOT EXISTS forecast_sale AFTER INSERT ON orders BEGIN
            INSERT INTO forecast_terms(code,rule,paid_at)
              SELECT NEW.code,cancel_rule,CASE WHEN NEW.paid THEN unixepoch() END
              FROM tours WHERE id=NEW.tour_id;
            END""",
        """CREATE TRIGGER IF NOT EXISTS forecast_payment AFTER UPDATE OF paid ON orders
            WHEN NEW.paid=1 AND OLD.paid=0 BEGIN
            UPDATE forecast_terms SET paid_at=unixepoch() WHERE code=NEW.code;
            END""",
        """CREATE TRIGGER IF NOT EXISTS feed_rebind AFTER UPDATE OF feed_key,supplier ON tours
            WHEN OLD.feed_key!=NEW.feed_key OR OLD.supplier!=NEW.supplier BEGIN
            DELETE FROM price_observations WHERE tour_id=NEW.id;
            END""",
    ]:
        c.execute(statement)
    for table, keys, events in [
        (
            "orders",
            "SELECT {row}.code",
            ["INSERT", "UPDATE OF paid,refunded,state,total,payment"],
        ),
        (
            "refunds",
            "SELECT {row}.code",
            ["INSERT", "UPDATE OF amount,status", "DELETE"],
        ),
        (
            "compare_policies",
            "SELECT code FROM orders WHERE id={row}.order_id",
            ["INSERT", "UPDATE OF status", "DELETE"],
        ),
    ]:
        for event in events:
            verb = event.split()[0]
            selection = keys.format(row="OLD" if verb == "DELETE" else "NEW")
            c.execute(f"""
                CREATE TRIGGER IF NOT EXISTS review_{table}_{verb} AFTER {event} ON {table}
                BEGIN INSERT OR IGNORE INTO review_dirty(code) {selection}; END""")
    for event in ("INSERT", "UPDATE OF status"):
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS refund_settled_{event.split()[0]}
            AFTER {event} ON refunds WHEN NEW.status='succeeded' BEGIN
            INSERT OR IGNORE INTO refund_settled VALUES(NEW.key,unixepoch()); END""")
    # Older orders have no reliable cancellation terms or payment timestamps.
    c.execute("INSERT OR IGNORE INTO review_dirty(code) SELECT code FROM orders")


def sync(c):
    # Inspect the FINAL state in the same transaction. A successful refund updates
    # two tables and must not create a transient incident between the two writes.
    now = int(time.time())
    for row in c.execute("""SELECT o.code,o.state,o.paid,o.payment,o.pay_key,o.total,o.refunded,
                p.status AS policy, COALESCE(sum(r.amount) FILTER(WHERE r.status='succeeded'),0) AS settled,
                count(*) FILTER(WHERE r.status='unknown' AND r.created<=unixepoch()-60) AS unknown
                FROM review_dirty d JOIN orders o ON d.code=o.code
                LEFT JOIN compare_policies p ON p.order_id=o.id
                LEFT JOIN refunds r ON r.code=o.code GROUP BY o.id"""):
        reason = None
        if (
            row["refunded"] != row["settled"]
            or not 0 <= row["refunded"] <= row["total"]
        ):
            reason = "amount"
        elif row["settled"] and (not row["paid"] or not row["payment"]):
            reason = "unpaid"
        elif (
            row["paid"] and row["pay_key"] and row["payment"]
            and row["state"] in ("new", "contact") and row["refunded"] < row["total"]
        ):
            reason = "late_payment"
        elif row["unknown"]:
            reason = "unverified"
        elif (
            row["paid"]
            and row["state"] == "cancelled"
            and row["refunded"] < row["total"]
        ):
            reason = "balance"
        policy = (
            "pending"
            if row["policy"] == "pending" and row["state"] == "confirmed"
            else None
        )
        for kind, issue in (("refund", reason), ("policy", policy)):
            if not issue:
                c.execute(
                    """UPDATE review_cases SET closed=?,first_decision=COALESCE(first_decision,?),
                            revision=revision+1 WHERE code=? AND kind=? AND closed IS NULL""",
                    (now, now, row["code"], kind),
                )
                continue
            c.execute(
                """INSERT INTO review_cases(code,kind,reason,opened,since) VALUES(?,?,?,?,?)
                ON CONFLICT(code,kind) DO UPDATE SET
                reason=excluded.reason,closed=NULL,
                reopened=reopened+(closed IS NOT NULL),
                decided=CASE WHEN closed IS NULL THEN decided END,
                since=CASE WHEN closed IS NULL THEN since ELSE excluded.since END,
                revision=revision+1 WHERE closed IS NOT NULL OR reason<>excluded.reason""",
                (row["code"], kind, issue, now, now),
            )
    c.execute("DELETE FROM review_dirty")


def stats(c):
    summary = []
    for kind in ("refund", "policy"):
        delays = [
            max(0, r[0])
            for r in c.execute(
                """SELECT first_decision-opened FROM review_cases WHERE kind=? AND closed IS NOT NULL
                AND first_decision IS NOT NULL ORDER BY 1""",
                (kind,),
            )
        ]
        n = len(delays)
        count, again = c.execute(
            """SELECT count(*), count(*) FILTER(WHERE reopened>0)
            FROM review_cases WHERE kind=? AND (closed IS NOT NULL OR reopened>0)""",
            (kind,),
        ).fetchone()
        summary.append(
            dict(
                kind=kind,
                closed=n,
                median=(delays[(n - 1) // 2] + delays[n // 2]) / 2 if n else None,
                p90=delays[math.ceil(n * 0.9) - 1] if n else None,
                decided=count,
                reopened=again,
            )
        )
    stamp = int(time.time())
    queue = [
        dict(r)
        for r in c.execute(
            """SELECT id,code,kind,reason,revision,decided,reopened,
            MAX(0,?-since) AS age FROM review_cases WHERE closed IS NULL ORDER BY since,id""",
            (stamp,),
        )
    ]
    issued = [
        dict(r)
        for r in c.execute("""SELECT r.id,r.code,r.revision FROM review_cases r
        JOIN orders o ON o.code=r.code JOIN compare_policies p ON p.order_id=o.id
        WHERE r.kind='policy' AND r.closed IS NOT NULL AND p.status='issued' AND o.state='confirmed'
            AND o.start>=date('now') ORDER BY o.start,r.id""")
    ]
    return dict(stats=summary, pending=queue, issued=issued)
