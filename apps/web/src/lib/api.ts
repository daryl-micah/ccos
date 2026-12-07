import type {
  Agency,
  AIInsights,
  AIStatus,
  BetaApplication,
  BetaApplicationCreate,
  Campaign,
  CampaignInfluencer,
  CampaignInfluencerResults,
  CampaignRanking,
  CreatorRanking,
  CreatorScorecard,
  Deliverable,
  GroupRanking,
  CiPaymentStatus,
  Influencer,
  InstagramConnectLink,
  InstagramConnection,
  InfluencerTaxUpdate,
  InstagramStatus,
  InstagramSyncResult,
  Metric,
  Payment,
  PaymentInput,
  PaymentKind,
  PaymentSummary,
  PendingPayouts,
  Post,
  PostMetricsResult,
  ShareLink,
  ShareLinkCreated,
  TdsSuggestion,
  Trends,
  YouTubeStatus,
  YouTubeSyncResult,
} from "./types";

// Relative by default so browser requests hit the Next BFF (same origin), which
// proxies /api/v1/* to the FastAPI backend. See apps/web/next.config.ts.
const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "/api/v1";

class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function fetchOk(
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore parse errors
    }
    throw new ApiError(res.status, detail);
  }

  return res;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  return (await fetchOk(path, options)).json() as Promise<T>;
}

/** For 204 No Content endpoints (DELETE): there is no body to parse. */
async function requestVoid(path: string, options: RequestInit = {}): Promise<void> {
  await fetchOk(path, options);
}

// Empty strings are dropped on purpose: "" means "no filter" (e.g. `?owner=` in the URL = all owners).
function qs(params: Record<string, string | number | undefined | null>): string {
  const entries = Object.entries(params).filter(
    ([, v]) => v !== undefined && v !== null && v !== "",
  );
  if (entries.length === 0) return "";
  const sp = new URLSearchParams();
  for (const [k, v] of entries) sp.set(k, String(v));
  return `?${sp.toString()}`;
}

/** Build a typed CRUD resource client. */
function resource<T, C, U>(name: string) {
  return {
    list: (params: Record<string, string | number | undefined | null> = {}) =>
      request<T[]>(`/${name}${qs(params)}`),
    get: (id: string) => request<T>(`/${name}/${id}`),
    create: (data: C) =>
      request<T>(`/${name}`, { method: "POST", body: JSON.stringify(data) }),
    update: (id: string, data: U) =>
      request<T>(`/${name}/${id}`, {
        method: "PATCH",
        body: JSON.stringify(data),
      }),
    remove: (id: string) =>
      requestVoid(`/${name}/${id}`, { method: "DELETE" }),
  };
}

