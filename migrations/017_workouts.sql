-- Workout page. The exercises themselves live in app/services/workout.py; these
-- tables hold what was done and any targets changed on the site.

-- One row per exercise per day. For a set-based workout `sets` is the number of
-- sets done and `amount` the target reps or seconds at the time; for the fitness
-- test `sets` is 1 and `amount` is the result.
CREATE TABLE IF NOT EXISTS workout_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    date     TEXT    NOT NULL,
    workout  TEXT    NOT NULL,
    exercise TEXT    NOT NULL,
    sets     INTEGER NOT NULL CHECK (sets >= 1),
    amount   INTEGER NOT NULL CHECK (amount >= 0),
    UNIQUE (date, workout, exercise)
);

-- A workout marked finished on a day.
CREATE TABLE IF NOT EXISTS workout_finished (
    date    TEXT NOT NULL,
    workout TEXT NOT NULL,
    PRIMARY KEY (date, workout)
);

-- Changed targets: (sets, reps or seconds) for a set-based workout, or the
-- (good, excellent) scores for the fitness test. No row means the default in code.
CREATE TABLE IF NOT EXISTS workout_targets (
    workout  TEXT    NOT NULL,
    exercise TEXT    NOT NULL,
    first    INTEGER NOT NULL,
    second   INTEGER NOT NULL,
    PRIMARY KEY (workout, exercise)
);
