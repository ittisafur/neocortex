import { useState } from "react";
import { NavLink } from "react-router-dom";
import { LayoutDashboard, LogOut, Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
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

export function AppSidebar({ user, onLogout, loggingOut }: AppSidebarProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-line bg-panel md:h-svh md:w-60 md:border-b-0 md:border-r">
      <div className="flex items-center justify-between gap-2.5 px-4 py-4 md:py-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <div className="flex size-8 items-center justify-center bg-accent text-xs font-bold text-white">
            N
          </div>
          <div className="min-w-0 leading-tight">
            <p className="font-display truncate text-sm font-semibold tracking-tight text-ink">
              Neocortex
            </p>
            <p className="truncate text-[0.65rem] uppercase tracking-[0.12em] text-ink/55">
              GTM for freelancers
            </p>
          </div>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="md:hidden"
          aria-expanded={menuOpen}
          aria-controls="app-nav"
          onClick={() => setMenuOpen((open) => !open)}
        >
          <Menu className="size-4" />
          Menu
        </Button>
      </div>

      <div className={cn("md:flex md:min-h-0 md:flex-1 md:flex-col", menuOpen ? "flex flex-col" : "hidden")}>
      <Separator />

      <nav id="app-nav" className="flex-1 overflow-y-auto px-2 py-3">
        <NavLink
          to="/"
          end
          onClick={() => setMenuOpen(false)}
          className={({ isActive }) =>
            cn(
              "mb-3 flex items-center gap-2 rounded-sm px-2.5 py-2 text-sm font-medium text-ink/70 transition-colors hover:bg-accent/8 hover:text-accent",
              isActive && "bg-accent/10 text-accent",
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
              <p className="mb-1.5 px-2.5 text-[0.65rem] font-semibold uppercase tracking-[0.1em] text-ink/50">
                {group.title}
              </p>
              <ul className="space-y-0.5">
                {items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <li key={item.href}>
                      <NavLink
                        to={item.href}
                        onClick={() => setMenuOpen(false)}
                        className={({ isActive }) =>
                          cn(
                            "flex items-center gap-2 rounded-sm px-2.5 py-1.5 text-sm text-ink/70 transition-colors hover:bg-accent/8 hover:text-accent",
                            isActive && "bg-accent/10 font-medium text-accent",
                          )
                        }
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

      <div className="border-t border-line p-3">
        {user ? (
          <div className="mb-2 px-1">
            <p className="truncate text-sm font-medium text-ink">{user.name || user.email}</p>
            <p className="truncate text-xs text-ink/55">{user.email}</p>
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
    </aside>
  );
}
