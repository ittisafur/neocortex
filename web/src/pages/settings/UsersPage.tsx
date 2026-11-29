import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useOutletContext } from "react-router-dom";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import type { AuthOutletContext } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ListSkeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/voice/PageHeader";
import { ApiError, api } from "@/lib/api";
import type { User, UserRole } from "@/lib/types";

type UsersListResponse = { ok: boolean; users: User[] };
type CreateUserBody = {
  email: string;
  name: string;
  password: string;
  role: UserRole;
};

const selectClass =
  "flex h-10 w-full border border-line bg-panel px-3 py-2 text-sm text-ink outline-none transition focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/20";

const ROLE_BADGE: Record<string, "outline" | "accent" | "signal" | "warn" | "default"> = {
  superadmin: "signal",
  admin: "accent",
  demo: "warn",
  operator: "outline",
};

function roleBadgeVariant(role: string): "outline" | "accent" | "signal" | "warn" | "default" {
  return ROLE_BADGE[role] ?? "default";
}

function formatDay(iso?: string): string {
  const raw = (iso || "").trim();
  if (!raw) return "—";
  const d = new Date(raw);
  if (!Number.isNaN(d.getTime())) return d.toISOString().slice(0, 10);
  return raw.slice(0, 10) || "—";
}

export function UsersPage() {
  const { user: me } = useOutletContext<AuthOutletContext>();
  const qc = useQueryClient();
  const isSuperadmin = me.role === "superadmin";
  const canManage = me.role === "admin" || isSuperadmin;

  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("operator");
  const [deleteTarget, setDeleteTarget] = useState<User | null>(null);

  const usersQuery = useQuery({
    queryKey: ["auth", "users"],
    queryFn: async () => {
      const res = await api.get<UsersListResponse>("/api/auth/users");
      return res.users ?? [];
    },
    enabled: canManage,
  });

  const createUser = useMutation({
    mutationFn: (body: CreateUserBody) =>
      api.post<{ ok: boolean; user: User }>("/api/auth/users", body),
    onSuccess: () => {
      setEmail("");
      setName("");
      setPassword("");
      setRole("operator");
      void qc.invalidateQueries({ queryKey: ["auth", "users"] });
    },
  });

  const deleteUser = useMutation({
    mutationFn: (id: string) =>
      api<{ ok: boolean }>(`/api/auth/users/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setDeleteTarget(null);
      void qc.invalidateQueries({ queryKey: ["auth", "users"] });
    },
  });

  function onCreate(event: FormEvent) {
    event.preventDefault();
    createUser.mutate({
      email: email.trim(),
      name: name.trim(),
      password,
      role,
    });
  }

  if (!canManage) {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Settings"
          title="Users"
          description="Admin access required to manage workspace users."
        />
        <p className="text-sm text-danger" role="alert">
          Forbidden. Only admins can manage users.
        </p>
      </div>
    );
  }

  const users = usersQuery.data ?? [];
  const forbidden =
    usersQuery.error instanceof ApiError && usersQuery.error.status === 403;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Settings"
        title="Users"
        description="Create operators, admins, and time-boxed demo accounts."
      />

      <form
        onSubmit={onCreate}
        className="reveal reveal-delay-1 grid gap-4 border border-line bg-panel p-5 md:grid-cols-2"
      >
        <div className="space-y-1.5">
          <Label htmlFor="user-email">Email</Label>
          <Input
            id="user-email"
            type="email"
            autoComplete="off"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="user-name">Name</Label>
          <Input
            id="user-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="user-password">Password</Label>
          <Input
            id="user-password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="user-role">Role</Label>
          <select
            id="user-role"
            className={selectClass}
            value={role}
            onChange={(e) => setRole(e.target.value as UserRole)}
          >
            <option value="operator">operator</option>
            <option value="admin">admin</option>
            <option value="demo">demo</option>
            {isSuperadmin ? <option value="superadmin">superadmin</option> : null}
          </select>
        </div>
        <div className="flex flex-wrap items-center gap-3 md:col-span-2">
          <Button
            type="submit"
            variant="accent"
            disabled={createUser.isPending || !email.trim() || !password}
          >
            {createUser.isPending ? "Creating…" : "Create user"}
          </Button>
          {role === "demo" ? (
            <span className="text-xs text-ink/50">
              Demo accounts expire in ~90 days and are limited to 5 campaigns/day.
            </span>
          ) : null}
        </div>
        {createUser.isError ? (
          <p className="text-sm text-danger md:col-span-2">{errMessage(createUser.error)}</p>
        ) : null}
      </form>

      {forbidden ? (
        <p className="text-sm text-danger">Forbidden. Only admins can manage users.</p>
      ) : null}
      {usersQuery.isError && !forbidden ? (
        <p className="text-sm text-danger">{errMessage(usersQuery.error)}</p>
      ) : null}
      {deleteUser.isError ? (
        <p className="text-sm text-danger">{errMessage(deleteUser.error)}</p>
      ) : null}

      {usersQuery.isPending ? (
        <ListSkeleton rows={6} className="reveal reveal-delay-2" />
      ) : (
        <div className="reveal reveal-delay-2 overflow-hidden border border-line bg-panel">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Name</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Expires</TableHead>
                <TableHead>Created</TableHead>
                <TableHead className="w-[1%]">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {users.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="py-8 text-center text-ink/50">
                    No users yet.
                  </TableCell>
                </TableRow>
              ) : (
                users.map((row) => {
                  const isSelf = row.id === me.id;
                  return (
                    <TableRow key={row.id}>
                      <TableCell className="font-medium text-ink">{row.email}</TableCell>
                      <TableCell>{row.name || "—"}</TableCell>
                      <TableCell>
                        <Badge variant={roleBadgeVariant(row.role)}>{row.role}</Badge>
                      </TableCell>
                      <TableCell className="font-mono text-xs text-ink/60">
                        {row.role === "demo" ? formatDay(row.expires_at) : "—"}
                      </TableCell>
                      <TableCell className="font-mono text-xs text-ink/60">
                        {formatDay(row.created_at)}
                      </TableCell>
                      <TableCell>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={isSelf}
                          title={isSelf ? "You cannot delete your own account" : "Delete user"}
                          onClick={() => setDeleteTarget(row)}
                        >
                          Delete
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })
              )}
            </TableBody>
          </Table>
        </div>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete user?"
        description={
          deleteTarget
            ? `Remove ${deleteTarget.email} (${deleteTarget.role}). This cannot be undone.`
            : ""
        }
        confirmLabel="Delete"
        loading={deleteUser.isPending}
        onConfirm={() => {
          if (deleteTarget) deleteUser.mutate(deleteTarget.id);
        }}
      />
    </div>
  );
}
