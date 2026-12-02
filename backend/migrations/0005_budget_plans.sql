-- dialect: postgresql
-- Budget plans: the Needs / Wants / Savings & Investments split for a month.
--
-- `monthly_total` is the envelope the percentages apply to. Zero means the API
-- falls back to the sum of the month's micro budgets, then to that month's
-- income. One plan per user per month; the app upserts it.
--
-- `Base.metadata.create_all()` also creates this table, so this file exists for
-- deployments that apply migrations explicitly and to document the shape.

CREATE TABLE IF NOT EXISTS budget_plans (
    id              SERIAL PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users(id),
    month           VARCHAR(7) NOT NULL,
    monthly_total   NUMERIC(14,2) NOT NULL DEFAULT 0,
    needs_pct       NUMERIC(5,2) NOT NULL DEFAULT 50,
    wants_pct       NUMERIC(5,2) NOT NULL DEFAULT 30,
    savings_pct     NUMERIC(5,2) NOT NULL DEFAULT 20
);

CREATE INDEX IF NOT EXISTS ix_budget_plans_user_id ON budget_plans (user_id);
CREATE INDEX IF NOT EXISTS ix_budget_plans_month ON budget_plans (month);
