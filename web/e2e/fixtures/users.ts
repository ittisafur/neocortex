import type { User } from "../../src/lib/types";

export const OPERATOR_EMAIL = "alex.rivera@example.test";
export const OPERATOR_PASSWORD = "correct-horse";
export const ADMIN_EMAIL = "morgan.chen@example.test";
export const ADMIN_PASSWORD = "admin-horse";
export const DEMO_EMAIL = "demo.guest@example.test";
export const DEMO_PASSWORD = "demo-pass";

export const operatorUser: User = {
  id: "user_operator_alex",
  email: OPERATOR_EMAIL,
  name: "Alex Rivera",
  role: "operator",
  created_at: "2026-01-15T09:00:00Z",
};

export const adminUser: User = {
  id: "user_admin_morgan",
  email: ADMIN_EMAIL,
  name: "Morgan Chen",
  role: "admin",
  created_at: "2026-01-10T09:00:00Z",
};

export const demoUser: User = {
  id: "user_demo_guest",
  email: DEMO_EMAIL,
  name: "Demo Guest",
  role: "demo",
  expires_at: "2026-12-31T00:00:00Z",
  created_at: "2026-10-01T00:00:00Z",
};

export const RATE_LIMIT_MESSAGE = "too many login attempts, try again in a minute";
export const INVALID_CREDENTIALS = "invalid credentials";
