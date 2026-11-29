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
  Deliverable,
  GroupRanking,
  Influencer,
  InstagramStatus,
  InstagramSyncResult,
  Metric,
  Post,
  PostMetricsResult,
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

async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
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

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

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
      request<void>(`/${name}/${id}`, { method: "DELETE" }),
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
    cities: (owner?: string) =>
      request<GroupRanking[]>(`/analytics/cities${qs({ owner })}`),
    categories: (owner?: string) =>
      request<GroupRanking[]>(`/analytics/categories${qs({ owner })}`),
    campaigns: (owner?: string) =>
      request<CampaignRanking[]>(`/analytics/campaigns${qs({ owner })}`),
  },
  ai: {
    status: () => request<AIStatus>("/ai/status"),
    generateInsights: () =>
      request<AIInsights>("/ai/insights", { method: "POST" }),
  },
  instagram: {
    status: () => request<InstagramStatus>("/instagram/status"),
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
  google: {
    status: () => request<GoogleStatus>("/integrations/google/status"),
    /** Google consent-screen URL, opened in a popup. */
    connectUrl: () =>
      request<{ auth_url: string }>("/integrations/google/connect"),
    disconnect: () =>
      request<void>("/integrations/google", { method: "DELETE" }),
  },
  sheets: {
    /** The caller's synced sheet for this export, or null if never pushed. */
    get: (kind: SheetKind, targetId?: string) =>
      request<SheetExport | null>(sheetPath(kind, targetId)),
    /** Push (first time: create) the export to Google Sheets. 409 = connect Google first. */
    push: (kind: SheetKind, targetId?: string) =>
      request<SheetExport>(sheetPath(kind, targetId), { method: "POST" }),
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
