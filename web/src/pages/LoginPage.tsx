import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api";
import { login, me } from "@/lib/auth";
import { wrapText } from "@/features/phone/wrap";

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const session = useQuery({
    queryKey: ["auth", "me"],
    queryFn: me,
    retry: false,
  });

  const loginMutation = useMutation({
    mutationFn: () => login(email.trim(), password),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
      const from =
        typeof location.state === "object" &&
        location.state !== null &&
        "from" in location.state &&
        typeof (location.state as { from: unknown }).from === "string"
          ? (location.state as { from: string }).from
          : "/";
      navigate(from, { replace: true });
    },
  });

  if (session.isSuccess && session.data.ok) {
    return <Navigate to="/" replace />;
  }

  const errorMessage = (() => {
    if (loginMutation.error instanceof ApiError) {
      if (
        loginMutation.error.status === 403 &&
        loginMutation.error.message === "demo_expired"
      ) {
        return "This demo account has expired. Contact an admin for a new invite.";
      }
      return loginMutation.error.message;
    }
    if (loginMutation.isError) return "Sign-in failed";
    return null;
  })();

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    loginMutation.mutate();
  }

  return (
    <div className="grid min-h-svh place-items-center px-4 py-10">
      <Card className="w-full max-w-md reveal">
        <CardHeader>
          <p className="text-[0.65rem] font-semibold uppercase tracking-[0.14em] text-primary">
            GTM for freelancers
          </p>
          <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
            Sign in
          </h1>
          <CardDescription className={wrapText}>Sign in to your Neocortex dashboard.</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={onSubmit}>
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {errorMessage ? (
              <p className={`text-sm text-destructive ${wrapText}`} role="alert">
                {errorMessage}
              </p>
            ) : null}
            <Button
              type="submit"
              variant="accent"
              className="w-full"
              disabled={loginMutation.isPending}
            >
              {loginMutation.isPending ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
