-- Today page redesign: a short list of entry categories, a discretionary flag
-- for the monthly budget, and a key/value settings table to hold the budget.
--
-- Retired categories are only hidden from entry forms (active = 0). Their rows
-- stay so historical transactions and the monthly chart filter keep working.
ALTER TABLE expense_categories ADD COLUMN discretionary INTEGER NOT NULL DEFAULT 0;
ALTER TABLE expense_categories ADD COLUMN active INTEGER NOT NULL DEFAULT 1;

INSERT OR IGNORE INTO expense_categories (name) VALUES
    ('eating out'),
    ('entertainment'),
    ('shopping'),
    ('hobbies'),
    ('essentials');

UPDATE expense_categories SET discretionary = 1
    WHERE name IN ('eating out', 'entertainment', 'shopping', 'hobbies');

UPDATE expense_categories SET active = 0
    WHERE name NOT IN ('eating out', 'entertainment', 'shopping', 'hobbies', 'essentials');

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
