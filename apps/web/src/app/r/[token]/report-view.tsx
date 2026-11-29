"use client";

import * as React from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { PublicReport, PublicReportMeta } from "@/lib/types";
import { titleCase } from "@/lib/status";
import { formatDate, formatNumber } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

type State =
  | { kind: "loading" }
  | { kind: "not-found" }
  | { kind: "pin"; error?: string }
  | { kind: "locked"; retryAfter: number }
  | { kind: "error" }
  | { kind: "report"; report: PublicReport };

// Order and labels for KPI cards / metric columns; only present ones render.
const METRICS: [string, string][] = [
  ["views", "Views"],
  ["reach", "Reach"],
  ["impressions", "Impressions"],
  ["likes", "Likes"],
  ["comments", "Comments"],
  ["shares", "Shares"],
  ["saves", "Saves"],
  ["engagement_rate", "ER"],
  ["engagement_rate_reach", "ER (reach)"],
  ["cpv", "CPV"],
  ["cpm", "CPM"],
];

function fmt(name: string, value: number | undefined): string {
  if (value === undefined) return "—";
  if (name.startsWith("engagement_rate")) return `${value.toFixed(2)}%`;
  if (name === "cpv" || name === "cpm") return value.toFixed(2);
  return formatNumber(value);
}

export function ReportView({ token }: { token: string }) {
  const [meta, setMeta] = React.useState<PublicReportMeta | null>(null);
  const [state, setState] = React.useState<State>({ kind: "loading" });
  const [pin, setPin] = React.useState("");

  const load = React.useCallback(
    async (withPin?: string) => {
      try {
        const res = await api.publicReports.report(token, withPin);
        if (res.ok) setState({ kind: "report", report: await res.json() });
        else if (res.status === 404) setState({ kind: "not-found" });
        else if (res.status === 401)
          setState({ kind: "pin", error: withPin ? "Incorrect PIN." : undefined });
        else if (res.status === 429)
          setState({
            kind: "locked",
            retryAfter: Number(res.headers.get("retry-after") ?? 60),
          });
        else setState({ kind: "error" });
      } catch {
        setState({ kind: "error" });
      }
    },
    [token],
  );

  React.useEffect(() => {
    (async () => {
      try {
        const res = await api.publicReports.meta(token);
        if (res.status === 404) return setState({ kind: "not-found" });
        if (!res.ok) return setState({ kind: "error" });
        const m: PublicReportMeta = await res.json();
        setMeta(m);
        if (m.requires_pin) setState({ kind: "pin" });
        else await load();
      } catch {
        setState({ kind: "error" });
      }
    })();
  }, [token, load]);

  const agencyName =
    (state.kind === "report" ? state.report.agency_name : meta?.agency_name) ?? null;
  const logo =
    (state.kind === "report" ? state.report.agency_logo_url : meta?.agency_logo_url) ?? null;

  return (
    <div className="mx-auto flex min-h-screen max-w-5xl flex-col px-4 py-8 sm:px-6">
      <header className="mb-8 flex items-center gap-3">
        {logo ? (
          // Plain img: Clerk-hosted logo, no next/image remote config needed.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logo} alt="" className="size-10 rounded-md object-cover" />
        ) : null}
        <span className="text-lg font-semibold text-foreground">
          {agencyName ?? "Campaign report"}
        </span>
      </header>

      <main className="flex-1">
        {state.kind === "loading" ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : null}
        {state.kind === "not-found" ? (
          <Message title="Link not available">
            This report link is invalid, expired or has been revoked. Ask the
            agency for a new one.
          </Message>
        ) : null}
        {state.kind === "error" ? (
          <Message title="Something went wrong">
            The report could not be loaded. Please try again shortly.
          </Message>
        ) : null}
        {state.kind === "locked" ? (
          <Message title="Too many attempts">
            Try again in about {Math.ceil(state.retryAfter / 60)} minute
            {state.retryAfter > 60 ? "s" : ""}.
          </Message>
        ) : null}
        {state.kind === "pin" ? (
          <form
            className="mx-auto max-w-xs space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              void load(pin);
            }}
          >
            <Label htmlFor="report-pin">Enter the PIN to view this report</Label>
            <Input
              id="report-pin"
              inputMode="numeric"
              autoComplete="off"
              maxLength={8}
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
              autoFocus
            />
            {state.error ? (
              <p className="text-sm text-destructive">{state.error}</p>
            ) : null}
            <Button type="submit" disabled={pin.length < 4}>
              View report
            </Button>
          </form>
        ) : null}
        {state.kind === "report" ? <Report report={state.report} /> : null}
      </main>

      <footer className="mt-12 text-center text-xs text-muted-foreground">
        <Link href="/" className="hover:underline">
          Made with CCOS
        </Link>
      </footer>
    </div>
  );
}

