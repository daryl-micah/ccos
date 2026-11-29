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
  Influencer,
  InstagramConnectLink,
  InstagramConnection,
  InstagramStatus,
  InstagramSyncResult,
  Metric,
  Post,
  PostMetricsResult,
  ShareLink,
  ShareLinkCreated,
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
    scorecard: (influencerId: string) =>
      request<CreatorScorecard>(`/analytics/creators/${influencerId}/scorecard`),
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
      request<void>(`/instagram/connections/${id}`, { method: "DELETE" }),
  },
  youtube: {
    status: () => request<YouTubeStatus>("/youtube/status"),
  },
  reports: {
    /** Direct download URL for a campaign's full Excel workbook. */
    exportCampaignUrl: (campaignId: string) =>
      `${BASE_URL}/export/campaigns/${campaignId}`,
    /** Single 'POA - Supply' sheet (one row per live post, master-tracker layout). */
    exportCampaignPoaUrl: (campaignId: string) =>
      `${BASE_URL}/export/campaigns/${campaignId}/poa`,
    /** Campaign-wise creators Excel. */
    exportCampaignCreatorsUrl: (campaignId: string) =>
      `${BASE_URL}/export/campaigns/${campaignId}/creators`,
    /** Campaign-wise posts Excel. */
    exportCampaignPostsUrl: (campaignId: string) =>
      `${BASE_URL}/export/campaigns/${campaignId}/posts`,
    /** Overall campaigns tracker Excel (all campaigns). */
    exportTrackerUrl: () => `${BASE_URL}/export/tracker`,
    /** One creator's cross-campaign scorecard Excel. */
    exportCreatorScorecardUrl: (influencerId: string) =>
      `${BASE_URL}/export/creators/${influencerId}/scorecard`,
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
      request<void>(`/share-links/${linkId}`, { method: "DELETE" }),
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
};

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
