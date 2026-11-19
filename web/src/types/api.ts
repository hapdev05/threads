export type PlatformId = "youtube" | "tiktok" | "facebook" | "instagram" | "threads" | string;

export interface ChannelWarning {
  code: string;
  badge: string;
  message: string;
  scope?: "job" | "channel";
  updated_at?: string;
}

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
  warnings?: ChannelWarning[];
  custom_hashtags?: string[];
  posting_schedule?: string[];
  topic_description?: string;
  extra?: Record<string, unknown>;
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
  source_kind?: "post" | "comment";
  author?: string;
  label?: string;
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
  warnings?: ChannelWarning[];
  cleared_warning_codes?: string[];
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
  sub_auto_adjust: boolean;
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
  | "generating_metadata"
  | "synthesizing"
  | "rendering"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export type GenerationBatchAction =
  | "retry_failed"
  | "pause_all"
  | "resume_paused"
  | "clear_finished";

export type GenerationStepStatus =
  | "pending"
  | "waiting"
  | "running"
  | "done"
  | "warning"
  | "skipped"
  | "error";

export interface GenerationStepDTO {
  key: string;
  label: string;
  status: GenerationStepStatus;
  detail: string;
}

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
  use_offline_normalizer?: boolean;
  use_ai_normalizer?: boolean;
  generate_high_ctr_metadata?: boolean;
  comment_mode: CommentMode;
  max_comments: number;
  voice_speed: number;
  voice_assign_mode?: VoiceAssignMode;
  bgm_enabled?: boolean;
  bgm_volume_pct?: number;
  sfx_enabled?: boolean;
  sfx_volume_pct?: number;
  total_duration_sec: number;
  video_rel_path: string;
  preview_url: string;
  generated_title?: string;
  generated_description?: string;
  generated_keywords?: string[];
  steps?: GenerationStepDTO[];
  logs?: string[];
  segments: SegmentItemDTO[];
}

export interface GeneratePayload {
  urls: string[];
  comment_mode: CommentMode;
  max_comments: number;
  voice_speed: number;
  hide_username: boolean;
  use_offline_normalizer: boolean;
  use_ai_normalizer: boolean;
  generate_high_ctr_metadata: boolean;
  require_review: boolean;
  bgm_volume_pct: number;
  sfx_volume_pct: number;
  bgm_enabled?: boolean;
  sfx_enabled?: boolean;
  layout: LayoutConfig;
}

export type VoiceAssignMode = "random" | "single";

export interface VoiceOptionDTO {
  full_id: string;
  provider: "capcut" | "edge" | "vieneu" | string;
  raw_voice: string;
  display_name: string;
  badge: string;
}

export interface VoicesCatalogDTO {
  voices: VoiceOptionDTO[];
  vieneu_installed: boolean;
  vieneu_available?: boolean;
}

export interface MediaFolderStatsDTO {
  path: string;
  exists: boolean;
  count: number;
}

export interface StudioSettingsDTO {
  ai: {
    has_gemini_api_key: boolean;
    gemini_api_key_masked: string;
    key_source: "settings" | "env" | "none";
    gemini_model: string;
    available_models: string[];
  };
  voice: {
    selected_voices: string[];
    voice_assign_mode: VoiceAssignMode;
    voice_speed: number;
    preview_voice_id: string;
    vieneu_installed: boolean;
    vieneu_available?: boolean;
    vieneu_endpoint: string;
    vieneu_clone_ref_audio: string;
    vieneu_clone_ref_text: string;
    capcut_device_json: string;
  };
  media: {
    bg_video_dir: string;
    sub_video_dir: string;
    bgm_dir: string;
    sfx_dir: string;
    bgm_enabled: boolean;
    bgm_volume_pct: number;
    sfx_enabled: boolean;
    sfx_volume_pct: number;
    stats: {
      bg_video: MediaFolderStatsDTO;
      sub_video: MediaFolderStatsDTO;
      bgm: MediaFolderStatsDTO;
      sfx: MediaFolderStatsDTO;
    };
  };
  performance: {
    max_scrape_workers: number;
    max_ai_workers: number;
    max_tts_workers: number;
    max_render_workers: number;
    prefer_nvenc: boolean;
    nvenc_available: boolean;
    hw_platform?: "darwin" | "windows" | "linux" | string;
    hw_encoder_codec?: string;
    hw_encoder_available?: boolean;
    hw_encoder_label?: string;
    output_root: string;
    resolved_output_root: string;
  };
  publishing?: {
    default_hashtags: string[];
  };
}

