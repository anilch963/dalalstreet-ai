import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function SymbolSearch({
  onSelect,
  placeholder = "Search NSE stock (e.g. TCS, Infosys)",
  className,
}: {
  onSelect: (symbol: string) => void;
  placeholder?: string;
  className?: string;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const dq = useDebounced(q.trim());
  const { data, isFetching } = useQuery({
    queryKey: ["symbols", dq],
    queryFn: () => api.searchSymbols(dq),
    enabled: dq.length > 0,
    staleTime: 5 * 60_000,
  });

  const pick = (symbol: string) => {
    onSelect(symbol);
    setQ("");
    setOpen(false);
  };

  return (
    <div className={cn("relative", className)}>
      <div className="bg-card flex items-center gap-2 rounded-md border px-3">
        <Search className="text-muted-foreground size-4" />
        <input
          className="h-9 w-full bg-transparent text-sm outline-none"
          value={q}
          placeholder={placeholder}
          aria-label="Search symbol"
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              const first = data?.[0]?.symbol ?? q.trim().toUpperCase();
              if (first) pick(first);
            }
            if (e.key === "Escape") setOpen(false);
          }}
        />
      </div>
      {open && dq && (
        <ul className="bg-card absolute z-20 mt-1 w-full overflow-hidden rounded-md border shadow-md">
          {isFetching && !data && (
            <li className="text-muted-foreground px-3 py-2 text-sm">Searching…</li>
          )}
          {data?.length === 0 && (
            <li className="text-muted-foreground px-3 py-2 text-sm">No matches</li>
          )}
          {data?.map((m) => (
            <li key={m.symbol}>
              <button
                className="hover:bg-accent flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm"
                onClick={() => pick(m.symbol)}
              >
                <span className="font-medium">{m.symbol}</span>
                <span className="text-muted-foreground truncate text-xs">{m.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
