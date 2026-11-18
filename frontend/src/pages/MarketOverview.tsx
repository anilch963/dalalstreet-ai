import { useHealth } from "@/hooks/useHealth";
import { PagePlaceholder } from "@/components/PagePlaceholder";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function SystemStatus() {
  const { data, isPending, isError, error } = useHealth();

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">System status</CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        {isPending && <p className="text-muted-foreground">Checking API…</p>}
        {isError && <p className="text-loss">Cannot reach the API: {error.message}</p>}
        {data && (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
            <div>
              <dt className="text-muted-foreground">API</dt>
              <dd>
                {data.app} v{data.version} ({data.environment})
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Time (IST)</dt>
              <dd>
                {new Date(data.time_ist).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}
              </dd>
            </div>
            {Object.entries(data.checks).map(([name, status]) => (
              <div key={name}>
                <dt className="text-muted-foreground capitalize">{name}</dt>
                <dd>
                  <Badge variant={status === "ok" ? "success" : "destructive"}>{status}</Badge>
                </dd>
              </div>
            ))}
          </dl>
        )}
      </CardContent>
    </Card>
  );
}

export default function MarketOverview() {
  return (
    <PagePlaceholder
      title="Market Overview"
      description="NIFTY 50, SENSEX, BANK NIFTY, breadth and global cues."
      phase={3}
    >
      <SystemStatus />
    </PagePlaceholder>
  );
}
