import { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { LayoutDashboard, LogOut, Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { navGroups } from "@/components/layout/nav";
import { cn } from "@/lib/utils";
import type { User } from "@/lib/types";

type AppSidebarProps = {
  user: User | null;
  onLogout: () => void;
  loggingOut?: boolean;
};

function canManageUsers(role: string | undefined): boolean {
  return role === "admin" || role === "superadmin";
}

function isNavActive(pathname: string, href: string, match: "exact" | "prefix" = "exact"): boolean {
  if (pathname === href) return true;
  if (match === "prefix") return pathname.startsWith(`${href}/`);
  return false;
}

function Brand() {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <div className="flex size-8 items-center justify-center bg-primary text-xs font-bold text-primary-foreground">
        N
      </div>
      <div className="min-w-0 leading-tight">
        <p className="font-display truncate text-sm font-semibold tracking-tight text-foreground">
          Neocortex
        </p>
        <p className="truncate text-[0.65rem] uppercase tracking-[0.12em] text-muted-foreground">
          GTM for freelancers
        </p>
      </div>
    </div>
  );
}

function NavBody({
  user,
  onLogout,
  loggingOut,
  onNavigate,
}: {
  user: User | null;
  onLogout: () => void;
  loggingOut?: boolean;
  onNavigate?: () => void;
}) {
  const { pathname } = useLocation();

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <nav
        id={onNavigate ? "app-nav" : "app-nav-desktop"}
        className="min-h-0 flex-1 overflow-y-auto px-2 py-3"
        aria-label="Main"
      >
        <NavLink
          to="/"
          end
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "mb-3 flex items-center max-md:min-h-11 gap-2 px-2.5 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary",
              isActive && "bg-primary/10 text-primary",
            )
          }
        >
          <LayoutDashboard className="size-4 shrink-0" />
          Home
        </NavLink>

        {navGroups.map((group) => {
          const items = group.items.filter(
            (item) => item.href !== "/settings/users" || canManageUsers(user?.role),
          );
          if (items.length === 0) return null;
          return (
            <div key={group.title} className="mb-4">
              <p className="mb-1.5 px-2.5 text-[0.65rem] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
                {group.title}
              </p>
              <ul className="space-y-0.5">
                {items.map((item) => {
                  const Icon = item.icon;
                  const active = isNavActive(pathname, item.href, item.match);
                  return (
                    <li key={item.href}>
                      <NavLink
                        to={item.href}
                        end={item.match !== "prefix"}
                        onClick={onNavigate}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "flex items-center gap-2 px-2.5 py-1.5 max-md:min-h-11 text-sm text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary",
                          active && "bg-primary/10 font-medium text-primary",
                        )}
                      >
                        <Icon className="size-4 shrink-0 opacity-80" />
                        {item.title}
                      </NavLink>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </nav>

      <div className="shrink-0 border-t border-border p-3">
        {user ? (
          <div className="mb-2 px-1">
            <p className="truncate text-sm font-medium text-foreground">{user.name || user.email}</p>
            <p className="truncate text-xs text-muted-foreground">{user.email}</p>
          </div>
        ) : null}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="w-full justify-start"
          onClick={onLogout}
          disabled={loggingOut}
        >
          <LogOut className="size-4" />
          Sign out
        </Button>
      </div>
    </div>
  );
}

export function AppSidebar({ user, onLogout, loggingOut }: AppSidebarProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <>
      <div className="flex items-center justify-between gap-2.5 border-b border-border bg-card px-4 py-3 md:hidden">
        <Brand />
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger asChild>
            <Button type="button" variant="outline" size="sm" aria-controls="app-nav">
              <Menu className="size-4" />
              Menu
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="flex h-dvh w-72 max-w-[85vw] flex-col gap-0 overflow-hidden p-0">
            <SheetHeader className="shrink-0 border-b border-border">
              <SheetTitle>Menu</SheetTitle>
              <SheetDescription>Go to a section of Neocortex.</SheetDescription>
            </SheetHeader>
            <NavBody
              user={user}
              onLogout={onLogout}
              loggingOut={loggingOut}
              onNavigate={() => setMenuOpen(false)}
            />
          </SheetContent>
        </Sheet>
      </div>

      <aside className="hidden h-dvh min-h-0 w-60 shrink-0 flex-col overflow-hidden border-r border-border bg-card md:flex">
        <div className="flex shrink-0 items-center gap-2.5 px-4 py-5">
          <Brand />
        </div>
        <Separator />
        <NavBody user={user} onLogout={onLogout} loggingOut={loggingOut} />
      </aside>
    </>
  );
}
