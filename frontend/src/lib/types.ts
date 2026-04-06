export type Topic = {
  id: number;
  slug: string;
  display_name: string;
  category: string | null;
  subcategory: string | null;
  status: string;
  tags: string[] | null;
  has_signals: boolean;
};

export type TopicDetail = {
  id: number;
  slug: string;
  display_name: string;
  description: string | null;
  category: string | null;
  subcategory: string | null;
  tags: string[] | null;
  status: string;
  source_config: Record<string, unknown> | null;
  first_detected: string;
  updated_at: string;
  primary_asin: string | null;
  book_note: string | null;
  book_note_updated_at: string | null;
  ai_digest: string | null;
  ai_corroboration?: Record<string, unknown> | null;
  current_ai_digest?: string | null;
  current_ai_corroboration?: Record<string, unknown> | null;
  current_corroboration?: Record<string, unknown> | null;
  current_corroboration_updated_at?: string | null;
  web_intel_alert_id: number | null;
  web_intel_summary: string | null;
};

export type Summary = {
  last_scored: string | null;
  last_scored_days_ago: number | null;
  freshness_label: string | null;
  active_topics: number;
};

export type SourceHealthSummary = {
  source_stats: Record<string, { records_today: number; records_yesterday: number; last_capture: string | null }>;
  discovery_counts: Record<string, number>;
  topic_counts: Record<string, number>;
  coverage: {
    gt_categories: number;
    yt_queries: number;
    reddit_subs: number;
    kindle_cats: number;
    ig_groups?: number;
  };
};

export type MetricPoint = {
  source: string;
  metric_name: string;
  snapshot_date: string;
  metric_value: number | null;
  metadata?: Record<string, unknown> | null;
};

export type ScorePoint = {
  score_date: string;
  composite_score: number | null;
  composite_rank: number | null;
  platform_count: number | null;
  platform_breadth_score: number | null;
  score_7d_change: number | null;
  score_30d_change: number | null;
  google_trends_velocity?: number | null;
  reddit_velocity?: number | null;
  kindle_velocity?: number | null;
};

export type DailyBriefAlert = {
  type: string;
  topic_id: number;
  headline: string;
  detail: string;
};

export type DailyBriefMetrics = {
  latest_metrics: Array<{
    topic_id: number;
    display_name: string;
    source: string;
    metric_name: string;
    metric_value: number | null;
    snapshot_date: string;
  }>;
  prior_metrics: Array<{
    topic_id: number;
    source: string;
    metric_name: string;
    metric_value: number | null;
    snapshot_date: string;
  }>;
  kindle_bsr_now: Record<number, number>;
  kindle_bsr_prior: Record<number, number>;
  latest_scores: Record<number, {
    topic_id: number;
    score_date: string;
    composite_score: number | null;
    composite_rank: number | null;
    platform_count: number | null;
    score_prior: number | null;
    score_change: number | null;
    score_change_pct: number | null;
  }>;
  latest_snapshot_dates: Record<number, string>;
  alerts: DailyBriefAlert[];
  alerted_topics: number[];
};

export type BsrTimelinePoint = {
  snapshot_date: string;
  bsr: number;
  price: number | null;
  rank_position: number | null;
};

export type KindleCategory = {
  id: number;
  amazon_node_id: string;
  category_name: string;
  parent_path?: string | null;
  category_path?: string | null;
  tracked: boolean;
};

export type KindleCategoryHistory = {
  id: number;
  category_name: string;
  amazon_node_id: string;
  days_with_data: number;
};

export type KindleCategoryStats = {
  id: number;
  category_name: string;
  amazon_node_id: string;
  tracked: boolean;
  books_tracked: number;
  books_recent: number;
  days_with_data: number;
  first_scan: string | null;
  last_scan: string | null;
};

export type TikTokHashtagGroup = {
  id: number;
  name: string;
  hashtags: string[];
  tracked: boolean;
  topic_id?: number | null;
  days_with_data?: number;
};

export type TikTokPost = {
  tiktok_id: string;
  author_id: string;
  author_name: string;
  description: string;
  play_count: number;
  digg_count: number;
  share_count: number;
  comment_count: number;
  post_date: string;
  hashtag: string;
  book_title?: string | null;
  book_author?: string | null;
};

export type TikTokBookPostSnapshot = {
  tiktok_id: string;
  author_id: string;
  author_name: string;
  description: string;
  play_count: number;
  digg_count: number;
  share_count: number;
  comment_count: number;
  post_date: string;
  snapshot_date?: string | null;
  hashtag?: string | null;
  group_id?: number | null;
  book_title?: string | null;
  book_author?: string | null;
};

