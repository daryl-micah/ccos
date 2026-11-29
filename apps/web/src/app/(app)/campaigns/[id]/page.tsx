"use client";

import * as React from "react";
import { use } from "react";
import Link from "next/link";
import { ArrowLeft, Plus, Pencil, Trash2, ExternalLink, Upload, Share2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  Agency,
  Campaign,
  CampaignInfluencer,
  Deliverable,
  Influencer,
  Metric,
  Post,
} from "@/lib/types";
import { campaignStatusVariant, ciStatusVariant, titleCase } from "@/lib/status";
import { formatCurrency, formatDate, isOverdue } from "@/lib/utils";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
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
import { Modal } from "@/components/ui/modal";
import { AddCreatorForm } from "@/components/campaigns/add-creator-form";
import { EditCreatorForm } from "@/components/campaigns/edit-creator-form";
import { RosterImportModal } from "@/components/campaigns/roster-import";
import { ShareModal } from "@/components/campaigns/share-modal";
import { ExportActions } from "@/components/campaigns/export-actions";
import { PaymentsSection } from "@/components/campaigns/payments-section";

export default function CampaignDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  const [campaign, setCampaign] = React.useState<Campaign | null>(null);
  const [links, setLinks] = React.useState<CampaignInfluencer[]>([]);
  const [influencers, setInfluencers] = React.useState<Influencer[]>([]);
  const [agencies, setAgencies] = React.useState<Agency[]>([]);
  const [posts, setPosts] = React.useState<Post[]>([]);
  const [deliverables, setDeliverables] = React.useState<Deliverable[]>([]);
  const [metrics, setMetrics] = React.useState<Metric[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [showAdd, setShowAdd] = React.useState(false);
  const [editingLink, setEditingLink] = React.useState<CampaignInfluencer | null>(
    null,
  );
  const [showRoster, setShowRoster] = React.useState(false);
  const [showShare, setShowShare] = React.useState(false);

  React.useEffect(() => {
    (async () => {
      try {
        const [c, l, allInf, allAgencies] = await Promise.all([
          api.campaigns.get(id),
          api.campaignInfluencers.list({ campaign_id: id, limit: 500 }),
          api.influencers.list({ limit: 500 }),
          api.agencies.list(),
        ]);
        setCampaign(c);
        setLinks(l);
        setInfluencers(allInf);
        setAgencies(allAgencies);

        // Fetch posts, deliverables and metrics for all campaign influencers
        if (l.length > 0) {
          const [allPosts, allDeliverables, allMetricsByCi] = await Promise.all([
            Promise.all(
              l.map((link) =>
                api.posts.list({ campaign_influencer_id: link.id, limit: 500 })
              )
            ),
            Promise.all(
              l.map((link) =>
                api.deliverables.list({
                  campaign_influencer_id: link.id,
                  limit: 500,
                })
              )
            ),
            Promise.all(
              l.map((link) =>
                api.metrics.list({ campaign_influencer_id: link.id, limit: 500 })
              )
            ),
          ]);
          setPosts(allPosts.flat());
          setDeliverables(allDeliverables.flat());
          setMetrics(allMetricsByCi.flat());
        }
      } catch (err) {
        setError(
          err instanceof ApiError
            ? `Could not load campaign (${err.message}).`
            : "Could not load campaign.",
        );
      } finally {
        setLoading(false);
      }
    })();
  }, [id]);

  const nameById = React.useMemo(
    () => new Map(influencers.map((i) => [i.id, i])),
    [influencers],
  );

  const agencyById = React.useMemo(
    () => new Map(agencies.map((a) => [a.id, a])),
    [agencies],
  );

  // After a roster import, refresh creators, influencers, and agencies.
  async function reloadRoster() {
    const [l, allInf, allAgencies] = await Promise.all([
      api.campaignInfluencers.list({ campaign_id: id, limit: 500 }),
      api.influencers.list({ limit: 500 }),
      api.agencies.list(),
    ]);
    setLinks(l);
    setInfluencers(allInf);
    setAgencies(allAgencies);
  }

  // Influencers not yet on this campaign — candidates to add.
  const candidates = React.useMemo(() => {
    const onCampaign = new Set(links.map((l) => l.influencer_id));
    return influencers.filter((i) => !onCampaign.has(i.id));
  }, [influencers, links]);

  const totalSpend = links.reduce((sum, l) => sum + Number(l.cost ?? 0), 0);
  const budget = Number(campaign?.budget ?? 0);
  const overBudget = budget > 0 && totalSpend > budget;
  const overdueCount = deliverables.filter((d) =>
    isOverdue(d.due_date, d.status),
  ).length;

  // Roll up each creator's metrics for the table. Post-scoped metrics (from a
  // synced reel) count toward the creator: counts sum across their posts,
  // rates prefer a CI-level value (recompute/manual) else average the posts'.
  const RATE_NAMES = React.useMemo(
    () =>
      new Set([
        "engagement_rate",
        "engagement_rate_reach",
        "cpv",
        "cpm",
        "cpa",
        "roas",
      ]),
    [],
  );

  type Agg = { sum: number; count: number; ci: { value: number; source: string } | null };

  const creatorAgg = React.useMemo(() => {
    const map = new Map<string, Map<string, Agg>>();
    for (const m of metrics) {
      const ciId = m.campaign_influencer_id;
      if (!ciId) continue;
      const v = Number(m.metric_value);
      if (Number.isNaN(v)) continue;
      const nameMap = map.get(ciId) ?? new Map<string, Agg>();
      const e: Agg = nameMap.get(m.metric_name) ?? { sum: 0, count: 0, ci: null };
      e.sum += v;
      e.count += 1;
      if (!m.post_id) {
        // CI-level value; manual beats calculated.
        if (!e.ci || (e.ci.source === "calculated" && m.source !== "calculated")) {
          e.ci = { value: v, source: m.source };
        }
      }
      nameMap.set(m.metric_name, e);
      map.set(ciId, nameMap);
    }
    return map;
  }, [metrics]);

  function getCiMetric(ciId: string, name: string): number | null {
    const e = creatorAgg.get(ciId)?.get(name);
    if (!e || e.count === 0) return null;
    if (RATE_NAMES.has(name)) {
      return e.ci ? e.ci.value : e.sum / e.count;
    }
    // Counts: a manual CI-level entry overrides; otherwise sum (e.g. posts).
    if (e.ci && e.ci.source !== "calculated") return e.ci.value;
    return e.sum;
  }

  // Metric columns for creators table. Only CPV and ER actually populate;
  // the other KPIs were dropped since they never have data.
  const creatorMetricNames = ["cpv", "engagement_rate"];

  // Group post-scoped metrics by post
  const metricsByPost = React.useMemo(() => {
    const map = new Map<string, Metric[]>();
    for (const m of metrics) {
      if (!m.post_id) continue;
      const arr = map.get(m.post_id) ?? [];
      arr.push(m);
      map.set(m.post_id, arr);
    }
    return map;
  }, [metrics]);

  // Metric columns for the posts table
  const postMetricNames = React.useMemo(() => {
    const set = new Set<string>();
    for (const m of metrics) if (m.post_id) set.add(m.metric_name);
    const preferred = [
      "likes",
      "comments",
      "views",
      "engagement_rate",
      "engagement_rate_reach",
    ];
    const rest = [...set].filter((n) => !preferred.includes(n)).sort();
    return [...preferred.filter((n) => set.has(n)), ...rest];
  }, [metrics]);

  function postMetric(postId: string, name: string): string | null {
    const rows = (metricsByPost.get(postId) ?? []).filter(
      (m) => m.metric_name === name,
    );
    if (rows.length === 0) return null;
    const manual = rows.filter((m) => m.source === "manual");
    const pool = manual.length ? manual : rows;
    return pool.reduce((a, b) => (a.captured_at > b.captured_at ? a : b))
      .metric_value;
  }

  async function handleRemove(linkId: string) {
    if (!confirm("Remove this creator from the campaign? (soft delete)")) return;
    try {
      await api.campaignInfluencers.remove(linkId);
      setLinks((prev) => prev.filter((l) => l.id !== linkId));
    } catch (err) {
      alert(
        err instanceof ApiError
          ? `Could not remove creator: ${err.message}`
          : "Could not remove creator. Please try again.",
      );
    }
  }

  if (loading) {
    return (
      <div className="p-8 text-sm text-muted-foreground">Loading…</div>
    );
  }
  if (error || !campaign) {
    return (
      <div className="p-8">
        <Link
          href="/campaigns"
          className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:underline"
        >
          <ArrowLeft className="size-4" /> Campaigns
        </Link>
        <p className="text-sm text-destructive">{error ?? "Not found."}</p>
      </div>
    );
  }

  return (
    <>
      <PageHeader
        title={campaign.name}
        description={campaign.brand ?? undefined}
        action={
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setShowShare(true)}>
              <Share2 /> Share
            </Button>
            <ExportActions kind="poa" targetId={id} variant="default" />
          </div>
        }
      />
      <div className="space-y-6 p-8">
        <Link
          href="/campaigns"
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:underline"
        >
          <ArrowLeft className="size-4" /> All campaigns
        </Link>

        {overBudget || overdueCount > 0 ? (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            <span className="font-medium">Needs attention:</span>
            {overBudget ? (
              <span>
                Over budget by {formatCurrency(totalSpend - budget)}.
              </span>
            ) : null}
            {overdueCount > 0 ? (
              <span>
                {overdueCount} deliverable{overdueCount === 1 ? "" : "s"} overdue.
              </span>
            ) : null}
          </div>
        ) : null}

        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Summary label="Status">
            <Badge variant={campaignStatusVariant(campaign.status)}>
              {titleCase(campaign.status)}
            </Badge>
          </Summary>
          <Summary label="Budget">{formatCurrency(campaign.budget)}</Summary>
          <Summary label="Committed spend">
            <span className={overBudget ? "text-red-700" : undefined}>
              {formatCurrency(totalSpend)}
            </span>
            {overBudget ? (
              <Badge variant="destructive" className="ml-2 align-middle">
                Over by {formatCurrency(totalSpend - budget)}
              </Badge>
            ) : null}
          </Summary>
          <Summary label="Creators">{String(links.length)}</Summary>
        </div>

        {campaign.objective ? (
          <Card>
            <CardHeader>
              <CardTitle>Objective</CardTitle>
            </CardHeader>
            <CardContent className="text-sm text-muted-foreground">
              {campaign.objective}
              <div className="mt-3 flex gap-6 text-xs">
                <span>Start: {formatDate(campaign.start_date)}</span>
                <span>End: {formatDate(campaign.end_date)}</span>
              </div>
            </CardContent>
          </Card>
        ) : null}

        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Creators in this campaign</CardTitle>
            <div className="flex gap-2">
              <Button size="sm" onClick={() => setShowAdd(true)}>
                <Plus /> Add creator
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setShowRoster(true)}
              >
                <Upload /> Import roster
              </Button>
              <ExportActions kind="creators" targetId={id} size="sm" />
            </div>
          </CardHeader>
          <CardContent>
            {links.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No creators yet. Add one to start tracking deliverables and
                results.
              </p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Creator</TableHead>
                    <TableHead>Closed by</TableHead>
                    <TableHead>City</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Cost</TableHead>
                    {creatorMetricNames.map((n) => (
                      <TableHead key={n} className="text-right">
                        {metricLabel(n)}
                      </TableHead>
                    ))}
                    <TableHead></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {links.map((l) => {
                    const inf = nameById.get(l.influencer_id);
                    const agency = l.agency_id
                      ? agencyById.get(l.agency_id)
                      : null;
                    return (
                      <TableRow key={l.id}>
                        <TableCell className="font-medium">
                          <Link
                            href={`/campaigns/${id}/creators/${l.id}`}
                            className="hover:underline"
                          >
                            {inf ? inf.name : "Unknown creator"}
                          </Link>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {agency ? agency.name : "In-house"}
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {inf?.city ?? "—"}
                        </TableCell>
                        <TableCell>
                          <Badge variant={ciStatusVariant(l.status)}>
                            {titleCase(l.status)}
                          </Badge>
                        </TableCell>
                        <TableCell>{formatCurrency(l.cost)}</TableCell>
                        {creatorMetricNames.map((n) => {
                          const v = getCiMetric(l.id, n);
                          return (
                            <TableCell key={n} className="text-right tabular-nums">
                              {v === null
                                ? "—"
                                : `${formatMetric(v)}${
                                    n === "engagement_rate" ? "%" : ""
                                  }`}
                            </TableCell>
                          );
                        })}
                        <TableCell className="text-right">
                          <div className="flex justify-end gap-1">
                            <Button
                              variant="ghost"
                              size="icon"
                              onClick={() => setEditingLink(l)}
                              aria-label="Edit creator"
                            >
                              <Pencil className="text-muted-foreground" />
                            </Button>
                            <Button
                              variant="ghost"
                              size="icon"
                              onClick={() => handleRemove(l.id)}
                              aria-label="Remove creator"
                            >
                              <Trash2 className="text-muted-foreground" />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {/* Remount when creators or their costs change so totals re-derive. */}
        <PaymentsSection
          key={links.map((l) => `${l.id}:${l.cost}`).join(",")}
          campaignId={id}
        />

        {/* Live posts across all creators */}
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>All live posts & metrics</CardTitle>
            <ExportActions kind="posts" targetId={id} size="sm" />
          </CardHeader>
          <CardContent>
            {posts.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No live posts yet for this campaign. Add them on each
                creator&apos;s detail page.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Creator</TableHead>
                      <TableHead>Post</TableHead>
                      <TableHead>Platform</TableHead>
                      <TableHead>Posted</TableHead>
                      {postMetricNames.map((n) => (
                        <TableHead key={n} className="text-right">
                          {metricLabel(n)}
                        </TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {posts.map((post) => {
                      const inf = nameById.get(
                        links.find((l) => l.id === post.campaign_influencer_id)
                          ?.influencer_id ?? ""
                      );
                      return (
                        <TableRow key={post.id}>
                          <TableCell className="font-medium">
                            {inf?.name ?? "—"}
                          </TableCell>
                          <TableCell className="max-w-60">
                            <a
                              href={post.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex max-w-full items-center gap-1.5 truncate hover:underline"
                            >
                              <ExternalLink className="size-3.5 shrink-0" />
                              <span className="truncate">{post.url}</span>
                            </a>
                          </TableCell>
                          <TableCell>
                            <Badge variant="secondary">{post.platform}</Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap text-muted-foreground">
                            {post.posted_at ? formatDate(post.posted_at) : "—"}
                          </TableCell>
                          {postMetricNames.map((n) => {
                            const v = postMetric(post.id, n);
                            return (
                              <TableCell
                                key={n}
                                className="text-right tabular-nums"
                              >
                                {v === null
                                  ? "—"
                                  : `${formatMetric(v)}${
                                      n.startsWith("engagement_rate") ? "%" : ""
                                    }`}
                              </TableCell>
                            );
                          })}
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <Modal
        open={showAdd}
        onClose={() => setShowAdd(false)}
        title="Add creator to campaign"
      >
        <AddCreatorForm
          campaignId={id}
          influencers={candidates}
          agencies={agencies}
          onCancel={() => setShowAdd(false)}
          onAdded={(link) => {
            setLinks((prev) => [link, ...prev]);
            setShowAdd(false);
          }}
        />
      </Modal>

      <Modal
        open={!!editingLink}
        onClose={() => setEditingLink(null)}
        title="Edit creator"
      >
        {editingLink ? (
          <EditCreatorForm
            link={editingLink}
            agencies={agencies}
            onCancel={() => setEditingLink(null)}
            onUpdated={(updated) => {
              setLinks((prev) =>
                prev.map((l) => (l.id === updated.id ? updated : l)),
              );
              setEditingLink(null);
            }}
          />
        ) : null}
      </Modal>

      <RosterImportModal
        campaignId={id}
        open={showRoster}
        onClose={() => setShowRoster(false)}
        onImported={reloadRoster}
      />

      <ShareModal
        campaignId={id}
        open={showShare}
        onClose={() => setShowShare(false)}
      />
    </>
  );
}

function Summary({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1.5 text-lg font-semibold">{children}</div>
    </div>
  );
}

function formatMetric(value: string | number): string {
  const n = Number(value);
  if (Number.isNaN(n)) return String(value);
  return String(Number(n.toFixed(4)));
}

function metricLabel(name: string): string {
  if (name === "cpv") return "Actual CPV";
  if (name === "engagement_rate") return "ER (followers)";
  if (name === "engagement_rate_reach") return "ER (reach)";
  return titleCase(name);
}
