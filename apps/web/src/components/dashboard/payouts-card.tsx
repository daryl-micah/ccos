"use client";

import * as React from "react";
import { Download } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { PendingPayouts } from "@/lib/types";
import { formatInr, fyOf, fyOptions } from "@/lib/payments";
import { formatDate } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

/** Pending payouts (respects the owner filter) + accountant CSV export by FY. */
export function PayoutsCard({ owner }: { owner?: string }) {
  const [data, setData] = React.useState<PendingPayouts | null>(null);
  const [fy, setFy] = React.useState(fyOf());
  const [exporting, setExporting] = React.useState(false);
  const [exportError, setExportError] = React.useState<string | null>(null);

  React.useEffect(() => {
    api.analytics
      .pendingPayouts(owner)
      .then(setData)
      .catch(() => setData(null));
  }, [owner]);

  async function exportCsv() {
    setExporting(true);
    setExportError(null);
    try {
      await api.reports.downloadPaymentsCsv(fy);
    } catch (err) {
      setExportError(
        err instanceof ApiError && err.status === 403
          ? "Only organization admins can export payments."
          : "Could not export payments.",
      );
    } finally {
      setExporting(false);
    }
  }

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>Pending payouts</CardTitle>
        <div className="flex items-center gap-2">
          <Select value={fy} onValueChange={setFy}>
            <SelectTrigger className="w-32" aria-label="Financial year">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {fyOptions().map((f) => (
                <SelectItem key={f} value={f}>
                  FY {f}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button size="sm" variant="outline" onClick={exportCsv} disabled={exporting}>
            <Download /> Export payments (CSV)
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        {data ? (
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
            <span className="text-2xl font-semibold tracking-tight">
              {formatInr(data.amount)}
            </span>
            <span className="text-sm text-muted-foreground">
              {data.creators} creator{data.creators === 1 ? "" : "s"}
            </span>
            {data.oldest_due_date ? (
              <span className="text-sm text-muted-foreground">
                Oldest due {formatDate(data.oldest_due_date)}
              </span>
            ) : null}
            {data.overdue > 0 ? (
              <Badge variant="destructive">{data.overdue} overdue</Badge>
            ) : null}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">—</p>
        )}
        {exportError ? (
          <p className="text-sm text-destructive">{exportError}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}
