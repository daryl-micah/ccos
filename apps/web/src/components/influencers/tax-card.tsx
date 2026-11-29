"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type { FySummaryRow, Influencer, InfluencerTaxUpdate } from "@/lib/types";
import { formatInr } from "@/lib/payments";
import { titleCase } from "@/lib/status";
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

const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const GSTIN_RE =
  /^(0[1-9]|[12][0-9]|3[0-8])[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

/** PAN (last 4 only) + GSTIN, and the creator's paid totals per FY across campaigns. */
export function TaxCard({
  influencer,
  onUpdated,
}: {
  influencer: Influencer;
  onUpdated: (i: Influencer) => void;
}) {
  const [editing, setEditing] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [fyRows, setFyRows] = React.useState<FySummaryRow[]>([]);

  React.useEffect(() => {
    api.payments
      .summary({ influencer_id: influencer.id })
      .then((s) => setFyRows(s.rows))
      .catch(() => setFyRows([]));
  }, [influencer.id]);

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    const form = new FormData(e.currentTarget);
    const pan = String(form.get("pan") ?? "").trim().toUpperCase();
    const gstin = String(form.get("gstin") ?? "").trim().toUpperCase();
    if (pan && !PAN_RE.test(pan)) return setError("PAN must look like ABCDE1234F.");
    if (gstin && !GSTIN_RE.test(gstin))
      return setError("GSTIN must be 15 characters, e.g. 27ABCDE1234F1Z5.");
    const data: InfluencerTaxUpdate = {
      gstin: gstin || null,
      pan_holder_name: String(form.get("pan_holder_name") ?? "").trim() || null,
    };
    if (pan) data.pan = pan; // blank = keep the PAN on file
    if (pan || influencer.pan_last4) data.pan_verified = form.get("pan_verified") === "on";
    setSaving(true);
    try {
      onUpdated(await api.influencers.updateTax(influencer.id, data));
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save tax details.");
    } finally {
      setSaving(false);
    }
  }

  const mismatch =
    influencer.gstin &&
    influencer.pan_last4 &&
    influencer.gstin.slice(8, 12) !== influencer.pan_last4;

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>Tax &amp; payouts</CardTitle>
        {editing ? null : (
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <span>
            PAN{" "}
            <strong className="font-mono">
              {influencer.pan_last4 ? `XXXXXX${influencer.pan_last4}` : "—"}
            </strong>
          </span>
          <Badge
            variant={
              influencer.pan_status === "verified"
                ? "success"
                : influencer.pan_status === "provided"
                  ? "secondary"
                  : "warning"
            }
          >
            PAN {titleCase(influencer.pan_status)}
          </Badge>
          <span>
            GSTIN <strong className="font-mono">{influencer.gstin ?? "—"}</strong>
          </span>
          {influencer.gstin ? <Badge variant="muted">GST invoice expected</Badge> : null}
        </div>
        {mismatch ? (
          <p className="text-sm text-amber-700">
            The PAN inside this GSTIN doesn&apos;t end in {influencer.pan_last4}.
            Check both with the creator.
          </p>
        ) : null}

        {editing ? (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <Label htmlFor="tax-pan">PAN</Label>
                <Input
                  id="tax-pan"
                  name="pan"
                  autoComplete="off"
                  maxLength={10}
                  placeholder={
                    influencer.pan_last4 ? "Leave blank to keep" : "ABCDE1234F"
                  }
                />
                <p className="text-xs text-muted-foreground">
                  Only the last 4 characters are stored.
                </p>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="tax-holder">Name on PAN</Label>
                <Input
                  id="tax-holder"
                  name="pan_holder_name"
                  defaultValue={influencer.pan_holder_name ?? ""}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="tax-gstin">GSTIN (optional)</Label>
                <Input
                  id="tax-gstin"
                  name="gstin"
                  maxLength={15}
                  defaultValue={influencer.gstin ?? ""}
                />
              </div>
              <label className="flex items-center gap-2 self-end pb-2 text-sm">
                <input
                  type="checkbox"
                  name="pan_verified"
                  defaultChecked={influencer.pan_status === "verified"}
                />
                PAN verified
              </label>
            </div>
            {error ? <p className="text-sm text-destructive">{error}</p> : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Saving…" : "Save"}
              </Button>
            </div>
          </form>
        ) : null}

        {fyRows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No paid payments yet.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Financial year</TableHead>
                <TableHead className="text-right">Payments</TableHead>
                <TableHead className="text-right">Gross</TableHead>
                <TableHead className="text-right">TDS</TableHead>
                <TableHead className="text-right">Net</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {fyRows.map((r) => (
                <TableRow key={r.fy}>
                  <TableCell className="font-medium">{r.fy}</TableCell>
                  <TableCell className="text-right">{r.payments}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.gross)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.tds)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(r.net)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
