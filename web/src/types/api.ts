export type PlatformId = "youtube" | "tiktok" | "facebook" | "instagram" | "threads" | string;

export interface SocialChannel {
  uid: string;
  platform: PlatformId;
  platform_label: string;
  account_id: string;
  display_name: string;
  handle: string;
  avatar_url: string;
  profile_id: string;
  provider_id: string;
  status: string;
  last_scanned_at: string;
  supported: boolean;
  quota_exhausted?: boolean;
  quota_exhausted_at?: string;
}

export interface StoredVideo {
  source_type: "upload" | "output";
  source_id: string;
  filename: string;
  size_bytes: number;
  modified_at: string;
  preview_url: string;
}

export interface StoredThumbnail {
  thumbnail_id: string;
  filename: string;
  size_bytes: number;
  preview_url: string;
}

export type ChannelJobStatus = "queued" | "running" | "success" | "quota_exceeded" | "error";
export type PublishJobStatus = "queued" | "running" | "completed" | "partial" | "failed";

export interface JobChannelState {
  uid: string;
  platform: PlatformId;
  platform_label: string;
  display_name: string;
  handle: string;
  profile_id: string;
  provider_id: string;
  status: ChannelJobStatus;
  detail: string;
  video_link: string;
  error_code?: string;
}

export interface PublishJob {
  id: string;
  title: string;
  description: string;
  keywords: string[];
  visibility: "PUBLIC" | "PRIVATE" | "UNLISTED";
  publish_at: string | null;
  dry_run: boolean;
  source_type: "upload" | "output";
  source_id: string;
  video_name: string;
  preview_url: string;
  thumbnail_id?: string | null;
  status: PublishJobStatus;
  created_at: string;
  started_at: string;
  finished_at: string;
  channels: JobChannelState[];
  logs: string[];
  error: string;
}

export interface PublishPayload {
  source_type: "upload" | "output";
  source_id: string;
  channel_uids: string[];
  title: string;
  description: string;
  keywords: string[];
  visibility: "PUBLIC" | "PRIVATE" | "UNLISTED";
  publish_at: string | null;
  thumbnail_id?: string | null;
  dry_run: boolean;
}

export interface MetadataPreset {
  id: string;
  name: string;
  titleTemplate: string;
  description: string;
  keywords: string[];
  visibility: "PUBLIC" | "PRIVATE" | "UNLISTED";
}

export type CommentMode = "author_only" | "top_likes_no_author" | "top_likes_with_author";

export interface LayoutConfig {
  card_x_pct: number;
  card_y_pct: number;
  card_scale_pct: number;
  card_radius_px: number;
  card_theme: "light" | "dark";
  hide_username: boolean;
  sub_enabled: boolean;
  sub_x_pct: number;
  sub_y_pct: number;
  sub_w_pct: number;
  sub_h_pct: number;
  sub_radius_px: number;
  sub_fit: "cover" | "contain";
}

export interface SegmentItemDTO {
  seg_id: string;
  is_root_post: boolean;
  username: string;
  raw_text: string;
  spoken_text: string;
  enabled: boolean;
  likes: number;
  voice_id: string;
}

export type GenerationStage =
  | "queued"
  | "scraping"
  | "normalizing"
  | "awaiting_review"
  | "synthesizing"
  | "rendering"
  | "completed"
  | "failed"
  | "cancelled";

export interface GenerationJob {
  job_id: string;
  source_url: string;
  title_slug: string;
  created_at: string;
  stage: GenerationStage;
  stage_label: string;
  progress_pct: number;
  status_detail: string;
  error_message: string;
  require_review: boolean;
  comment_mode: CommentMode;
  max_comments: number;
  voice_speed: number;
  total_duration_sec: number;
  video_rel_path: string;
  preview_url: string;
  segments: SegmentItemDTO[];
}

export interface GeneratePayload {
  urls: string[];
  comment_mode: CommentMode;
  max_comments: number;
  voice_speed: number;
  hide_username: boolean;
  require_review: boolean;
  layout: LayoutConfig;
}

export interface GeneratedVideoItem {
  id: string;
  title: string;
  description: string;
  keywords: string[];
  source_url: string;
  video_rel_path: string;
  filename: string;
  size_bytes: number;
  duration_sec: number;
  publish_status: "pending" | "publishing" | "published";
  published_links: string[];
  created_at: string;
  preview_url: string;
}
