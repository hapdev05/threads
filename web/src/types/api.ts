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

export type ChannelJobStatus = "queued" | "running" | "success" | "error";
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
