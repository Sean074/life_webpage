-- Wealth: three additions to what the projection assumes.
--   cash_return_rate    cash accounts (type 'savings') earn bank interest, not the
--                       investment return.
--   retirement_income   pension or similar: a year's amount before tax, in today's
--                       dollars (it rises with inflation).
--   retirement_income_start_year
--                       first calendar year the pension is paid; 0 means from the
--                       retirement year. It is never paid before retirement.
--   retirement_tax_rate share of retirement income and withdrawals lost to tax; 0
--                       keeps the old behaviour until a rate is chosen.
ALTER TABLE wealth_projection_params ADD COLUMN cash_return_rate REAL NOT NULL DEFAULT 0.03;
ALTER TABLE wealth_projection_params ADD COLUMN retirement_income REAL NOT NULL DEFAULT 0;
ALTER TABLE wealth_projection_params ADD COLUMN retirement_income_start_year INTEGER NOT NULL DEFAULT 0;
ALTER TABLE wealth_projection_params ADD COLUMN retirement_tax_rate REAL NOT NULL DEFAULT 0;