export interface StudioSettingsUpdatePayload {
  ai?: {
    gemini_api_key?: string;
    clear_gemini_api_key?: boolean;
    gemini_model?: string;
  };
  voice?: {
    selected_voices?: string[];
    voice_assign_mode?: VoiceAssignMode;
    voice_speed?: number;
    preview_voice_id?: string;
    vieneu_endpoint?: string;
    vieneu_clone_ref_audio?: string;
    vieneu_clone_ref_text?: string;
    capcut_device_json?: string;
  };
  media?: {
    bg_video_dir?: string;
    sub_video_dir?: string;
    bgm_dir?: string;
    sfx_dir?: string;
    bgm_enabled?: boolean;
    bgm_volume_pct?: number;
    sfx_enabled?: boolean;
    sfx_volume_pct?: number;
  };
  performance?: {
    max_scrape_workers?: number;
    max_ai_workers?: number;
    max_tts_workers?: number;
    max_render_workers?: number;
    prefer_nvenc?: boolean;
    output_root?: string;
  };
  publishing?: {
    default_hashtags?: string[];
  };
}

export interface GeminiTestResultDTO {
  ok: boolean;
  model: string;
  message: string;
}

export interface GenerateMetadataPayload {
  source_type?: "upload" | "output" | "";
  source_id?: string;
  video_filename?: string;
  title?: string;
  description?: string;
  keywords?: string[];
  prompt?: string;
  platforms?: string[];
}

export interface GeneratedMetadataDTO {
  title: string;
  description: string;
  keywords: string[];
  used_ai: boolean;
  model: string;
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
  publish_status: "pending" | "publishing" | "scheduled" | "published";
  scheduled_at?: string;
  published_links: string[];
  created_at: string;
  preview_url: string;
  selected_thumbnail_id?: string | null;
  thumbnail_url?: string;
}

export interface BrowserProviderInfo {
  id: string;
  name: string;
  supports_profile_crud: boolean;
}

export interface AccountSettingsDTO {
  browser_provider: string;
  browser_headless: boolean;
  providers: BrowserProviderInfo[];
  donut_api_host: string;
  has_donut_api_key: boolean;
  donut_api_key_masked: string;
  scanners: string[];
  platform_labels: Record<string, string>;
}

export interface BrowserProfileDTO {
  id: string;
  name: string;
  provider_id: string;
  is_running: boolean;
  proxy_label: string;
  has_proxy: boolean;
  last_launch: number | null;
  os_name: string;
  is_threads_profile?: boolean;
}

export interface ProfileNameRef {
  id: string;
  name: string;
  provider_id: string;
  is_running: boolean;
}

export interface ProfilesSnapshotDTO {
  provider_id: string;
  provider_name: string;
  supports_profile_crud: boolean;
  online: boolean;
  error: string;
  running_count: number;
  profiles: BrowserProfileDTO[];
  all_profile_names: Record<string, ProfileNameRef>;
}

export interface ScanStateDTO {
  scanning: boolean;
  provider_id: string;
  platforms: string[];
  total_profiles: number;
  completed_profiles: number;
  progress_pct: number;
  found_count: number;
  status_text: string;
  logs: string[];
  errors: string[];
  started_at: string;
  finished_at: string;
}

export interface ManualChannelPayload {
  platform: string;
  provider_id: string;
  profile_id: string;
  account_id: string;
  display_name: string;
  handle: string;
}

export interface UpdateChannelPayload {
  display_name?: string;
  handle?: string;
  custom_hashtags?: string[];
  posting_schedule?: string[];
  topic_description?: string;
}

export interface CreateProfilePayload {
  name: string;
  proxy: string;
  os_name: "macos" | "windows" | "linux";
  provider_id?: string;
}

export interface UpdateProfilePayload {
  name?: string;
  proxy?: string;
  os_name?: "macos" | "windows" | "linux";
  provider_id?: string;
}

export interface StartScanPayload {
  provider_id?: string;
  profile_ids?: string[];
  platforms: string[];
  concurrency: number;
}
