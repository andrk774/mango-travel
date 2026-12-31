"""Additive migration from 0.1. Only the schema and the bundled demo are touched."""

import json

EXTRA = {
    "tours": {
        "rates": "TEXT NOT NULL DEFAULT '{}'",
        "points": "TEXT NOT NULL DEFAULT '[]'",
        "supplier": "TEXT NOT NULL DEFAULT ''",
        "feed_key": "TEXT NOT NULL DEFAULT ''",
        "synced_at": "INTEGER NOT NULL DEFAULT 0",
    },
    "orders": {
        "hold_until": "INTEGER NOT NULL DEFAULT 0",
        "supplier": "TEXT NOT NULL DEFAULT ''",
        "reference": "TEXT NOT NULL DEFAULT ''",
        "manager": "TEXT NOT NULL DEFAULT ''",
        "follow_up": "INTEGER",
        "cost": "INTEGER",
        "expense": "INTEGER NOT NULL DEFAULT 0",
        "refunded": "INTEGER NOT NULL DEFAULT 0",
        "consent_version": "TEXT NOT NULL DEFAULT '0.1'",
        "quoted_version": "INTEGER",
        "payment_started": "INTEGER",
        "fiscal": "TEXT NOT NULL DEFAULT ''",
        "receipt_data": "TEXT",
        "seller": "TEXT NOT NULL DEFAULT ''",
        "support": "TEXT NOT NULL DEFAULT ''",
        "ages": "TEXT NOT NULL DEFAULT '[]'",
    },
    "accounts": {"telegram_id": "TEXT"},
}
DDL = [
    "CREATE UNIQUE INDEX IF NOT EXISTS linked_telegram ON accounts(telegram_id) WHERE telegram_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS operator_key ON tours(feed_key) WHERE feed_key<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS order_payment ON orders(payment) WHERE payment IS NOT NULL",
    """CREATE TABLE IF NOT EXISTS deliveries(
  id INTEGER PRIMARY KEY, code TEXT REFERENCES orders(code) ON DELETE CASCADE, channel TEXT NOT NULL,
  attempts INTEGER DEFAULT 0, due INTEGER, sent INTEGER, UNIQUE(code,channel))""",
    """CREATE TABLE IF NOT EXISTS refunds(
  key TEXT PRIMARY KEY,code TEXT NOT NULL REFERENCES orders(code),amount INTEGER NOT NULL CHECK(amount>0),
  note TEXT NOT NULL,actor INTEGER REFERENCES accounts,created INTEGER NOT NULL,external TEXT UNIQUE,
  status TEXT NOT NULL DEFAULT 'unknown',fiscal TEXT NOT NULL DEFAULT '', receipt_data TEXT)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS refund_pending ON refunds(code) WHERE status IN ('pending','unknown')""",
    """CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY,code TEXT REFERENCES orders(code) ON DELETE CASCADE,
  actor INTEGER REFERENCES accounts,stamp INTEGER NOT NULL,detail TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS jobs(
  name TEXT PRIMARY KEY,due INTEGER NOT NULL,last_ok INTEGER,error TEXT,lease TEXT)""",
    "CREATE INDEX IF NOT EXISTS queue ON deliveries(due) WHERE sent IS NULL",
]

# Approximate landmarks in the example itineraries, latitude before longitude.
DEMO_POINTS = {
    "cappadocia": [
        ["Кайсери", 38.72, 35.49],
        ["Гёреме", 38.64, 34.83],
        ["Каймаклы", 38.46, 34.75],
        ["Аванос", 38.72, 34.85],
    ],
    "maldives": [["Мале", 4.176, 73.51], ["Атолл Ари", 3.86, 72.83]],
    "mountains": [
        ["Горно-Алтайск", 51.96, 85.96],
        ["Чемал", 51.41, 86],
        ["Чике-Таман", 50.64, 86.31],
        ["Курай", 50.23, 87.93],
        ["Кызыл-Чин", 50.05, 88.3],
    ],
    "bali": [
        ["Денпасар", -8.65, 115.22],
        ["Убуд", -8.51, 115.26],
        ["Тегаллаланг", -8.43, 115.28],
        ["Улун-Дану", -8.28, 115.17],
    ],
    "phi-phi": [["Пхукет", 7.88, 98.39], ["Пхи-Пхи", 7.74, 98.77]],
    "istanbul": [
        ["Султанахмет", 41.006, 28.976],
        ["Кадыкёй", 40.99, 29.03],
        ["Галата", 41.026, 28.974],
        ["Гранд-базар", 41.01, 28.968],
    ],
    "dubai": [["Дубай-Марина", 25.08, 55.14], ["Старый город", 25.265, 55.3]],
    "vietnam": [["Ханой", 21.02, 105.84], ["Халонг", 20.96, 107.05]],
    "moscow": [
        ["Красная площадь", 55.754, 37.62],
        ["Зарядье", 55.751, 37.628],
        ["Китай-город", 55.755, 37.632],
        ["Замоскворечье", 55.733, 37.626],
    ],
    "santorini": [["Фира", 36.417, 25.431], ["Ия", 36.461, 25.375]],
    "kenya": [
        ["Найроби", -1.29, 36.82],
        ["Озеро Найваша", -0.77, 36.36],
        ["Масаи-Мара", -1.5, 35.14],
    ],
    "italy": [
        ["Верона", 45.44, 10.99],
        ["Озеро Брайес", 46.694, 12.085],
        ["Тре-Чиме", 46.62, 12.3],
        ["Валь-Гардена", 46.56, 11.72],
    ],
}


def migrate(c, demo):
    import groups as group_travel
    group_travel.migrate(c)
    migrate_02(c, demo)
    columns = {r[1] for r in c.execute("PRAGMA table_info(tours)")}
    if "quota_pool" not in columns:
        c.execute("ALTER TABLE tours ADD COLUMN quota_pool TEXT NOT NULL DEFAULT ''")
    if "family" not in columns:
        c.execute("ALTER TABLE tours ADD COLUMN family TEXT NOT NULL DEFAULT '{}'")
    if "access_route" not in columns:
        c.execute("ALTER TABLE tours ADD COLUMN access_route TEXT NOT NULL DEFAULT '{}'")
    c.execute("CREATE INDEX IF NOT EXISTS tours_by_pool ON tours(quota_pool)")
    if "requested_reserve" not in {
        r[1] for r in c.execute("PRAGMA table_info(orders)")
    }:
        c.execute(
            "ALTER TABLE orders ADD COLUMN requested_reserve INTEGER CHECK(requested_reserve IN (0,1))"
        )


def migrate_02(c, demo):
    if c.execute("SELECT 1 FROM metadata WHERE key='migration_02'").fetchone():
        return
    for table, fields in EXTRA.items():
        columns = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for name, spec in fields.items():
            if name not in columns:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")
    for sql in DDL:
        c.execute(sql)
    c.execute(
        "UPDATE orders SET payment_started=updated WHERE pay_key IS NOT NULL AND payment_started IS NULL"
    )
    if demo:
        from catalog import SAMPLES

        for title, _, _, image, *_ in SAMPLES:
            pts = [
                dict(label=s, lat=a, lon=b) for s, a, b in DEMO_POINTS.get(image, [])
            ]
            c.execute(
                "UPDATE tours SET points=? WHERE title=? AND image=? AND points='[]'",
                (json.dumps(pts), title, image),
            )
    c.execute("INSERT INTO metadata VALUES('migration_02','1')")
