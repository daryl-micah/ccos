// Shared types mirroring the FastAPI backend (apps/api/app/schemas).

// --- Client report share links ---

export interface ShareLink {
  id: string;
  campaign_id: string;
  label: string | null;
  has_pin: boolean;
  expires_at: string | null;
  revoked_at: string | null;
  last_viewed_at: string | null;
  created_at: string;
}

export interface ShareLinkCreated extends ShareLink {
  /** Path ("/r/<token>"), returned only at creation. */
  url: string;
}

export interface PublicReportMeta {
  requires_pin: boolean;
  agency_name: string | null;
  agency_logo_url: string | null;
}

export interface PublicReport {
  agency_name: string | null;
  agency_logo_url: string | null;
  campaign: {
    name: string;
    brand: string | null;
    objective: string | null;
    status: string;
    start_date: string | null;
    end_date: string | null;
  };
  totals: Record<string, number>;
  creators: {
    name: string;
    handle: string | null;
    platform: string | null;
    followers: number | null;
    city: string | null;
    status: string;
    metrics: Record<string, number>;
  }[];
  posts: {
    creator_index: number;
    url: string;
    platform: string;
    posted_at: string | null;
    metrics: Record<string, number>;
  }[];
}

export type CampaignStatus = "draft" | "active" | "completed";

export type CampaignInfluencerStatus =
  | "planned"
  | "negotiating"
  | "confirmed"
  | "posted"
  | "completed";

export type DeliverableType =
  | "reel"
  | "story"
  | "carousel"
  | "youtube_short"
  | "youtube_video";

export type DeliverableStatus = "pending" | "posted" | "completed";

export type Platform = "instagram" | "youtube" | "other";

export type MetricSource =
  | "manual"
  | "instagram"
  | "instagram_api"
  | "youtube"
  | "firebase"
  | "appsflyer"
  | "branch"
  | "calculated";

interface Timestamped {
  id: string;
  created_at: string;
  updated_at: string;
}

export interface Campaign extends Timestamped {
  name: string;
  /** Clerk user id of the owner; null = unassigned (predates ownership). */
  owner_user_id: string | null;
  brand: string | null;
  objective: string | null;
  budget: string | null;
  status: CampaignStatus;
  start_date: string | null;
  end_date: string | null;
  notes: string | null;
}

export interface Influencer extends Timestamped {
  name: string;
  instagram_username: string | null;
  youtube_channel: string | null;
  youtube_channel_id: string | null;
  city: string | null;
  country: string | null;
  category: string | null;
  language: string | null;
  manager_name: string | null;
  email: string | null;
  phone: string | null;
  notes: string | null;
  // Tax identity (read-only here; written via api.influencers.updateTax).
  pan_last4: string | null;
  pan_status: PanStatus;
  pan_holder_name: string | null;
  gstin: string | null;
}

export type PanStatus = "missing" | "provided" | "verified";

/** Write-only: `pan` is the full PAN; the API keeps only its last 4 chars. */
export interface InfluencerTaxUpdate {
  pan?: string | null;
  pan_verified?: boolean;
  pan_holder_name?: string | null;
  gstin?: string | null;
}

export type PaymentStatus = "pending" | "paid" | "cancelled";
export type PaymentMode = "bank_transfer" | "upi" | "cheque" | "cash" | "other";
export type PaymentKind = "cash" | "barter";

// Money fields are decimal strings (exact to the paisa), never floats.
export interface Payment extends Timestamped {
  campaign_influencer_id: string;
  influencer_id: string;
  amount: string;
  tds_amount: string;
  tds_section: string | null;
  status: PaymentStatus;
  due_date: string | null;
  paid_on: string | null;
  mode: PaymentMode | null;
  reference: string | null;
  invoice_number: string | null;
  kind: PaymentKind;
  notes: string | null;
}

export type PaymentInput = Partial<
  Omit<Payment, "id" | "created_at" | "updated_at" | "influencer_id">
>;

export interface TdsSuggestion {
  section: string;
  rate: string;
  base: string;
  amount: string;
  reason: string;
  fy: string;
  caveat: string;
}

export interface CiPaymentStatus {
  campaign_influencer_id: string;
  influencer_id: string;
  influencer_name: string;
  ci_status: string;
  agreed: string | null;
  paid: string;
  scheduled: string;
  unplanned: string;
  status: "no_fee" | "unpaid" | "partial" | "paid" | "overpaid";
}

export interface FySummaryRow {
  influencer_id: string;
  influencer_name: string;
  pan_last4: string | null;
  pan_status: PanStatus;
  gstin: string | null;
  fy: string;
  gross: string;
  tds: string;
  net: string;
  payments: number;
}

export interface PendingPayouts {
  amount: string;
  creators: number;
  oldest_due_date: string | null;
  overdue: number;
}

export interface PaymentSummary {
  fy: string | null;
  rows: FySummaryRow[];
  pending: PendingPayouts;
}

export interface Agency extends Timestamped {
  name: string;
  notes: string | null;
}

export interface CampaignInfluencer extends Timestamped {
  campaign_id: string;
  influencer_id: string;
  agency_id: string | null; // null = in-house ("closed by")
  cost: string | null;
  deliverables: string | null;
  status: CampaignInfluencerStatus;
  remarks: string | null;
}

/**
 * Creator-in-campaign revenue & conversion inputs (manual, CI-level metrics).
 * A field left `null` clears that metric; omit a field to leave it unchanged.
 */
