export type Row = Record<string, unknown>;
export interface ChartData {
  wide?: boolean;
  height?: number;
  mobileHeight?: number;
  dataScope?: string;
  highlights?: { label: string; value: string }[];
  title: string;
  option: Record<string, unknown>;
  insight?: {
    headline: string;
    meaning?: string;
    action?: string;
    observations: string[];
    metrics: { label: string; value: string }[];
    context?: string;
  };
  data?: Row[];
  legend?: { label: string; color: string }[];
}
export interface Analysis {
  as_of?: string;
  module: string;
  sample: { accounts: number; videos: number };
  charts: ChartData[];
  tables: Record<string, Row[]>;
  notes: string[];
  findings?: string[];
  text_indexed?: boolean;
  text_metric?: "count" | "per_1000";
  text_sources?: { source: "comments" | "danmaku"; stored_records: number; covered_videos: number; platform_events: number | null; platform_positive_without_text: number; platform_zero_without_text: number; valid_progress_records?: number; excluded_progress_records?: number }[];
  metrics?: {
    accounts: number;
    videos: number;
    views: number | null;
    engagement: number | null;
    engagement_n: number;
    median_views: number | null;
    median_duration: number | null;
    earliest_published: string | null;
    latest_published: string | null;
    comments: number;
    danmaku: number;
    comment_videos: number;
    danmaku_videos: number;
  };
  test?: {
    n: number;
    coefficient: number | null;
    p_value: number | null;
    method: string;
    x: string;
    y: string;
  };
  text_counts?: { comments: number; danmaku: number };
  quality?: Record<string, number | boolean>;
  viral_threshold?: number | null;
}
export interface Options {
  accounts?: { id: string; name: string }[];
  games: string[];
  categories: string[];
  category_ids?: string[];
  metrics: Record<string, string>;
  account_metrics: Record<string, string>;
}
export interface PageData {
  items: Row[];
  total: number;
  page: number;
  page_size: number;
}