function Message({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-md text-center">
      <h1 className="text-xl font-semibold text-foreground">{title}</h1>
      <p className="mt-2 text-sm text-muted-foreground">{children}</p>
    </div>
  );
}

function Report({ report }: { report: PublicReport }) {
  const { campaign, totals, creators, posts } = report;
  const kpis = METRICS.filter(([n]) => totals[n] !== undefined);
  const creatorCols = METRICS.filter(([n]) => creators.some((c) => n in c.metrics));
  const postCols = METRICS.filter(([n]) => posts.some((p) => n in p.metrics));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-foreground">{campaign.name}</h1>
        <div className="mt-1 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
          {campaign.brand ? <span>{campaign.brand}</span> : null}
          <Badge variant="muted">{titleCase(campaign.status)}</Badge>
          <span>
            {formatDate(campaign.start_date)} – {formatDate(campaign.end_date)}
          </span>
        </div>
        {campaign.objective ? (
          <p className="mt-3 text-sm text-muted-foreground">{campaign.objective}</p>
        ) : null}
      </div>

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Kpi label="Creators" value={String(creators.length)} />
        <Kpi label="Live posts" value={String(posts.length)} />
        {kpis.map(([n, label]) => (
          <Kpi key={n} label={label} value={fmt(n, totals[n])} />
        ))}
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Creators</CardTitle>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Creator</TableHead>
                <TableHead>City</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">Followers</TableHead>
                {creatorCols.map(([n, label]) => (
                  <TableHead key={n} className="text-right">
                    {label}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {creators.map((c, i) => (
                <TableRow key={i}>
                  <TableCell className="font-medium">
                    {c.name}
                    {c.handle ? (
                      <span className="ml-1 text-muted-foreground">@{c.handle}</span>
                    ) : null}
                  </TableCell>
                  <TableCell className="text-muted-foreground">{c.city ?? "—"}</TableCell>
                  <TableCell>
                    <Badge variant="muted">{titleCase(c.status)}</Badge>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {c.followers === null ? "—" : formatNumber(c.followers)}
                  </TableCell>
                  {creatorCols.map(([n]) => (
                    <TableCell key={n} className="text-right tabular-nums">
                      {fmt(n, c.metrics[n])}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      {posts.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Live posts</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Creator</TableHead>
                  <TableHead>Post</TableHead>
                  <TableHead>Posted</TableHead>
                  {postCols.map(([n, label]) => (
                    <TableHead key={n} className="text-right">
                      {label}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {posts.map((p, i) => (
                  <TableRow key={i}>
                    <TableCell className="font-medium">
                      {creators[p.creator_index]?.name ?? "—"}
                    </TableCell>
                    <TableCell>
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-primary hover:underline"
                      >
                        {titleCase(p.platform)}
                      </a>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {formatDate(p.posted_at)}
                    </TableCell>
                    {postCols.map(([n]) => (
                      <TableCell key={n} className="text-right tabular-nums">
                        {fmt(n, p.metrics[n])}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="mt-1 text-xl font-semibold tabular-nums text-foreground">{value}</div>
      </CardContent>
    </Card>
  );
}
