import { Badge } from "@/components/ui/badge";
import { useHealth } from "@/hooks/useHealth";

export function HealthBadge() {
  const { data, isPending, isError } = useHealth();

  if (isPending) return <Badge variant="secondary">API: checking…</Badge>;
  if (isError) return <Badge variant="destructive">API: unreachable</Badge>;

  return (
    <div className="flex items-center gap-2">
      <Badge variant={data.market_open ? "success" : "secondary"}>
        Market {data.market_open ? "open" : "closed"}
      </Badge>
      <Badge variant={data.status === "ok" ? "success" : "destructive"}>API: {data.status}</Badge>
    </div>
  );
}
