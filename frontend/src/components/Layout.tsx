import { LogIn, LogOut, Menu, Monitor, Moon, Sun, X } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { ErrorBoundary } from "@/components/ErrorBoundary";
import { HealthBadge } from "@/components/HealthBadge";
import { Button } from "@/components/ui/button";
import { useAlertsSocket } from "@/hooks/useAlertsSocket";
import { useAuth } from "@/lib/auth";
import { useTheme, type ThemeChoice } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { appRoutes } from "@/routes";

const DISCLAIMER = "For educational purposes only. Not investment advice.";
const NEXT: Record<ThemeChoice, ThemeChoice> = { system: "light", light: "dark", dark: "system" };

function ThemeToggle() {
  const { choice, setChoice } = useTheme();
  const Icon = choice === "dark" ? Moon : choice === "light" ? Sun : Monitor;
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={`Theme: ${choice} (click to change)`}
      title={`Theme: ${choice}`}
      onClick={() => setChoice(NEXT[choice])}
    >
      <Icon />
    </Button>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  if (!user) {
    return (
      <Button asChild variant="outline" size="sm">
        <Link to="/login">
          <LogIn /> Log in
        </Link>
      </Button>
    );
  }
  return (
    <div className="flex items-center gap-2">
      <span className="text-muted-foreground hidden max-w-40 truncate text-sm sm:inline">
        {user.full_name || user.email}
      </span>
      <Button variant="ghost" size="icon" aria-label="Log out" title="Log out" onClick={logout}>
        <LogOut />
      </Button>
    </div>
  );
}

export function Layout() {
  const [open, setOpen] = useState(false);
  const { token } = useAuth();
  const location = useLocation();
  useAlertsSocket(token);

  return (
    <div className="flex min-h-screen">
      <aside
        className={cn(
          "bg-sidebar text-sidebar-foreground fixed inset-y-0 left-0 z-40 w-60 -translate-x-full transition-transform md:static md:translate-x-0",
          open && "translate-x-0",
        )}
      >
        <div className="flex h-14 items-center gap-2 px-5 text-lg font-semibold">
          <img src="/favicon.svg" alt="" className="size-6" />
          DalalStreet AI
        </div>
        <nav className="flex flex-col gap-1 px-3 py-2" aria-label="Main">
          {appRoutes.map(({ navPath, label, icon: Icon }) => (
            <NavLink
              key={navPath}
              to={navPath}
              end={navPath === "/"}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors hover:bg-sidebar-accent",
                  isActive && "bg-sidebar-accent font-medium text-white",
                )
              }
            >
              <Icon className="size-4" />
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>

      {open && (
        <div className="fixed inset-0 z-30 bg-black/40 md:hidden" onClick={() => setOpen(false)} />
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="bg-card sticky top-0 z-20 flex h-14 items-center gap-2 border-b px-3 sm:px-4">
          <Button
            variant="ghost"
            size="icon"
            className="md:hidden"
            aria-label="Toggle navigation"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? <X /> : <Menu />}
          </Button>
          <div className="ml-auto flex items-center gap-1 sm:gap-2">
            <div className="hidden sm:block">
              <HealthBadge />
            </div>
            <ThemeToggle />
            <UserMenu />
          </div>
        </header>
        <main className="min-w-0 flex-1 p-3 sm:p-4 md:p-6">
          <ErrorBoundary resetKey={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
        <footer className="text-muted-foreground border-t px-6 py-3 text-xs">{DISCLAIMER}</footer>
      </div>
    </div>
  );
}
