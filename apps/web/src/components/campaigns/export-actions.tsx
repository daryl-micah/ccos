"use client";

import * as React from "react";
import { Download, ExternalLink, Sheet } from "lucide-react";
import {
  api,
  ApiError,
  type ExportFormat,
  type GoogleStatus,
  type SheetExport,
  type SheetKind,
} from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { Button } from "@/components/ui/button";

// shortcut: one status fetch per page load, shared by every ExportActions on the page;
// reset after connect/disconnect.
let statusPromise: Promise<GoogleStatus> | null = null;
function googleStatus(): Promise<GoogleStatus> {
  statusPromise ??= api.google.status().catch(() => ({
    enabled: false,
    connected: false,
    email: null,
  }));
  return statusPromise;
}

/** Open Google's consent screen in a popup; resolves once the popup closes. */
async function connectGoogle(): Promise<boolean> {
  // Open synchronously inside the click so popup blockers allow it.
  const popup = window.open("", "ccos-google", "width=520,height=680");
  if (!popup) return false;
  try {
    popup.location.href = (await api.google.connectUrl()).auth_url;
  } catch {
    popup.close();
    return false;
  }
  await new Promise<void>((resolve) => {
    const timer = window.setInterval(() => {
      if (popup.closed) {
        window.clearInterval(timer);
        resolve();
      }
    }, 500);
  });
  statusPromise = null;
  return (await googleStatus()).connected;
}

function urlFor(kind: SheetKind, targetId: string | undefined, format: ExportFormat) {
  const r = api.reports;
  if (kind === "tracker") return r.exportTrackerUrl(format);
  const id = targetId ?? "";
  if (kind === "creators") return r.exportCampaignCreatorsUrl(id, format);
  if (kind === "posts") return r.exportCampaignPostsUrl(id, format);
  return r.exportCampaignPoaUrl(id, format);
}

/** Excel + CSV downloads and a one-way "Export to Sheet" / "Re-sync" for one export. */
export function ExportActions({
  kind,
  targetId,
  label = "Export",
  size,
  variant = "outline",
}: {
  kind: SheetKind;
  targetId?: string;
  label?: string;
  size?: "sm";
  variant?: "default" | "outline";
}) {
  const [google, setGoogle] = React.useState<GoogleStatus | null>(null);
  const [sheet, setSheet] = React.useState<SheetExport | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [pulled, setPulled] = React.useState<string | null>(null);

  React.useEffect(() => {
    let live = true;
    googleStatus().then((s) => {
      if (!live) return;
      setGoogle(s);
      if (s.enabled) {
        api.sheets
          .get(kind, targetId)
          .then((x) => live && setSheet(x))
          .catch(() => {});
      }
    });
    return () => {
      live = false;
    };
  }, [kind, targetId]);

  async function sync() {
    setBusy(true);
    setError(null);
    try {
      if (!google?.connected) {
        if (!(await connectGoogle())) {
          setError("Google wasn't connected.");
          return;
        }
        setGoogle(await googleStatus());
      }
      setSheet(await api.sheets.push(kind, targetId));
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Access revoked or expired: next click runs the connect flow again.
        statusPromise = null;
        setGoogle({ enabled: true, connected: false, email: null });
        setError("Google access expired. Click again to reconnect.");
      } else {
        setError(err instanceof ApiError ? err.message : "Sheet sync failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function pull() {
    setBusy(true);
    setError(null);
    setPulled(null);
    try {
      const r = await api.sheets.pull(targetId ?? "");
      setPulled(
        `Pulled: ${r.updated} updated, ${r.skipped_manual} kept (manual/verified), ` +
          `${r.skipped_invalid} invalid or blank, ${r.unmatched} unmatched.`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        statusPromise = null;
        setGoogle({ enabled: true, connected: false, email: null });
        setError("Google access expired. Re-sync to reconnect.");
      } else {
        setError(err instanceof ApiError ? err.message : "Pull failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <a href={urlFor(kind, targetId, "xlsx")}>
          <Button size={size} variant={variant}>
            <Download /> {label}
          </Button>
        </a>
        <a href={urlFor(kind, targetId, "csv")}>
          <Button size={size} variant="ghost">
            CSV
          </Button>
        </a>
        {google?.enabled ? (
          <Button
            size={size}
            variant="outline"
            onClick={sync}
            disabled={busy}
            title={`Overwrites the "${sheet?.tab ?? "export"}" tab each sync. Other tabs are kept.`}
          >
            <Sheet /> {busy ? "Syncing…" : sheet ? "Re-sync" : "Export to Sheet"}
          </Button>
        ) : null}
        {kind === "poa" && sheet && targetId ? (
          <Button
            size={size}
            variant="outline"
            onClick={pull}
            disabled={busy}
            title="Reads Views, Comments, Likes and Shares back from the sheet. Manual values are never overwritten."
          >
            <Download /> Pull from Sheet
          </Button>
        ) : null}
        {sheet ? (
          <a
            href={sheet.spreadsheet_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:underline"
          >
            Open sheet <ExternalLink className="size-3" />
          </a>
        ) : null}
      </div>
      {sheet?.last_synced_at ? (
        <p className="text-xs text-muted-foreground">
          Synced {formatDate(sheet.last_synced_at)}; this tab is overwritten each sync.
        </p>
      ) : null}
      {pulled ? <p className="text-xs text-muted-foreground">{pulled}</p> : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

/** "Disconnect Google" for settings: revokes and deletes the stored token. */
export function GoogleConnection() {
  const [google, setGoogle] = React.useState<GoogleStatus | null>(null);
  React.useEffect(() => {
    googleStatus().then(setGoogle);
  }, []);
  if (!google?.enabled || !google.connected) return null;
  async function disconnect() {
    await api.google.disconnect().catch(() => {});
    statusPromise = null;
    setGoogle(await googleStatus());
  }
  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border p-4 text-sm">
      <span>
        Google Sheets connected{google.email ? ` as ${google.email}` : ""}.
      </span>
      <Button size="sm" variant="outline" onClick={disconnect}>
        Disconnect Google
      </Button>
    </div>
  );
}
