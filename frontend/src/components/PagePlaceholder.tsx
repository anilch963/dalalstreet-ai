import type { ReactNode } from "react";

import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

interface Props {
  title: string;
  description: string;
  phase: number;
  children?: ReactNode;
}

export function PagePlaceholder({ title, description, phase, children }: Props) {
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="text-muted-foreground mt-1 text-sm">{description}</p>
      </div>
      {children}
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle className="text-base">Coming in Phase {phase}</CardTitle>
          <CardDescription>This page is a placeholder in Phase 0.</CardDescription>
        </CardHeader>
      </Card>
    </div>
  );
}
