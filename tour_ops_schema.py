"""Additive schema for agency operations. No images or order details in the audit."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS tour_campaigns(
    id INTEGER PRIMARY KEY, tour_id INTEGER NOT NULL REFERENCES tours,
    tour_version INTEGER NOT NULL, title TEXT NOT NULL, until_day TEXT NOT NULL,
    approved_by INTEGER NOT NULL REFERENCES accounts, approved_at INTEGER NOT NULL,
    closed_at INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_campaign ON tour_campaigns(tour_id)
    WHERE closed_at IS NULL;
CREATE TABLE IF NOT EXISTS travel_followup(
    code TEXT PRIMARY KEY REFERENCES orders(code) ON DELETE CASCADE,
    requested INTEGER, notice INTEGER, uploaded INTEGER, checked INTEGER,
    muted INTEGER NOT NULL DEFAULT 0, opted_out INTEGER);
CREATE TABLE IF NOT EXISTS travel_attachments(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE REFERENCES travel_followup(code) ON DELETE CASCADE,
    expires INTEGER NOT NULL, photo BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS travel_audit(
    id INTEGER PRIMARY KEY, stamp INTEGER NOT NULL DEFAULT (unixepoch()),
    subject INTEGER NOT NULL, event TEXT NOT NULL, records INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS audit_recent ON travel_audit(subject,stamp);
CREATE TABLE IF NOT EXISTS supplier_checks(
    service TEXT PRIMARY KEY, stamp INTEGER NOT NULL, state TEXT NOT NULL);

CREATE TRIGGER IF NOT EXISTS travel_cleanup AFTER UPDATE OF state ON orders
WHEN NEW.state IN ('cancelled','completed') BEGIN
    DELETE FROM travel_attachments WHERE code=NEW.code;
END;
CREATE TRIGGER IF NOT EXISTS travel_staff_added AFTER INSERT ON accounts
WHEN NEW.role='staff' BEGIN
    INSERT INTO travel_audit(subject,event) VALUES(NEW.id,'staff_added');
END;
CREATE TRIGGER IF NOT EXISTS travel_role AFTER UPDATE OF role ON accounts
WHEN OLD.role<>NEW.role BEGIN
    INSERT INTO travel_audit(subject,event)
    VALUES(NEW.id,CASE WHEN NEW.role='staff' THEN 'staff_added' ELSE 'staff_removed' END);
    DELETE FROM sessions WHERE user_id=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS travel_staff_removed AFTER DELETE ON accounts
WHEN OLD.role='staff' BEGIN
    INSERT INTO travel_audit(subject,event) VALUES(OLD.id,'staff_removed');
END;
"""
