import { useOutletContext } from "react-router-dom";
import type { AuthOutletContext } from "@/components/layout/AppShell";
import { isDemoRole } from "@/lib/demo";
import type { User } from "@/lib/types";

/** Desk user from the authenticated shell outlet. */
export function useCurrentUser(): User {
  return useOutletContext<AuthOutletContext>().user;
}

export function useIsDemo(): boolean {
  return isDemoRole(useCurrentUser().role);
}
