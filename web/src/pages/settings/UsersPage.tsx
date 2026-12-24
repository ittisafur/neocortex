import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useOutletContext } from "react-router-dom";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import type { AuthOutletContext } from "@/components/layout/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ListSkeleton } from "@/components/ui/skeleton";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { errMessage } from "@/features/voice/err";
import { PageHeader } from "@/features/voice/PageHeader";
import { DesktopOnly, EmptyRecord, PhoneOnly, RecordCard } from "@/features/phone/RecordCards";
import { phoneFormButton, wrapSelectTrigger, wrapText } from "@/features/phone/wrap";
import { ApiError, api } from "@/lib/api";
import type { User, UserRole } from "@/lib/types";

type UsersListResponse = { ok: boolean; users: User[] };
type CreateUserBody = {
  email: string;
  name: string;
  password: string;
  role: UserRole;
};

const ROLE_BADGE: Record<string, "outline" | "accent" | "signal" | "warn" | "default"> = {
  superadmin: "signal",
  admin: "accent",
  demo: "warn",
  operator: "outline",
};

const ROLE_LABELS: Record<string, string> = {
  operator: "Operator",
  admin: "Admin",
  demo: "Demo",
  superadmin: "Superadmin",
};

function roleBadgeVariant(role: string): "outline" | "accent" | "signal" | "warn" | "default" {
  return ROLE_BADGE[role] ?? "default";
}

function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role;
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
        <p className="text-sm text-destructive" role="alert">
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

      <Card className="reveal reveal-delay-1">
        <CardHeader>
          <CardTitle>Add a user</CardTitle>
          <CardDescription>They can sign in with the email and password you set.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onCreate} className="grid gap-4 md:grid-cols-2">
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
              <Select value={role} onValueChange={(next) => setRole(next as UserRole)}>
                <SelectTrigger id="user-role" className={wrapSelectTrigger}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="operator">Operator</SelectItem>
                  <SelectItem value="admin">Admin</SelectItem>
                  <SelectItem value="demo">Demo</SelectItem>
                  {isSuperadmin ? <SelectItem value="superadmin">Superadmin</SelectItem> : null}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-wrap items-center gap-3 md:col-span-2">
              <Button
                type="submit"
                variant="accent"
                className={phoneFormButton}
                disabled={createUser.isPending || !email.trim() || !password}
              >
                {createUser.isPending ? "Creating…" : "Create user"}
              </Button>
              {role === "demo" ? (
                <span className="text-xs text-muted-foreground">
                  Demo accounts expire in about 90 days and can start 5 campaigns a day.
                </span>
              ) : null}
            </div>
            {createUser.isError ? (
              <p className="text-sm text-destructive md:col-span-2">{errMessage(createUser.error)}</p>
            ) : null}
          </form>
        </CardContent>
      </Card>

      {forbidden ? (
        <p className="text-sm text-destructive">Forbidden. Only admins can manage users.</p>
      ) : null}
      {usersQuery.isError && !forbidden ? (
        <p className="text-sm text-destructive">{errMessage(usersQuery.error)}</p>
      ) : null}
      {deleteUser.isError ? (
        <p className="text-sm text-destructive">{errMessage(deleteUser.error)}</p>
      ) : null}

      {usersQuery.isPending ? (
        <ListSkeleton rows={6} className="reveal reveal-delay-2" />
      ) : (
        <>
          <PhoneOnly className="reveal reveal-delay-2">
            {users.length === 0 ? (
              <EmptyRecord>No users yet. Add one above.</EmptyRecord>
            ) : (
              users.map((row) => {
                const isSelf = row.id === me.id;
                const deleteButton = (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={isSelf}
                    aria-label={
                      isSelf ? "You cannot delete your own account" : `Delete ${row.email}`
                    }
                    onClick={() => setDeleteTarget(row)}
                  >
                    Delete
                  </Button>
                );
                return (
                  <RecordCard
                    key={row.id}
                    title={row.email}
                    fields={[
                      { label: "Name", value: row.name || "—" },
                      {
                        label: "Role",
                        value: (
                          <Badge variant={roleBadgeVariant(row.role)}>{roleLabel(row.role)}</Badge>
                        ),
                      },
                      {
                        label: "Expires",
                        value: row.role === "demo" ? formatDay(row.expires_at) : "—",
                      },
                      { label: "Created", value: formatDay(row.created_at) },
                    ]}
                    actions={
                      isSelf ? (
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <span className="inline-flex w-full">{deleteButton}</span>
                          </TooltipTrigger>
                          <TooltipContent>You cannot delete your own account</TooltipContent>
                        </Tooltip>
                      ) : (
                        deleteButton
                      )
                    }
                  />
                );
              })
            )}
          </PhoneOnly>
          <DesktopOnly>
            <Card className="reveal reveal-delay-2 overflow-hidden">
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
                      <TableCell colSpan={6} className="py-8 text-center text-muted-foreground">
                        No users yet. Add one above.
                      </TableCell>
                    </TableRow>
                  ) : (
                    users.map((row) => {
                      const isSelf = row.id === me.id;
                      const deleteButton = (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={isSelf}
                          aria-label={
                            isSelf
                              ? "You cannot delete your own account"
                              : `Delete ${row.email}`
                          }
                          onClick={() => setDeleteTarget(row)}
                        >
                          Delete
                        </Button>
                      );
                      return (
                        <TableRow key={row.id}>
                          <TableCell className={`font-medium text-foreground ${wrapText}`}>
                            {row.email}
                          </TableCell>
                          <TableCell className={wrapText}>{row.name || "—"}</TableCell>
                          <TableCell>
                            <Badge variant={roleBadgeVariant(row.role)}>{roleLabel(row.role)}</Badge>
                          </TableCell>
                          <TableCell className="font-mono text-xs text-muted-foreground">
                            {row.role === "demo" ? formatDay(row.expires_at) : "—"}
                          </TableCell>
                          <TableCell className="font-mono text-xs text-muted-foreground">
                            {formatDay(row.created_at)}
                          </TableCell>
                          <TableCell>
                            {isSelf ? (
                              <Tooltip>
                                <TooltipTrigger asChild>
                                  <span className="inline-flex">{deleteButton}</span>
                                </TooltipTrigger>
                                <TooltipContent>You cannot delete your own account</TooltipContent>
                              </Tooltip>
                            ) : (
                              deleteButton
                            )}
                          </TableCell>
                        </TableRow>
                      );
                    })
                  )}
                </TableBody>
              </Table>
            </Card>
          </DesktopOnly>
        </>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete user?"
        description={
          deleteTarget
            ? `Remove ${deleteTarget.email} (${roleLabel(deleteTarget.role)}). This cannot be undone.`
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
