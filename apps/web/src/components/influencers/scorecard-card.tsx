"use client";

import * as React from "react";
import Link from "next/link";
import { Download } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { CreatorScorecard, RebookVerdict } from "@/lib/types";
import { ciStatusVariant, titleCase } from "@/lib/status";
import { formatCurrency, formatDate, formatNumber } from "@/lib/utils";
import { StatCard } from "@/components/dashboard/stat-card";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

const REBOOK: Record<
  RebookVerdict,
  { label: string; variant: BadgeProps["variant"] }
> = {
  yes: { label: "Rebook", variant: "success" },
  maybe: { label: "Maybe rebook", variant: "warning" },
  no: { label: "Don't rebook", variant: "destructive" },
  insufficient_data: { label: "Not enough data", variant: "muted" },
};

function roas(v: number | null): string {
  return v === null ? "—" : `${v.toFixed(2)}×`;
}
function rate(v: number | null): string {
  return v === null ? "—" : `${v.toFixed(2)}%`;
}

export function ScorecardCard({ influencerId }: { influencerId: string }) {
  const [card, setCard] = React.useState<CreatorScorecard | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    api.analytics
      .scorecard(influencerId)
      .then(setCard)
      .catch((err) =>
        setError(
          err instanceof ApiError
            ? `Could not load scorecard (${err.message}).`
            : "Could not load scorecard.",
        ),
      );
  }, [influencerId]);

  const verdict = card ? REBOOK[card.rebook] : null;

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <div className="flex items-center gap-3">
          <CardTitle>Scorecard</CardTitle>
          {verdict ? <Badge variant={verdict.variant}>{verdict.label}</Badge> : null}
        </div>
        <a href={api.reports.exportCreatorScorecardUrl(influencerId)}>
          <Button size="sm" variant="outline">
            <Download /> Export
          </Button>
        </a>
      </CardHeader>
      <CardContent className="space-y-6">
        {error ? (
          <p className="text-sm text-destructive">{error}</p>
        ) : !card ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : (
          <>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
              {card.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>

            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <StatCard
                label="Campaigns"
                value={card.campaigns}
                hint={
                  card.last_collaborated
                    ? `Last ${formatDate(card.last_collaborated)}`
                    : undefined
                }
              />
              <StatCard
                label="Spend"
                value={card.spend}
                format={formatCurrency}
                hint={`Revenue ${formatCurrency(card.revenue)}`}
              />
              <StatCard
                label="ROAS"
                value={roas(card.roas)}
                hint={`Org median ${roas(card.org.median_roas)}`}
              />
              <StatCard
                label="Engagement rate"
                value={rate(card.avg_engagement_rate)}
                hint={`Org median ${rate(card.org.median_engagement_rate)} · reach ${rate(card.avg_engagement_rate_reach)}`}
              />
              <StatCard
                label="Views"
                value={card.views}
                format={formatNumber}
                hint={`CPV ${card.cpv === null ? "—" : formatCurrency(card.cpv)}`}
              />
              <StatCard
                label="On time"
                value={
                  card.on_time_rate === null
                    ? "—"
                    : `${Math.round(card.on_time_rate * 100)}%`
                }
                hint={`${card.posts_delivered} of ${card.posts_committed} posts delivered`}
              />
            </div>

            {card.per_campaign.length > 0 ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Campaign</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Spend</TableHead>
                    <TableHead>ROAS</TableHead>
                    <TableHead>ER</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {card.per_campaign.map((c) => (
                    <TableRow key={c.campaign_id}>
                      <TableCell className="font-medium">
                        <Link
                          href={`/campaigns/${c.campaign_id}`}
                          className="hover:underline"
                        >
                          {c.name}
                        </Link>
                      </TableCell>
                      <TableCell>
                        <Badge variant={ciStatusVariant(c.status)}>
                          {titleCase(c.status)}
                        </Badge>
                      </TableCell>
                      <TableCell>{formatCurrency(c.spend)}</TableCell>
                      <TableCell>{roas(c.roas)}</TableCell>
                      <TableCell>{rate(c.engagement_rate)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}