export type TikTokBookDetailPost = {
  tiktok_id: string;
  author_id: string;
  author_name: string;
  description: string;
  play_count: number;
  digg_count: number;
  share_count: number;
  comment_count: number;
  post_date: string;
  snapshot_date?: string | null;
  group_id?: number | null;
  book_title?: string | null;
  book_author?: string | null;
  observation_count: number;
  oldest_observation_date: string | null;
  newest_observation_date: string | null;
  max_play_count: number;
  observations: TikTokBookPostSnapshot[];
};

export type TikTokBookMention = {
  book_title: string;
  book_author: string | null;
  post_count: number;
  total_views: number;
  first_seen: string;
  last_seen: string;
  topic_id: number | null;
};

export type KindleBookMatch = {
  id: number;
  asin: string;
  title: string;
  author: string | null;
  score: number;
};

export type TikTokBookDetailResponse = {
  mention: TikTokBookMention | null;
  posts: TikTokBookDetailPost[];
  kindle_signals: MetricPoint[];
  kindle_matches: KindleBookMatch[];
  corroboration: Record<string, unknown> | null;
  corroboration_state: string | null;
  corroboration_updated_at: string | null;
  corroboration_source_statuses: Record<string, { status: string }> | null;
  adaptation_buzz_score: number | null;
  adaptation_sample_comments: string[];
};

export type TikTokTrendingBook = {
  book_title: string;
  book_author: string | null;
  post_count: number;
  total_views: number;
  first_seen: string;
  last_seen: string;
  group_count: number;
  group_names: string[];
  group_ids: number[];
  topic_id: number | null;
  first_group_id: number;
  velocity: number;
  alert_status: string | null;
  watchlist_active: boolean;
};

export type TikTokSpikingBook = {
  book_title: string;
  book_author: string | null;
  spike_metric: string;
  current_value: number;
  avg_7d: number;
  avg_30d: number;
  improvement: number;
  velocity_ratio: number;
  group_names: string[];
  group_ids: number[];
  detected_date: string;
  alert_status: string | null;
  topic_id: number | null;
  watchlist_active: boolean;
};

export type TikTokTimelinePoint = {
  snapshot_date: string;
  post_count: number;
  avg_views: number;
  avg_likes: number;
  unique_creators: number;
  total_views: number;
  total_likes: number;
};

export type InstagramTimelinePoint = {
  snapshot_date: string;
  media_count: number;
  post_count: number;
  avg_likes: number;
  avg_comments: number;
  unique_creators: number;
  total_likes: number;
};

export type IGHeatmapGroup = {
  id: number;
  name: string;
  hashtags: string[];
  topic_id: number | null;
  media_count_7d: number | null;
  media_count_30d: number | null;
  avg_likes_7d: number | null;
  avg_likes_30d: number | null;
  post_count_7d: number | null;
  post_count_30d: number | null;
  creators_7d: number | null;
  creators_30d: number | null;
  last_scan: string | null;
  days_with_data: number | null;
  media_count_ratio: number | null;
  avg_likes_ratio: number | null;
  post_count_ratio: number | null;
  creators_ratio: number | null;
};

export type IGSpikeAlert = {
  id: number;
  group_id: number;
  group_name: string;
  topic_id: number | null;
  spike_metric: string;
  current_value: number;
  avg_7d: number;
  avg_30d: number;
  improvement: number;
  detected_date: string;
  status: string;
};

export type IGCrossPlatformSignal = {
  ig_group_id: number;
  ig_group_name: string;
  topic_id: number;
  ig_media_ratio: number | null;
  ig_likes_ratio: number | null;
  tiktok_books: Array<{
    book_title: string;
    total_views: number;
    post_count: number;
    is_spiking: boolean;
    improvement: number | null;
    spike_date: string | null;
  }>;
};

export type TikTokHashtagTimelinePoint = {
  hashtag: string;
  snapshot_date: string;
  post_count: number;
  avg_views: number;
  avg_likes: number;
  unique_creators: number;
  total_views: number;
  total_likes: number;
};

export type TikTokCreator = {
  username: string;
  nickname: string | null;
  follower_count: number;
  following_count: number;
  like_count: number;
  video_count: number;
  bio: string | null;
  post_count: number;
  total_views: number;
  first_seen: string | null;
  last_seen: string | null;
};

export type TikTokKeywordTimelinePoint = {
  snapshot_date: string;
  post_count: number;
  total_views: number;
  total_likes: number;
  total_shares: number;
  total_comments: number;
  unique_creators: number;
  avg_views: number;
  avg_likes: number;
  top_posts: Array<{ id: string; author: string; desc: string; views: number; likes: number }>;
};

export type TikTokGroupStats = {
  id: number;
  name: string;
  tracked: boolean;
  hashtags: string[];
  days_with_data: number;
  first_scan: string | null;
  last_scan: string | null;
};

