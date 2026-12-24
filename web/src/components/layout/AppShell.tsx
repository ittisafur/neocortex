import { Outlet, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AppSidebar } from "@/components/layout/AppSidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { logout } from "@/lib/auth";
import type { User } from "@/lib/types";

export type AuthOutletContext = {
  user: User;
};

type AppShellProps = {
  user: User;
};

const demoDateOpts: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "numeric",
};

function formatLocaleDay(iso: string): string | null {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString(undefined, demoDateOpts);
}

function formatDemoEnds(user: User): string {
  const expires = (user.expires_at || "").trim();
  if (expires) {
    return formatLocaleDay(expires) ?? expires.slice(0, 10);
  }
  const created = (user.created_at || "").trim();
  if (created) {
    const d = new Date(created);
    if (!Number.isNaN(d.getTime())) {
      d.setUTCDate(d.getUTCDate() + 90);
      const formatted = formatLocaleDay(d.toISOString());
      if (formatted) return formatted;
    }
  }
  return "about 90 days from account creation";
}

export function AppShell({ user }: AppShellProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const logoutMutation = useMutation({
    mutationFn: logout,
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
      navigate("/login", { replace: true });
    },
  });

  return (
    <TooltipProvider>
      <div className="flex min-h-dvh flex-col md:flex-row">
        <AppSidebar
          user={user}
          onLogout={() => logoutMutation.mutate()}
          loggingOut={logoutMutation.isPending}
        />
        <main className="min-w-0 flex-1 overflow-x-clip">
          {user.role === "demo" ? (
            <div className="border-b border-warn/30 bg-warn/10 px-4 py-2.5 text-sm text-foreground md:px-6">
              Demo account — up to 5 new campaigns per day. Access ends{" "}
              {formatDemoEnds(user)}.
            </div>
          ) : null}
          <div className="mx-auto max-w-6xl px-4 py-6 md:px-6 md:py-8">
            <Outlet context={{ user } satisfies AuthOutletContext} />
          </div>
        </main>
      </div>
    </TooltipProvider>
  );
}
