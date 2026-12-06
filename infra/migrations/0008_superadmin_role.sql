-- Superadmin authorization is role-based (src/neocortex/auth/roles.py
-- is_superadmin). Before this, any user whose email matched the reserved owner
-- address case-insensitively was treated as superadmin, regardless of role.
-- Carry the owner account over to the stored role. Exact lowercase match on
-- purpose: mixed-case look-alike rows (e.g. created through the old
-- create-user path) must NOT be promoted.
UPDATE users SET role = 'superadmin' WHERE email = 'me@ittisafur.com';
