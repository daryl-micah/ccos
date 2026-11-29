"use client";

import * as React from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { CiPaymentStatus } from "@/lib/types";
import { formatInr, PAYMENT_STATUS_VARIANT } from "@/lib/payments";
import { titleCase } from "@/lib/status";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

/** Per-creator agreed / paid / pending for a campaign, with totals (derived server-side). */
export function PaymentsSection({ campaignId }: { campaignId: string }) {
  const [rows, setRows] = React.useState<CiPaymentStatus[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    api.payments
      .ciStatus({ campaign_id: campaignId })
      .then(setRows)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Could not load payments."),
      );
  }, [campaignId]);

  // Display-only totals; amounts stay exact strings per row.
  const total = (k: "agreed" | "paid" | "scheduled" | "unplanned") =>
    (rows ?? []).reduce((s, r) => s + Number(r[k] ?? 0), 0);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Payments</CardTitle>
      </CardHeader>
      <CardContent>
        {error ? (
          <p className="text-sm text-destructive">{error}</p>
        ) : !rows ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No creators yet.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Creator</TableHead>
                <TableHead className="text-right">Agreed</TableHead>
                <TableHead className="text-right">Paid</TableHead>
                <TableHead className="text-right">Scheduled</TableHead>
                <TableHead className="text-right">Not scheduled</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => (
                <TableRow key={r.campaign_influencer_id}>
                  <TableCell className="font-medium">
                    <Link
                      href={`/campaigns/${campaignId}/creators/${r.campaign_influencer_id}`}
                      className="hover:underline"
                    >
                      {r.influencer_name}
                    </Link>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.agreed)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.paid)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.scheduled)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.unplanned)}
                  </TableCell>
                  <TableCell>
                    <Badge variant={PAYMENT_STATUS_VARIANT[r.status]}>
                      {titleCase(r.status)}
                    </Badge>
                  </TableCell>
                </TableRow>
              ))}
              <TableRow className="font-semibold">
                <TableCell>Total</TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatInr(total("agreed"))}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatInr(total("paid"))}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatInr(total("scheduled"))}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatInr(total("unplanned"))}
                </TableCell>
                <TableCell></TableCell>
              </TableRow>
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