export type KindleSearchResult = {
  book_id: number | null;
  asin: string | null;
  title: string;
  author: string | null;
  kindle_unlimited: boolean | null;
  alert_id: number | null;
  alert_status: string | null;
  detected_date: string | null;
  bsr_current: number | null;
  bsr_improvement: number | null;
  topic_id: number | null;
  watchlist_active: boolean | null;
  source: "kindle" | "tiktok";
  total_views: number | null;
  post_count: number | null;
  category: string | null;
};

export type KeepaSearchResult = {
  asin: string;
  title: string;
  author: string;
  image_url: string | null;
};

export type BookCategory = {
  category_id: number;
  category_name: string;
  data_points: number;
  timeline: BsrTimelinePoint[];
  note?: string | null;
  source_category_ids?: number[];
  source_node_ids?: string[];
};

export type RawBookCategory = {
  category_id: number;
  amazon_node_id: string;
  category_name: string;
  resolved_name: string | null;
  visible_in_default: boolean;
  data_points: number;
  timeline: BsrTimelinePoint[];
  note: string | null;
  category_path?: string | null;
  parent_path?: string | null;
  resolved_path?: string | null;
};

export type BookFullResponse = {
  book: {
    id: number;
    asin: string;
    title: string;
    author: string;
    price: number | null;
    kindle_unlimited: boolean | null;
    star_rating: number | null;
    review_count: number | null;
    note: string | null;
    note_updated_at: string | null;
  };
  categories: BookCategory[];
  raw_categories: RawBookCategory[];
  category_note: string | null;
  tracking_category: string | null;
  ai_digest?: string | null;
  corroboration: Record<string, unknown> | null;
  alert: {
    id: number;
    status: string;
    topic_id: number | null;
  } | null;
};

export type BookCategorySummary = {
  category_id: number;
  category_name: string;
  data_points: number;
  timeline: BsrTimelinePoint[];
};

export type UnifiedAlert = {
  id: number;
  source: string;
  alert_type: string;
  subject_type: string;
  subject_title: string;
  subject_author: string | null;
  source_ref: Record<string, unknown>;
  spike_metric: string | null;
  current_value: number | null;
  avg_7d: number | null;
  avg_30d: number | null;
  improvement: number | null;
  details: Record<string, unknown>;
  corroboration: Record<string, unknown> | null;
  topic_id: number | null;
  detected_date: string;
  status: string;
  corroboration_score: number | null;
  triage_status: string | null;
  triage_reasons: string[] | null;
  triage_source_scores: Record<string, number> | null;
  category?: string | null;
  ai_digest?: string | null;
};

export type AgentFinding = {
  id: number;
  source: string;
  subject_title: string;
  subject_author: string | null;
  corroboration_score: number | null;
  triage_status: string;
  status: string;
  triage_reasons: string[] | null;
  improvement: number | null;
  detected_date: string;
  topic_id: number | null;
  ai_digest: string | null;
  web_intel_summary?: string | null;
  asin: string | null;
  group_ids?: number[] | null;
  book_title?: string | null;
  category?: string | null;
};

export type DiscoveryConfig = {
  trend_categories: Record<string, number>;
  meta_subreddits: string[];
};

export type JobStartResponse = {
  job_id: string;
};

export type JobStatus = {
  id: string;
  label: string;
  status: string;
  returncode: number | null;
  started_at: number;
  ended_at: number | null;
  lines: string[];
  line_count: number;
  command_index: number;
  command_total: number;
  stage: string | null;
  progress_current: number | null;
  progress_total: number | null;
  progress_message: string | null;
  eta_seconds: number | null;
};

export type TimeMachineTopic = {
  topic_id: number;
  name: string;
  genre: string;
  inflection: string;
  inflection_date: string;
  start_date?: string;
  kindle_min_date: string | null;
  kindle_max_date: string | null;
  sources: string[];
};

export type TimeMachineContext = {
  meta: { name: string; genre: string; inflection: string; inflection_date: string };
  date_range: { min: string | null; max: string | null };
  kindle_categories: Array<{ cat_id: string; cat_name: string; n: number }>;
  notable_dates: Array<{ date: string; label: string; type: string }>;
};

export type TimeMachineBsr = {
  overall: Array<{ snapshot_date: string; best_bsr: number }>;
  by_category: Array<{ cat_name: string; snapshot_date: string; bsr: number }>;
  review_counts: Array<{ snapshot_date: string; metric_name: string; metric_value: number }>;
  spike: {
    bsr_current: number;
    bsr_7d_avg: number;
    bsr_30d_avg: number;
    bsr_improvement: number;
  } | null;
};

export type TimeMachineSignals = {
  metrics: MetricPoint[];
  velocities: Record<string, Record<string, number>>;
  composite: {
    composite_score: number;
    platform_count: number;
    platform_breadth_score: number;
  };
};
