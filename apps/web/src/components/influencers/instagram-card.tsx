"use client";

import * as React from "react";
import { ExternalLink, Instagram, RefreshCw } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { InstagramPost, Metric } from "@/lib/types";
import { formatNumber } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { InstagramConnect } from "@/components/influencers/instagram-connect";

// `decimals` keeps fractional precision for rate-style metrics; count metrics
// (followers, likes, comments, posts) render as whole numbers.
const FIELDS: {
  name: string;
  label: string;
  suffix?: string;
  decimals?: boolean;
}[] = [
  { name: "followers", label: "Followers" },
  { name: "avg_likes", label: "Avg likes" },
  { name: "avg_comments", label: "Avg comments" },
  {
    name: "engagement_rate",
    label: "ER (followers)",
    suffix: "%",
    decimals: true,
  },
  {
    name: "engagement_rate_reach",
    label: "ER (reach)",
    suffix: "%",
    decimals: true,
  },
  { name: "posting_frequency", label: "Posts/wk", decimals: true },
  { name: "post_count", label: "Total posts" },
];

export function InstagramCard({
  influencerId,
  instagramUsername,
  initialMetrics,
}: {
  influencerId: string;
  instagramUsername: string | null;
  initialMetrics: Metric[];
}) {
  // Latest value per Instagram metric name; official API rows beat scrape.
  const [values, setValues] = React.useState<Record<string, number>>(() => {
    const best: Record<string, Metric> = {};
    const rank = (m: Metric) => (m.source === "instagram_api" ? 1 : 0);
    for (const m of initialMetrics) {
      const cur = best[m.metric_name];
      if (
        !cur ||
        rank(m) > rank(cur) ||
        (rank(m) === rank(cur) && m.captured_at > cur.captured_at)
      ) {
        best[m.metric_name] = m;
      }
    }
    return Object.fromEntries(
      Object.entries(best).map(([k, m]) => [k, Number(m.metric_value)]),
    );
  });
  const verified = initialMetrics.some((m) => m.source === "instagram_api");
  const [lastSynced, setLastSynced] = React.useState<string | null>(() => {
    const times = initialMetrics.map((m) => m.captured_at).sort();
    return times.length ? times[times.length - 1] : null;
  });
  const [topPosts, setTopPosts] = React.useState<InstagramPost[]>([]);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  // null = still checking; true/false = whether an IG account is connected
  // for the workspace (configured by an admin), so we can guide non-technical
  // users instead of letting Sync fail with raw backend jargon.
  const [connected, setConnected] = React.useState<boolean | null>(null);

  React.useEffect(() => {
    if (!instagramUsername) return;
    let active = true;
    api.instagram
      .status()
      .then((s) => active && setConnected(s.connected))
      .catch(() => active && setConnected(null));
    return () => {
      active = false;
    };
  }, [instagramUsername]);

  async function sync() {
    setBusy(true);
    setError(null);
    try {
      const r = await api.influencers.syncInstagram(influencerId);
      setValues({
        followers: r.followers,
        avg_likes: r.avg_likes,
        avg_comments: r.avg_comments,
        engagement_rate: r.engagement_rate,
        ...(r.engagement_rate_reach !== null
          ? { engagement_rate_reach: r.engagement_rate_reach }
          : {}),
        posting_frequency: r.posting_frequency,
        post_count: r.post_count,
      });
      setTopPosts(r.top_posts);
      setLastSynced(new Date().toISOString());
      setConnected(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Not connected — surface guidance, not the raw backend message.
        setConnected(false);
      } else {
        setError(err instanceof ApiError ? err.message : "Sync failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  const hasData = Object.keys(values).length > 0;

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2">
          <Instagram className="size-4" /> Instagram
          {verified ? <Badge variant="success">Verified</Badge> : null}
        </CardTitle>
        {instagramUsername && connected !== false ? (
          <Button size="sm" onClick={sync} disabled={busy}>
            <RefreshCw /> {busy ? "Syncing…" : "Sync"}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent>
        {!instagramUsername ? (
          <p className="text-sm text-muted-foreground">
            No Instagram handle on this creator. Add one on the creator&apos;s
            profile to enable automatic stats.
          </p>
        ) : connected === false ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <p className="font-medium">Instagram isn&apos;t connected yet</p>
            <p className="mt-1">
              Automatic follower and post stats need an Instagram account
              connected for your workspace. Ask your workspace admin to set it
              up — once connected, stats sync here automatically. You can still
              enter numbers by hand in the meantime.
            </p>
          </div>
        ) : (
          <>
            {hasData ? (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {FIELDS.map((f) => (
                  <div key={f.name} className="rounded-lg border p-3">
                    <div className="text-xs text-muted-foreground">
                      {f.label}
                    </div>
                    <div className="mt-1 text-lg font-semibold">
                      {f.name in values
                        ? `${formatNumber(
                            f.decimals
                              ? Math.round(values[f.name] * 100) / 100
                              : Math.round(values[f.name]),
                          )}${f.suffix ?? ""}`
                        : "—"}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">
                Not synced yet. Click Sync to collect profile stats for{" "}
                <span className="font-medium">@{instagramUsername}</span>.
              </p>
            )}

            {topPosts.length > 0 ? (
              <div className="mt-4">
                <div className="mb-2 text-xs font-medium text-muted-foreground">
                  Top posts
                </div>
                <div className="space-y-1.5">
                  {topPosts.map((p) => (
                    <a
                      key={p.shortcode}
                      href={p.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center justify-between gap-2 rounded-md border px-3 py-1.5 text-sm hover:bg-accent"
                    >
                      <span className="flex items-center gap-1.5 truncate text-muted-foreground">
                        <ExternalLink className="size-3.5 shrink-0" />
                        <span className="truncate">{p.caption || p.url}</span>
                      </span>
                      <span className="shrink-0 text-xs">
                        ♥ {formatNumber(p.likes)} · 💬 {formatNumber(p.comments)}
                      </span>
                    </a>
                  ))}
                </div>
              </div>
            ) : null}

            {error ? (
              <p className="mt-3 text-sm text-destructive">{error}</p>
            ) : lastSynced ? (
              <p className="mt-3 text-xs text-muted-foreground">
                Last synced {new Date(lastSynced).toLocaleString("en-IN")} ·
                source: instagram (manual entries always win)
              </p>
            ) : null}
          </>
        )}
        <InstagramConnect influencerId={influencerId} />
      </CardContent>
    </Card>
  );
}