export interface CampaignInfluencerResults {
  revenue?: string | null;
  installs?: string | null;
  leads?: string | null;
  bookings?: string | null;
  purchases?: string | null;
  impressions?: string | null;
}

export interface Deliverable extends Timestamped {
  campaign_influencer_id: string;
  type: DeliverableType;
  quantity: number;
  due_date: string | null;
  posted_date: string | null;
  status: DeliverableStatus;
  link: string | null;
}

export interface Post extends Timestamped {
  campaign_influencer_id: string;
  deliverable_id: string | null;
  url: string;
  platform: Platform;
  posted_at: string | null;
  notes: string | null;
}

export interface Metric extends Timestamped {
  campaign_influencer_id: string | null;
  influencer_id: string | null;
  post_id: string | null;
  metric_name: string;
  metric_value: string;
  source: MetricSource;
  captured_at: string;
}

export interface PostMetricsResult {
  likes: number | null;
  comments: number | null;
  views: number | null;
  engagement_rate: number | null;
  engagement_rate_reach: number | null;
  followers: number | null;
  subscribers: number | null;
  posted_at: string | null;
  shares_available: boolean;
  metrics: Metric[];
}

// --- Trends / historical tracking (Phase 5) ---

export interface TrendPoint {
  captured_at: string;
  value: number;
}

export type Trends = Record<string, TrendPoint[]>;

// --- Instagram (Phase 3) ---

export interface InstagramPost {
  shortcode: string;
  likes: number;
  comments: number;
  timestamp: string;
  caption: string;
  url: string;
}

export interface InstagramSyncResult {
  username: string;
  is_private: boolean;
  followers: number;
  following: number;
  post_count: number;
  avg_likes: number;
  avg_comments: number;
  engagement_rate: number;
  engagement_rate_reach: number | null;
  posting_frequency: number;
  top_posts: InstagramPost[];
  metrics: Metric[];
}

export interface InstagramStatus {
  connected: boolean;
  username: string | null;
  source: string | null;
  /** Official creator-OAuth flow is configured and switched on. */
  official_enabled: boolean;
}

export interface InstagramConnection extends Timestamped {
  influencer_id: string;
  ig_user_id: string | null;
  username: string | null;
  status: "pending" | "active" | "expired" | "revoked";
  token_expires_at: string | null;
  last_synced_at: string | null;
  last_error: string | null;
}

export interface InstagramConnectLink {
  url: string;
  expires_at: string;
}

// --- YouTube (Phase 4) ---

export interface YouTubeStatus {
  configured: boolean;
}

export interface YouTubeVideo {
  video_id: string;
  title: string;
  url: string;
  published_at: string | null;
  views: number | null;
  likes: number | null;
  comments: number | null;
}

export interface YouTubeSyncResult {
  channel_id: string;
  title: string;
  handle: string | null;
  subscribers: number | null;
  total_views: number | null;
  video_count: number | null;
  avg_views: number;
  avg_likes: number | null;
  avg_comments: number | null;
  engagement_rate: number | null;
  engagement_rate_reach: number | null;
  upload_frequency: number;
  top_videos: YouTubeVideo[];
  metrics: Metric[];
}

// --- Analytics (Phase 6) ---

export interface CreatorRanking {
  influencer_id: string;
  name: string;
  city: string | null;
  category: string | null;
  campaigns: number;
  spend: number;
  revenue: number;
  roas: number | null;
  cpv: number | null;
  avg_engagement_rate: number | null;
  repeat_candidate: boolean;
}

export type RebookVerdict = "yes" | "maybe" | "no" | "insufficient_data";

export interface ScorecardCampaign {
  campaign_id: string;
  name: string;
  status: string;
  start_date: string | null;
  end_date: string | null;
  spend: number;
  revenue: number;
  roas: number | null;
  views: number;
  engagement_rate: number | null;
}

/** GET /analytics/creators/{id}/scorecard */
export interface CreatorScorecard extends CreatorRanking {
  views: number;
  avg_engagement_rate_reach: number | null;
  /** 0..1 share of due deliverables posted on time; null when none are due. */
  on_time_rate: number | null;
  posts_delivered: number;
  posts_committed: number;
  last_collaborated: string | null;
  latest_followers: number | null;
  org: {
    median_roas: number | null;
    median_engagement_rate: number | null;
  };
  rebook: RebookVerdict;
  reasons: string[];
  per_campaign: ScorecardCampaign[];
}

export interface GroupRanking {
  creators: number;
  spend: number;
  revenue: number;
  roas: number | null;
  cpv: number | null;
  avg_engagement_rate: number | null;
  city?: string;
  category?: string;
}

// --- Private-beta application ---

export interface BetaApplication {
  id: string;
  created_at: string;
  updated_at: string;
  status: string;
}

export interface BetaApplicationCreate {
  company_name: string;
  role?: string;
  team_size?: string;
  current_workflow?: string;
  creators_managed?: string;
  goal?: string;
  referrer?: string;
  utm_source?: string;
  utm_medium?: string;
  utm_campaign?: string;
}

// --- AI insights (Phase 8) ---

export interface AIStatus {
  configured: boolean;
  provider: string;
  model: string;
}

export interface AIRecommendation {
  question: string;
  answer: string;
}

export interface AIInsights {
  summary: string;
  insights: string[];
  recommendations: AIRecommendation[];
  model: string;
}

export interface CampaignRanking {
  campaign_id: string;
  name: string;
  status: string | null;
  creators: number;
  spend: number;
  revenue: number;
  roas: number | null;
  avg_engagement_rate: number | null;
}
