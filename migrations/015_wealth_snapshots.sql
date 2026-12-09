-- Net worth history recorded by the site. Until now the history chart read only
-- data/finance.csv, which the site never writes, so updating balances overwrote
-- the old figures and left no trace. One row per "as of" date; saving balances
-- again for the same date replaces that day's figure.
CREATE TABLE IF NOT EXISTS wealth_snapshots (
    date      TEXT PRIMARY KEY,
    net_worth REAL NOT NULL
);
