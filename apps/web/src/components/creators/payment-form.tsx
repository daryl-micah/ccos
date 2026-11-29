"use client";

import * as React from "react";
import { api } from "@/lib/api";
import type {
  Payment,
  PaymentKind,
  PaymentMode,
  PaymentStatus,
  TdsSuggestion,
} from "@/lib/types";
import { formatInr, TDS_CAVEAT } from "@/lib/payments";
import { titleCase } from "@/lib/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

const STATUSES: PaymentStatus[] = ["pending", "paid", "cancelled"];
const MODES: PaymentMode[] = ["bank_transfer", "upi", "cheque", "cash", "other"];
const KINDS: PaymentKind[] = ["cash", "barter"];

/** Create (no `payment`) or edit a payment instalment for one campaign creator. */
export function PaymentForm({
  campaignInfluencerId,
  payment,
  onSaved,
  onCancel,
}: {
  campaignInfluencerId: string;
  payment?: Payment;
  onSaved: (p: Payment) => void;
  onCancel: () => void;
}) {
  const [amount, setAmount] = React.useState(payment?.amount ?? "");
  const [status, setStatus] = React.useState<PaymentStatus>(
    payment?.status ?? "pending",
  );
  const [kind, setKind] = React.useState<PaymentKind>(payment?.kind ?? "cash");
  const [paidOn, setPaidOn] = React.useState(payment?.paid_on ?? "");
  const [tds, setTds] = React.useState(payment?.tds_amount ?? "0");
  const [fetched, setSuggestion] = React.useState<TdsSuggestion | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Live TDS suggestion; debounced so typing an amount doesn't spam the API.
  const validAmount = Number(amount) > 0;
  React.useEffect(() => {
    if (!validAmount) return;
    const t = setTimeout(() => {
      api.payments
        .tdsSuggestion({
          campaign_influencer_id: campaignInfluencerId,
          amount,
          paid_on: paidOn || undefined,
          kind,
          payment_id: payment?.id,
        })
        .then(setSuggestion)
        .catch(() => setSuggestion(null));
    }, 400);
    return () => clearTimeout(t);
  }, [validAmount, amount, paidOn, kind, campaignInfluencerId, payment?.id]);
  // A stale suggestion for a cleared amount is hidden rather than reset.
  const suggestion = validAmount ? fetched : null;

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    const form = new FormData(e.currentTarget);
    const data = {
      amount,
      status,
      kind,
      paid_on: paidOn || null,
      tds_amount: tds || "0",
      tds_section:
        Number(tds) > 0
          ? (suggestion?.section ?? payment?.tds_section ?? null)
          : null,
      mode: (emptyToNull(form.get("mode")) as PaymentMode | null) ?? null,
      due_date: emptyToNull(form.get("due_date")),
      reference: emptyToNull(form.get("reference")),
      invoice_number: emptyToNull(form.get("invoice_number")),
      notes: emptyToNull(form.get("notes")),
    };
    try {
      const saved = payment
        ? await api.payments.update(payment.id, data)
        : await api.payments.create({
            ...data,
            campaign_influencer_id: campaignInfluencerId,
          });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save payment");
    } finally {
      setSaving(false);
    }
  }

  const paid = status === "paid";

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-1.5">
          <Label htmlFor="pay-amount">Gross amount (₹)</Label>
          <Input
            id="pay-amount"
            type="number"
            min="0.01"
            step="0.01"
            required
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label>Kind</Label>
          <Select value={kind} onValueChange={(v) => setKind(v as PaymentKind)}>
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {KINDS.map((k) => (
                <SelectItem key={k} value={k}>
                  {titleCase(k)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label>Status</Label>
          <Select
            value={status}
            onValueChange={(v) => setStatus(v as PaymentStatus)}
          >
            <SelectTrigger className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STATUSES.map((s) => (
                <SelectItem key={s} value={s}>
                  {titleCase(s)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="pay-due">Due date</Label>
          <Input
            id="pay-due"
            name="due_date"
            type="date"
            defaultValue={payment?.due_date ?? ""}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="pay-paid-on">Paid on{paid ? " *" : ""}</Label>
          <Input
            id="pay-paid-on"
            type="date"
            required={paid}
            value={paidOn}
            onChange={(e) => setPaidOn(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label>Mode{paid ? " *" : ""}</Label>
          <Select
            name="mode"
            required={paid}
            defaultValue={payment?.mode ?? undefined}
          >
            <SelectTrigger className="w-full">
              <SelectValue placeholder="Select mode" />
            </SelectTrigger>
            <SelectContent>
              {MODES.map((m) => (
                <SelectItem key={m} value={m}>
                  {titleCase(m)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="pay-ref">Reference (UTR / cheque no.)</Label>
          <Input
            id="pay-ref"
            name="reference"
            maxLength={128}
            defaultValue={payment?.reference ?? ""}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="pay-invoice">Invoice no.</Label>
          <Input
            id="pay-invoice"
            name="invoice_number"
            maxLength={64}
            defaultValue={payment?.invoice_number ?? ""}
          />
        </div>
      </div>

      <div className="space-y-1.5 rounded-lg border p-3">
        <Label htmlFor="pay-tds">TDS deducted (₹)</Label>
        <div className="flex gap-2">
          <Input
            id="pay-tds"
            type="number"
            min="0"
            step="0.01"
            value={tds}
            onChange={(e) => setTds(e.target.value)}
          />
          {suggestion ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => setTds(suggestion.amount)}
            >
              Use suggestion
            </Button>
          ) : null}
        </div>
        {suggestion ? (
          <p className="text-xs text-muted-foreground">
            <span className="font-medium text-foreground">
              {TDS_CAVEAT}:
            </span>{" "}
            {formatInr(suggestion.amount)} ({suggestion.section},{" "}
            {suggestion.fy}) — {suggestion.reason}
          </p>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="pay-notes">Notes</Label>
        <Textarea
          id="pay-notes"
          name="notes"
          rows={2}
          defaultValue={payment?.notes ?? ""}
        />
      </div>

      {error ? <p className="text-sm text-destructive">{error}</p> : null}

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : payment ? "Save payment" : "Add payment"}
        </Button>
      </div>
    </form>
  );
}

function emptyToNull(v: FormDataEntryValue | null): string | null {
  const s = v ? String(v).trim() : "";
  return s === "" ? null : s;
}
