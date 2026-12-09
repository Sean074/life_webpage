-- Today page: a short to-do list per day, written the night before and marked
-- off on the day. `done` is NULL until the item is marked, so an item nobody
-- looked at is not counted as a failure. The score is always computed from
-- these rows; it is never stored.
CREATE TABLE IF NOT EXISTS todos (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    date     TEXT    NOT NULL,
    position INTEGER NOT NULL CHECK (position BETWEEN 1 AND 3),
    text     TEXT    NOT NULL,
    done     INTEGER CHECK (done IN (0, 1)),
    UNIQUE (date, position)
);
