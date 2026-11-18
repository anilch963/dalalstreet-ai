import { useEffect } from "react";
import { toast } from "sonner";

import { API_BASE_URL } from "@/lib/api";

interface AlertMessage {
  type: "ready" | "ping" | "alert" | "error";
  message?: string;
  symbol?: string | null;
  triggered_at?: string;
}

/** Live alert hits over WebSocket (JWT in the query string); reconnects with backoff. */
export function useAlertsSocket(token: string | null) {
  useEffect(() => {
    if (!token) return;
    const wsBase = API_BASE_URL.replace(/^http/, "ws");
    let ws: WebSocket | null = null;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(`${wsBase}/ws/alerts?token=${encodeURIComponent(token)}`);
      ws.onopen = () => {
        retry = 0;
      };
      ws.onmessage = (ev) => {
        let msg: AlertMessage;
        try {
          msg = JSON.parse(ev.data as string) as AlertMessage;
        } catch {
          return;
        }
        if (msg.type === "alert") {
          toast(msg.symbol ? `Alert · ${msg.symbol}` : "Alert", {
            description: msg.message,
            duration: 10_000,
          });
        }
      };
      ws.onclose = (ev) => {
        if (closed || ev.code === 4401) return; // invalid token: don't hammer the server
        retry += 1;
        timer = setTimeout(connect, Math.min(30_000, 1000 * 2 ** retry));
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [token]);
}
