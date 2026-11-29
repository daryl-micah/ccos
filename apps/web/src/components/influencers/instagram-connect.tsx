"use client";

import * as React from "react";
import { BadgeCheck, Link2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { InstagramConnection } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const STATUS_VARIANT = {
  active: "success",
  pending: "muted",
  expired: "warning",
  revoked: "destructive",
} as const;

/**
 * Official Instagram connection for one creator: status chip plus a
 * single-use link the creator opens to authorize (or re-authorize) their
 * professional account. Hidden until the API has the official flow enabled.
 */
export function InstagramConnect({ influencerId }: { influencerId: string }) {
  const [enabled, setEnabled] = React.useState(false);
  const [conn, setConn] = React.useState<InstagramConnection | null>(null);
  const [link, setLink] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    (async () => {
      try {
        const status = await api.instagram.status();
        if (!status.official_enabled) return;
        setEnabled(true);
        const rows = await api.instagram.connections(influencerId);
        // Newest first; an authorized row beats a still-pending link.
        setConn(rows.find((c) => c.status !== "pending") ?? rows[0] ?? null);
      } catch {
        // Leave the section hidden; the rest of the card still works.
      }
    })();
  }, [influencerId]);

  async function makeLink() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.instagram.createConnectLink(influencerId);
      setLink(res.url);
      await navigator.clipboard?.writeText(res.url).catch(() => undefined);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create link.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    if (!conn || !confirm("Disconnect this Instagram account? Sync stops.")) return;
    try {
      await api.instagram.disconnect(conn.id);
      setConn(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not disconnect.");
    }
  }

  if (!enabled) return null;

  const active = conn?.status === "active";
  const needsReconnect = conn?.status === "expired" || conn?.status === "revoked";

  return (
    <div className="mt-4 space-y-2 border-t pt-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2">
          <BadgeCheck className="size-4" /> Verified insights
          {conn ? (
            <Badge variant={STATUS_VARIANT[conn.status]}>
              {conn.status === "pending" ? "link sent" : conn.status}
              {active && conn.username ? ` · @${conn.username}` : ""}
            </Badge>
          ) : (
            <Badge variant="muted">not connected</Badge>
          )}
        </span>
        <span className="flex gap-2">
          {active ? (
            <Button size="sm" variant="outline" onClick={disconnect}>
              Disconnect
            </Button>
          ) : (
            <Button size="sm" onClick={makeLink} disabled={busy}>
              <Link2 /> {needsReconnect ? "Reconnect link" : "Connect link"}
            </Button>
          )}
        </span>
      </div>
      {needsReconnect ? (
        <p className="text-amber-800">
          The creator&apos;s authorization ended. Send them a new link to resume
          verified syncing.
        </p>
      ) : null}
      {link ? (
        <div className="space-y-1">
          <p className="text-muted-foreground">
            Copied. Send this link to the creator; it works once, for 7 days:
          </p>
          <input
            readOnly
            value={link}
            aria-label="Instagram connect link"
            onFocus={(e) => e.currentTarget.select()}
            className="w-full rounded-md border bg-transparent px-2 py-1 text-xs"
          />
        </div>
      ) : null}
      {error ? <p className="text-destructive">{error}</p> : null}
    </div>
  );
}
