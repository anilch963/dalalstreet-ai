import { Menu, X } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";

import { HealthBadge } from "@/components/HealthBadge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { appRoutes } from "@/routes";

const DISCLAIMER = "For educational purposes only. Not investment advice.";

export function Layout() {
  const [open, setOpen] = useState(false);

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
        <nav className="flex flex-col gap-1 px-3 py-2">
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
        <header className="bg-card flex h-14 items-center justify-between border-b px-4">
          <Button
            variant="ghost"
            size="icon"
            className="md:hidden"
            aria-label="Toggle navigation"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? <X /> : <Menu />}
          </Button>
          <div className="ml-auto">
            <HealthBadge />
          </div>
        </header>
        <main className="flex-1 p-4 md:p-6">
          <Outlet />
        </main>
        <footer className="text-muted-foreground border-t px-6 py-3 text-xs">{DISCLAIMER}</footer>
      </div>
    </div>
  );
}
