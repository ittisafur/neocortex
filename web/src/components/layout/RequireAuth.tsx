import { Navigate, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";
import { me } from "@/lib/auth";
import { AppShell } from "@/components/layout/AppShell";

export function RequireAuth() {
  const location = useLocation();
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["auth", "me"],
    queryFn: me,
    retry: false,
    staleTime: 60_000,
  });

  if (isLoading) {
    return (
      <div className="grid min-h-svh place-items-center px-4 text-center">
        <div>
          <h1 className="font-display text-xl font-semibold text-foreground">Checking session</h1>
          <p className="mt-2 text-sm text-muted-foreground">One moment while we confirm you are signed in.</p>
        </div>
      </div>
    );
  }

  if (isError || !data?.ok) {
    const status = error instanceof ApiError ? error.status : 401;
    const code = error instanceof ApiError ? error.message : "";
    if (status === 401 || (status === 403 && code === "demo_expired")) {
      return <Navigate to="/login" replace state={{ from: location.pathname }} />;
    }
    return (
      <div className="grid min-h-svh place-items-center px-4 text-center">
        <div>
          <h1 className="font-display text-xl font-semibold text-foreground">Could not verify session</h1>
          <p className="mt-2 text-sm text-destructive">Refresh or sign in again.</p>
        </div>
      </div>
    );
  }

  return <AppShell user={data.user} />;
}
