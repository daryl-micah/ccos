"use client";

import * as React from "react";
import { api, ApiError } from "@/lib/api";
import type { ShareLink } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";

function linkStatus(l: ShareLink): "Revoked" | "Expired" | "Active" {
  if (l.revoked_at) return "Revoked";
  if (l.expires_at && new Date(l.expires_at) <= new Date()) return "Expired";
  return "Active";
}

export function ShareModal({
  campaignId,
  open,
  onClose,
}: {
  campaignId: string;
  open: boolean;
  onClose: () => void;
}) {
  const [links, setLinks] = React.useState<ShareLink[]>([]);
  const [label, setLabel] = React.useState("");
  const [pin, setPin] = React.useState("");
  const [days, setDays] = React.useState("");
  const [created, setCreated] = React.useState<string | null>(null);
  const [copied, setCopied] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!open) return;
    api.shareLinks
      .list(campaignId)
      .then(setLinks)
      .catch(() => setError("Could not load share links."));
  }, [open, campaignId]);

  function handleClose() {
    // Drop the one-time URL so reopening never shows it again.
    setCreated(null);
    setError(null);
    onClose();
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const link = await api.shareLinks.create(campaignId, {
        label: label.trim() || undefined,
        pin: pin || undefined,
        expires_in_days: days ? Number(days) : undefined,
      });
      setCreated(`${window.location.origin}${link.url}`);
      setCopied(false);
      setLinks((prev) => [link, ...prev]);
      setLabel("");
      setPin("");
      setDays("");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `Could not create link: ${err.message}`
          : "Could not create link.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCopy() {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created);
      setCopied(true);
    } catch {
      setError("Copy failed. Select the link and copy it manually.");
    }
  }

  async function handleRevoke(id: string) {
    if (!confirm("Revoke this link? Anyone holding it loses access immediately.")) return;
    try {
      await api.shareLinks.revoke(id);
      const now = new Date().toISOString();
      setLinks((prev) =>
        prev.map((l) => (l.id === id ? { ...l, revoked_at: now } : l)),
      );
    } catch (err) {
      alert(
        err instanceof ApiError
          ? `Could not revoke link: ${err.message}`
          : "Could not revoke link. Please try again.",
      );
    }
  }

  return (
    <Modal open={open} onClose={handleClose} title="Share live report">
      <div className="space-y-5">
        <form onSubmit={handleCreate} className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="share-label">Label (optional)</Label>
            <Input
              id="share-label"
              value={label}
              maxLength={120}
              placeholder="e.g. Brand marketing team"
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <Label htmlFor="share-pin">PIN (optional)</Label>
              <Input
                id="share-pin"
                inputMode="numeric"
                pattern="\d{4,8}"
                title="4 to 8 digits"
                maxLength={8}
                value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="share-days">Expires after (days)</Label>
              <Input
                id="share-days"
                type="number"
                min={1}
                max={365}
                placeholder="Never"
                value={days}
                onChange={(e) => setDays(e.target.value)}
              />
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            Clients see creators, posts and performance. Costs, budget and
            notes stay private.
          </p>
          <Button type="submit" disabled={busy}>
            {busy ? "Creating…" : "Create link"}
          </Button>
        </form>

        {created ? (
          <div className="space-y-2 rounded-lg border bg-muted/40 p-3">
            <p className="text-sm font-medium">
              Copy this link now. It can&apos;t be shown again.
            </p>
            <div className="flex gap-2">
              <Input readOnly value={created} onFocus={(e) => e.target.select()} />
              <Button type="button" variant="outline" onClick={handleCopy}>
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
          </div>
        ) : null}

        {error ? <p className="text-sm text-destructive">{error}</p> : null}

        {links.length > 0 ? (
          <ul className="divide-y rounded-lg border text-sm">
            {links.map((l) => {
              const status = linkStatus(l);
              return (
                <li key={l.id} className="flex items-center justify-between gap-3 px-3 py-2">
                  <div className="min-w-0">
                    <div className="truncate font-medium">
                      {l.label || "Untitled link"}
                      {l.has_pin ? (
                        <span className="ml-2 text-xs text-muted-foreground">PIN</span>
                      ) : null}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      Created {formatDate(l.created_at)}
                      {l.expires_at ? ` · expires ${formatDate(l.expires_at)}` : ""}
                      {l.last_viewed_at
                        ? ` · last viewed ${formatDate(l.last_viewed_at)}`
                        : " · not viewed yet"}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge variant={status === "Active" ? "success" : "muted"}>
                      {status}
                    </Badge>
                    {status === "Active" ? (
                      <Button size="sm" variant="outline" onClick={() => handleRevoke(l.id)}>
                        Revoke
                      </Button>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
    </Modal>
  );
}
