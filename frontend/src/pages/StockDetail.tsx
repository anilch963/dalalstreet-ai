import { useParams } from "react-router-dom";

import { PagePlaceholder } from "@/components/PagePlaceholder";

export default function StockDetail() {
  const { symbol } = useParams<{ symbol?: string }>();
  return (
    <PagePlaceholder
      title={symbol ? `Stock Detail · ${symbol.toUpperCase()}` : "Stock Detail"}
      description="Price chart with EMA overlays, AI report and Filings Q&A."
      phase={2}
    />
  );
}
