"use client";

import * as React from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { CiPaymentStatus, Payment } from "@/lib/types";
import { formatInr, PAYMENT_STATUS_VARIANT } from "@/lib/payments";
import { titleCase } from "@/lib/status";
import { formatDate } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Modal } from "@/components/ui/modal";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { PaymentForm } from "@/components/creators/payment-form";

/**
 * Agreed / paid / pending for one campaign creator, plus its payment rows.
 * Totals are derived server-side; rows and edits need an org admin, so a 403
 * on the rows leaves members with the totals only.
 */
export function PaymentsCard({ campaignInfluencerId }: { campaignInfluencerId: string }) {
  const [position, setPosition] = React.useState<CiPaymentStatus | null>(null);
  const [rows, setRows] = React.useState<Payment[] | null>(null);
  const [forbidden, setForbidden] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [editing, setEditing] = React.useState<Payment | "new" | null>(null);

  const [reloads, setReloads] = React.useState(0);
  const load = () => setReloads((n) => n + 1);

  React.useEffect(() => {
    (async () => {
      try {
        const [[pos], list] = await Promise.all([
          api.payments.ciStatus({ campaign_influencer_id: campaignInfluencerId }),
          api.payments
            .list({ campaign_influencer_id: campaignInfluencerId, limit: 500 })
            .catch((err) => {
              if (err instanceof ApiError && err.status === 403) {
                setForbidden(true);
                return null;
              }
              throw err;
            }),
        ]);
        setPosition(pos ?? null);
        setRows(list);
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load payments.");
      }
    })();
  }, [campaignInfluencerId, reloads]);

  async function remove(p: Payment) {
    if (!confirm("Delete this payment? (soft delete)")) return;
    try {
      await api.payments.remove(p.id);
      load();
    } catch (err) {
      alert(
        err instanceof ApiError
          ? `Could not delete payment: ${err.message}`
          : "Could not delete payment. Please try again.",
      );
    }
  }

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>Payments</CardTitle>
        {forbidden ? null : (
          <Button size="sm" onClick={() => setEditing("new")}>
            <Plus /> Add payment
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {error ? <p className="text-sm text-destructive">{error}</p> : null}
        {position ? (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
            <span>
              Agreed <strong>{formatInr(position.agreed)}</strong>
            </span>
            <span>
              Paid <strong>{formatInr(position.paid)}</strong>
            </span>
            <span>
              Scheduled <strong>{formatInr(position.scheduled)}</strong>
            </span>
            <span>
              Not yet scheduled <strong>{formatInr(position.unplanned)}</strong>
            </span>
            <Badge variant={PAYMENT_STATUS_VARIANT[position.status]}>
              {titleCase(position.status)}
            </Badge>
          </div>
        ) : null}
        {position?.status === "overpaid" ? (
          <p className="text-sm text-destructive">
            Paid exceeds the agreed cost — check the cost or the payments.
          </p>
        ) : null}

        {forbidden ? (
          <p className="text-sm text-muted-foreground">
            Only organization admins can view and record payments.
          </p>
        ) : rows && rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No payments recorded yet.</p>
        ) : rows ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-right">Gross</TableHead>
                <TableHead className="text-right">TDS</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Due</TableHead>
                <TableHead>Paid on</TableHead>
                <TableHead>Mode</TableHead>
                <TableHead>Invoice</TableHead>
                <TableHead></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((p) => (
                <TableRow key={p.id}>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(p.amount)}
                    {p.kind === "barter" ? (
                      <Badge variant="muted" className="ml-2">
                        Barter
                      </Badge>
                    ) : null}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatInr(p.tds_amount)}
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant={
                        p.status === "paid"
                          ? "success"
                          : p.status === "cancelled"
                            ? "muted"
                            : "warning"
                      }
                    >
                      {titleCase(p.status)}
                    </Badge>
                  </TableCell>
                  <TableCell>{formatDate(p.due_date)}</TableCell>
                  <TableCell>{formatDate(p.paid_on)}</TableCell>
                  <TableCell>{p.mode ? titleCase(p.mode) : "—"}</TableCell>
                  <TableCell>{p.invoice_number ?? "—"}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => setEditing(p)}
                        aria-label="Edit payment"
                      >
                        <Pencil className="text-muted-foreground" />
                      </Button>
                      {p.status === "paid" ? null : (
                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => remove(p)}
                          aria-label="Delete payment"
                        >
                          <Trash2 className="text-muted-foreground" />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : null}
      </CardContent>

      <Modal
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? "Add payment" : "Edit payment"}
      >
        {editing !== null ? (
          <PaymentForm
            campaignInfluencerId={campaignInfluencerId}
            payment={editing === "new" ? undefined : editing}
            onCancel={() => setEditing(null)}
            onSaved={() => {
              setEditing(null);
              load();
            }}
          />
        ) : null}
      </Modal>
    </Card>
  );
}