export const api = {
  campaigns: Object.assign(
    resource<Campaign, Partial<Campaign>, Partial<Campaign>>("campaigns"),
    {
      /** Recompute derived KPIs for every creator in the campaign. */
      recomputeMetrics: (id: string) =>
        request<Metric[]>(`/campaigns/${id}/recompute-metrics`, {
          method: "POST",
        }),
      /** Soft-deleted campaigns, most recently archived first. */
      listArchived: () => request<Campaign[]>(`/campaigns/archived`),
      /** Reverse a soft delete, restoring the campaign and its creators/posts. */
      restore: (id: string) =>
        request<Campaign>(`/campaigns/${id}/restore`, { method: "POST" }),
      /** Import an agency's creator list (name/contact/handle) into the campaign. */
      importRoster: async (
        campaignId: string,
        file: File,
        agencyId: string | null,
      ): Promise<RosterImportResult> => {
        const body = new FormData();
        body.append("file", file);
        if (agencyId) body.append("agency_id", agencyId);
        const res = await fetch(
          `${BASE_URL}/campaigns/${campaignId}/import-roster`,
          { method: "POST", body },
        );
        if (!res.ok) {
          let detail = res.statusText;
          try {
            detail = (await res.json()).detail ?? detail;
          } catch {
            // ignore
          }
          throw new ApiError(res.status, detail);
        }
        return res.json() as Promise<RosterImportResult>;
      },
    },
  ),
  applications: {
    submit: (data: BetaApplicationCreate) =>
      request<BetaApplication>("/applications", {
        method: "POST",
        body: JSON.stringify(data),
      }),
    getMine: () => request<BetaApplication>("/applications/me"),
  },
  agencies: resource<Agency, Partial<Agency>, Partial<Agency>>("agencies"),
  influencers: Object.assign(
    resource<Influencer, Partial<Influencer>, Partial<Influencer>>(
      "influencers",
    ),
    {
      /** Collect Instagram profile + recent-post stats (Phase 3). */
      syncInstagram: (id: string, maxPosts = 30) =>
        request<InstagramSyncResult>(
          `/influencers/${id}/sync-instagram?max_posts=${maxPosts}`,
          { method: "POST" },
        ),
      /** Collect YouTube channel + recent-video stats (Phase 4). */
      syncYouTube: (id: string, maxVideos = 30) =>
        request<YouTubeSyncResult>(
          `/influencers/${id}/sync-youtube?max_videos=${maxVideos}`,
          { method: "POST" },
        ),
      /** Historical time series of influencer-scoped metrics (Phase 5). */
      trends: (id: string, days = 180, source?: string) =>
        request<Trends>(
          `/influencers/${id}/trends${qs({ days, source })}`,
        ),
      /** Set PAN (only last 4 kept server-side), verification and GSTIN. Admin. */
      updateTax: (id: string, data: InfluencerTaxUpdate) =>
        request<Influencer>(`/influencers/${id}/tax`, {
          method: "PATCH",
          body: JSON.stringify(data),
        }),
    },
  ),
  // Ledger only: rows/writes need an org admin (403 otherwise); totals don't.
  // `remove` is a 204 with no body, so callers never read its result.
  payments: Object.assign(
    resource<Payment, PaymentInput, PaymentInput>("payments"),
    {
      summary: (params: { fy?: string; influencer_id?: string } = {}) =>
        request<PaymentSummary>(`/payments/summary${qs(params)}`),
      ciStatus: (params: {
        campaign_id?: string;
        campaign_influencer_id?: string;
      }) => request<CiPaymentStatus[]>(`/payments/ci-status${qs(params)}`),
      tdsSuggestion: (params: {
        campaign_influencer_id: string;
        amount: string;
        paid_on?: string;
        kind?: PaymentKind;
        payment_id?: string;
      }) => request<TdsSuggestion>(`/payments/tds-suggestion${qs(params)}`),
    },
  ),
  campaignInfluencers: Object.assign(
    resource<
      CampaignInfluencer,
      Partial<CampaignInfluencer>,
      Partial<CampaignInfluencer>
    >("campaign-influencers"),
    {
      /** Recompute derived KPIs; returns the calculated metric rows. */
      recomputeMetrics: (id: string) =>
        request<Metric[]>(`/campaign-influencers/${id}/recompute-metrics`, {
          method: "POST",
        }),
      /**
       * Upsert creator-level revenue & conversion inputs and recompute KPIs.
       * Returns every CI-level metric (manual results + derived) after the save.
       */
      setResults: (id: string, data: CampaignInfluencerResults) =>
        request<Metric[]>(`/campaign-influencers/${id}/results`, {
          method: "PUT",
          body: JSON.stringify(data),
        }),
    },
  ),
  deliverables: resource<
    Deliverable,
    Partial<Deliverable>,
    Partial<Deliverable>
  >("deliverables"),
  posts: Object.assign(
    resource<Post, Partial<Post>, Partial<Post>>("posts"),
    {
      /** Fetch a live post's stats (likes, comments, views, ER%) from Instagram. */
      syncMetrics: (id: string) =>
        request<PostMetricsResult>(`/posts/${id}/sync-metrics`, {
          method: "POST",
        }),
    },
  ),
  metrics: resource<Metric, Partial<Metric>, Partial<Metric>>("metrics"),
  // `owner` is a Clerk user id, or "unassigned"; omit for all owners.
  analytics: {
    creators: (owner?: string) =>
      request<CreatorRanking[]>(`/analytics/creators${qs({ owner })}`),
    scorecard: (influencerId: string) =>
      request<CreatorScorecard>(`/analytics/creators/${influencerId}/scorecard`),
    cities: (owner?: string) =>
      request<GroupRanking[]>(`/analytics/cities${qs({ owner })}`),
    categories: (owner?: string) =>
      request<GroupRanking[]>(`/analytics/categories${qs({ owner })}`),
    campaigns: (owner?: string) =>
      request<CampaignRanking[]>(`/analytics/campaigns${qs({ owner })}`),
    pendingPayouts: (owner?: string) =>
      request<PendingPayouts>(`/analytics/pending-payouts${qs({ owner })}`),
  },
  ai: {
    status: () => request<AIStatus>("/ai/status"),
    generateInsights: () =>
      request<AIInsights>("/ai/insights", { method: "POST" }),
  },
  instagram: {
    status: () => request<InstagramStatus>("/instagram/status"),
    connections: (influencerId: string) =>
      request<InstagramConnection[]>(
        `/instagram/connections${qs({ influencer_id: influencerId })}`,
      ),
    /** Single-use, 7-day link the creator opens to authorize their account. */
    createConnectLink: (influencerId: string) =>
      request<InstagramConnectLink>("/instagram/connect-links", {
        method: "POST",
        body: JSON.stringify({ influencer_id: influencerId }),
      }),
    disconnect: (id: string) =>
      requestVoid(`/instagram/connections/${id}`, { method: "DELETE" }),
  },
  youtube: {
    status: () => request<YouTubeStatus>("/youtube/status"),
  },
  reports: {
    /** Direct download URL for a campaign's full Excel workbook. */
    exportCampaignUrl: (campaignId: string) =>
      `${BASE_URL}/export/campaigns/${campaignId}`,
    /** Single 'POA - Supply' sheet (one row per live post, master-tracker layout). */
    exportCampaignPoaUrl: (campaignId: string, format: ExportFormat = "xlsx") =>
      `${BASE_URL}/export/campaigns/${campaignId}/poa?format=${format}`,
    /** Campaign-wise creators Excel. */
    exportCampaignCreatorsUrl: (campaignId: string, format: ExportFormat = "xlsx") =>
      `${BASE_URL}/export/campaigns/${campaignId}/creators?format=${format}`,
    /** Campaign-wise posts Excel. */
    exportCampaignPostsUrl: (campaignId: string, format: ExportFormat = "xlsx") =>
      `${BASE_URL}/export/campaigns/${campaignId}/posts?format=${format}`,
    /** Overall campaigns tracker Excel (all campaigns). */
    exportTrackerUrl: (format: ExportFormat = "xlsx") =>
      `${BASE_URL}/export/tracker?format=${format}`,
    /** One creator's cross-campaign scorecard Excel. */
    exportCreatorScorecardUrl: (influencerId: string) =>
      `${BASE_URL}/export/creators/${influencerId}/scorecard`,
    /**
     * Download the accountant CSV for a FY (e.g. "2025-26"). Fetched (not a
     * bare link) so a 403/422 surfaces as an error instead of a broken file.
     */
    downloadPaymentsCsv: async (fy: string): Promise<void> => {
      const res = await fetch(`${BASE_URL}/export/payments.csv${qs({ fy })}`, {
        cache: "no-store",
      });
      if (!res.ok) {
        let detail = res.statusText;
        try {
          detail = (await res.json()).detail ?? detail;
        } catch {
          // ignore
        }
        throw new ApiError(res.status, detail);
      }
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `payments-FY-${fy}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    },
    /** Upload a CSV/Excel file to bulk-create influencers. */
    importInfluencers: async (file: File): Promise<ImportResult> => {
      const body = new FormData();
      body.append("file", file);
      const res = await fetch(`${BASE_URL}/import/influencers`, {
        method: "POST",
        body,
      });
      if (!res.ok) {
        let detail = res.statusText;
        try {
          detail = (await res.json()).detail ?? detail;
        } catch {
          // ignore
        }
        throw new ApiError(res.status, detail);
      }
      return res.json() as Promise<ImportResult>;
    },
    /** Bulk-create influencers from a pasted list of profile links. */
    importInfluencerLinks: async (links: string): Promise<LinksImportResult> => {
      const res = await fetch(`${BASE_URL}/import/influencers/links`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ links }),
      });
      if (!res.ok) {
        let detail = res.statusText;
        try {
          detail = (await res.json()).detail ?? detail;
        } catch {
          // ignore
        }
        throw new ApiError(res.status, detail);
      }
      return res.json() as Promise<LinksImportResult>;
    },
  },
  shareLinks: {
    list: (campaignId: string) =>
      request<ShareLink[]>(`/campaigns/${campaignId}/share-links`),
    /** The returned url is shown once; only its hash is stored. */
    create: (
      campaignId: string,
      data: { pin?: string; expires_in_days?: number; label?: string },
    ) =>
      request<ShareLinkCreated>(`/campaigns/${campaignId}/share-links`, {
        method: "POST",
        body: JSON.stringify(data),
      }),
    /** 204: resolves to undefined. */
    revoke: (linkId: string) =>
      requestVoid(`/share-links/${linkId}`, { method: "DELETE" }),
  },
  // Anonymous share-link viewer. Plain fetch, not request(): callers branch on
  // 401 (PIN) / 404 / 429 rather than catching ApiError.
  publicReports: {
    meta: (token: string) =>
      fetch(`${BASE_URL}/public/reports/${encodeURIComponent(token)}`, {
        cache: "no-store",
      }),
    report: (token: string, pin?: string) =>
      fetch(`${BASE_URL}/public/reports/${encodeURIComponent(token)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pin ? { pin } : {}),
        cache: "no-store",
      }),
  },
  google: {
    status: () => request<GoogleStatus>("/integrations/google/status"),
    /** Google consent-screen URL, opened in a popup. */
    connectUrl: () =>
      request<{ auth_url: string }>("/integrations/google/connect"),
    disconnect: () =>
      requestVoid("/integrations/google", { method: "DELETE" }),
  },
  sheets: {
    /** The caller's synced sheet for this export, or null if never pushed. */
    get: (kind: SheetKind, targetId?: string) =>
      request<SheetExport | null>(sheetPath(kind, targetId)),
    /** Push (first time: create) the export to Google Sheets. 409 = connect Google first. */
    push: (kind: SheetKind, targetId?: string) =>
      request<SheetExport>(sheetPath(kind, targetId), { method: "POST" }),
    /** Read views/comments/likes/shares back from the pushed POA tab (manual values win). */
    pull: (targetId: string) =>
      request<SheetPullResult>(`/export/sheets/poa/${targetId}/pull`, { method: "POST" }),
  },
};

function sheetPath(kind: SheetKind, targetId?: string): string {
  return targetId ? `/export/sheets/${kind}/${targetId}` : `/export/sheets/${kind}`;
}

export type ExportFormat = "xlsx" | "csv";

export type SheetKind = "creators" | "posts" | "poa" | "tracker";

export interface GoogleStatus {
  enabled: boolean;
  connected: boolean;
  email: string | null;
}

export interface SheetExport {
  kind: SheetKind;
  target_id: string | null;
  spreadsheet_id: string;
  spreadsheet_url: string;
  tab: string;
  last_synced_at: string | null;
  row_count: number;
}

export interface SheetPullResult {
  updated: number;
  skipped_manual: number;
  skipped_invalid: number;
  unmatched: number;
}

export interface ImportResult {
  created: number;
  created_influencers: Influencer[];
}

export interface LinksImportResult {
  created: number;
  created_influencers: Influencer[];
  skipped: string[];
}

export interface RosterImportResult {
  linked: number;
  skipped: number;
  created: number;
  created_influencers: Influencer[];
}

export { ApiError };
