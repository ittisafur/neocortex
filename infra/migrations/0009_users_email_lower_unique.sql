-- Emails are stored normalized (trim + lowercase) since the superadmin
-- escalation fix; normalize legacy rows and enforce case-insensitive
-- uniqueness so look-alike accounts (`Foo@x` vs `foo@x`) cannot exist.
-- Checked against the 2026-12-07 export of the source DB: 0 case-variant
-- duplicate groups and 0 non-normalized rows. If a duplicate ever exists the
-- index creation fails loudly instead of rows being merged or deleted.
UPDATE users SET email = lower(trim(email)) WHERE email != lower(trim(email));
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));
