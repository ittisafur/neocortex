import { api } from "@/lib/api";
import type { User } from "@/lib/types";

export type AuthOk = { ok: true; user: User };
export type AuthFail = { ok: false; error: string };

export async function login(email: string, password: string): Promise<AuthOk> {
  return api<AuthOk>("/api/auth/login", {
    method: "POST",
    body: { email, password },
  });
}

export async function logout(): Promise<{ ok: true }> {
  return api<{ ok: true }>("/api/auth/logout", { method: "POST" });
}

export async function me(): Promise<AuthOk> {
  return api<AuthOk>("/api/auth/me");
}
