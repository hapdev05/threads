import type {
  AccountSettingsDTO,
  BrowserProfileDTO,
  CreateProfilePayload,
  UpdateChannelPayload,
  UpdateProfilePayload,
  GeminiTestResultDTO,
  GeneratedMetadataDTO,
  GeneratedVideoItem,
  GenerateMetadataPayload,
  GeneratePayload,
  GenerationBatchAction,
  GenerationJob,
  ManualChannelPayload,
  ProfilesSnapshotDTO,
  PublishJob,
  PublishPayload,
  ScanStateDTO,
  SegmentItemDTO,
  SocialChannel,
  StartScanPayload,
  StoredThumbnail,
  StoredVideo,
  StudioSettingsDTO,
  StudioSettingsUpdatePayload,
  VoicesCatalogDTO,
} from "../types/api";

export class ApiRequestError extends Error {
  status: number;
  errorCode: string;

  constructor(message: string, status: number, errorCode = "") {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.errorCode = errorCode;
  }
}

async function parseJson<T>(res: Response): Promise<T> {
  const data = await res.json();
  if (!res.ok) {
    throw new ApiRequestError(
      data?.error || `HTTP ${res.status}`,
      res.status,
      typeof data?.error_code === "string" ? data.error_code : ""
    );
  }
  return data as T;
}

export async function fetchChannels(): Promise<{
  channels: SocialChannel[];
  supported_platforms: string[];
}> {
  const res = await fetch("/api/channels");
  return parseJson(res);
}

export async function fetchOutputs(): Promise<StoredVideo[]> {
  const res = await fetch("/api/outputs");
  const data = await parseJson<{ files: StoredVideo[] }>(res);
  return data.files;
}

export async function fetchOutputThumbnails(sourceId: string): Promise<StoredThumbnail[]> {
  const res = await fetch(`/api/outputs/thumbnails?source_id=${encodeURIComponent(sourceId)}`);
  const data = await parseJson<{ thumbnails: StoredThumbnail[] }>(res);
  return data.thumbnails;
}

export async function fetchJobs(): Promise<PublishJob[]> {
  const res = await fetch("/api/jobs");
  const data = await parseJson<{ jobs: PublishJob[] }>(res);
  return data.jobs;
}

export function uploadVideoWithProgress(
  file: File,
  onProgress: (percent: number) => void
): Promise<StoredVideo> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/uploads");

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable) {
        onProgress(Math.round((evt.loaded / evt.total) * 100));
      }
    };

    xhr.onload = () => {
      try {
        const data = JSON.parse(xhr.responseText);
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(data.video as StoredVideo);
        } else {
          reject(new Error(data?.error || `Upload thất bại (${xhr.status})`));
        }
      } catch {
        reject(new Error(`Upload thất bại (${xhr.status})`));
      }
    };

    xhr.onerror = () => reject(new Error("Lỗi kết nối khi upload video."));

    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export async function uploadThumbnail(
  file: Blob,
  filename = "thumbnail.png"
): Promise<StoredThumbnail> {
  const form = new FormData();
  form.append("file", file, filename);
  const res = await fetch("/api/thumbnails", {
    method: "POST",
    body: form,
  });
  const data = await parseJson<{ thumbnail: StoredThumbnail }>(res);
  return data.thumbnail;
}

export async function submitPublishJob(payload: PublishPayload): Promise<PublishJob> {
  const res = await fetch("/api/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ job: PublishJob }>(res);
  return data.job;
}

export async function retryPublishJob(jobId: string, includeQuota = false): Promise<PublishJob> {
  const qs = includeQuota ? "?include_quota=1" : "";
  const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/retry${qs}`, {
    method: "POST",
  });
  const data = await parseJson<{ job: PublishJob }>(res);
  return data.job;
}

export async function submitGenerateJobs(payload: GeneratePayload): Promise<GenerationJob[]> {
  const res = await fetch("/api/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ jobs: GenerationJob[] }>(res);
  return data.jobs;
}

export async function fetchGenerateJobs(): Promise<GenerationJob[]> {
  const res = await fetch("/api/generate/jobs");
  const data = await parseJson<{ jobs: GenerationJob[] }>(res);
  return data.jobs;
}

export async function approveGenerateJob(
  jobId: string,
  segments?: Pick<SegmentItemDTO, "seg_id" | "spoken_text" | "enabled">[]
): Promise<GenerationJob> {
  const res = await fetch(`/api/generate/jobs/${encodeURIComponent(jobId)}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ segments }),
  });
  const data = await parseJson<{ job: GenerationJob }>(res);
  return data.job;
}

export async function cancelGenerateJob(jobId: string): Promise<GenerationJob> {
  const res = await fetch(`/api/generate/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
  const data = await parseJson<{ job: GenerationJob }>(res);
  return data.job;
}

export async function pauseGenerateJob(jobId: string): Promise<GenerationJob> {
  const res = await fetch(`/api/generate/jobs/${encodeURIComponent(jobId)}/pause`, {
    method: "POST",
  });
  const data = await parseJson<{ job: GenerationJob }>(res);
  return data.job;
}

export async function resumeGenerateJob(
  jobId: string,
  fromScratch = false
): Promise<GenerationJob> {
  const res = await fetch(`/api/generate/jobs/${encodeURIComponent(jobId)}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ from_scratch: fromScratch }),
  });
  const data = await parseJson<{ job: GenerationJob }>(res);
  return data.job;
}

export async function deleteGenerateJob(jobId: string): Promise<void> {
  const res = await fetch(`/api/generate/jobs/${encodeURIComponent(jobId)}`, {
    method: "DELETE",
  });
  await parseJson<{ ok: boolean }>(res);
}

export async function batchGenerateJobs(action: GenerationBatchAction): Promise<{
  ok: boolean;
  action: string;
  affected: number;
  jobs: GenerationJob[];
}> {
  const res = await fetch("/api/generate/jobs/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
  return parseJson(res);
}

export async function fetchGeneratedVideos(): Promise<GeneratedVideoItem[]> {
  const res = await fetch("/api/generated-videos");
  const data = await parseJson<{ videos: GeneratedVideoItem[] }>(res);
  return data.videos;
}

export async function deleteGeneratedVideo(videoRelPath: string): Promise<{
  ok: boolean;
  video_rel_path: string;
  deleted_project_dir: string;
  deleted_job_id: string;
}> {
  const res = await fetch(
    `/api/generated-videos?video_rel_path=${encodeURIComponent(videoRelPath)}`,
    { method: "DELETE" }
  );
  return parseJson(res);
}

export async function updateGeneratedVideoThumbnail(
  videoRelPath: string,
  thumbnailId: string | null
): Promise<{
  ok: boolean;
  selected_thumbnail_id: string | null;
  thumbnail_url: string;
}> {
  const res = await fetch("/api/generated-videos/thumbnail", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      video_rel_path: videoRelPath,
      thumbnail_id: thumbnailId ?? "",
    }),
  });
  return parseJson(res);
}

export async function generateAiMetadata(
  payload: GenerateMetadataPayload
): Promise<GeneratedMetadataDTO> {
  const res = await fetch("/api/ai/generate-metadata", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ metadata: GeneratedMetadataDTO }>(res);
  return data.metadata;
}

// --- Accounts, Browser Profiles & Multi-Threaded Channel Scanning APIs ---

export async function fetchAccountSettings(): Promise<AccountSettingsDTO> {
  const res = await fetch("/api/accounts/settings");
  return parseJson<AccountSettingsDTO>(res);
}

export async function updateAccountSettings(payload: {
  browser_provider?: string;
  donut_api_host?: string;
  donut_api_key?: string;
  clear_donut_api_key?: boolean;
}): Promise<{
  settings: AccountSettingsDTO;
  profiles_snapshot: ProfilesSnapshotDTO;
}> {
  const res = await fetch("/api/accounts/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}

export async function fetchProfiles(providerId?: string): Promise<ProfilesSnapshotDTO> {
  const qs = providerId ? `?provider_id=${encodeURIComponent(providerId)}` : "";
  const res = await fetch(`/api/profiles${qs}`);
  return parseJson<ProfilesSnapshotDTO>(res);
}

export async function createBrowserProfile(
  payload: CreateProfilePayload
): Promise<BrowserProfileDTO> {
  const res = await fetch("/api/profiles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ profile: BrowserProfileDTO }>(res);
  return data.profile;
}

export async function updateBrowserProfile(
  profileId: string,
  payload: UpdateProfilePayload
): Promise<BrowserProfileDTO> {
  const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ profile: BrowserProfileDTO }>(res);
  return data.profile;
}

export async function startBrowserProfile(
  profileId: string,
  options?: { provider_id?: string; open_url?: string; headless?: boolean }
): Promise<{
  ok: boolean;
  profile: BrowserProfileDTO;
  opened_url: string;
  browser_headless: boolean;
  restarted_headed?: boolean;
}> {
  const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options || {}),
  });
  return parseJson(res);
}

export async function killBrowserProfile(
  profileId: string,
  providerId?: string
): Promise<{ ok: boolean; profile: BrowserProfileDTO }> {
  const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}/kill`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(providerId ? { provider_id: providerId } : {}),
  });
  return parseJson(res);
}

export async function deleteBrowserProfile(
  profileId: string,
  options?: { provider_id?: string; delete_channels?: boolean }
): Promise<{ ok: boolean; removed_channels: number }> {
  const params = new URLSearchParams();
  if (options?.provider_id) params.set("provider_id", options.provider_id);
  if (options?.delete_channels) params.set("delete_channels", "1");
  const qs = params.toString() ? `?${params.toString()}` : "";
  const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}${qs}`, {
    method: "DELETE",
  });
  return parseJson(res);
}

export async function openThreadsLoginSession(): Promise<{
  ok: boolean;
  profile: BrowserProfileDTO;
  browser_headless: boolean;
  restarted_headed?: boolean;
  message: string;
}> {
  const res = await fetch("/api/profiles/threads-login", {
    method: "POST",
  });
  return parseJson(res);
}

export async function createManualChannel(
  payload: ManualChannelPayload
): Promise<SocialChannel> {
  const res = await fetch("/api/channels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ channel: SocialChannel }>(res);
  return data.channel;
}

export async function updateChannelSettings(
  uid: string,
  payload: UpdateChannelPayload
): Promise<SocialChannel> {
  const res = await fetch(`/api/channels/${encodeURIComponent(uid)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ channel: SocialChannel }>(res);
  return data.channel;
}

export async function deleteChannel(uid: string): Promise<void> {
  const res = await fetch(`/api/channels/${encodeURIComponent(uid)}`, {
    method: "DELETE",
  });
  await parseJson(res);
}

export async function bulkDeleteChannels(uids: string[]): Promise<number> {
  const res = await fetch("/api/channels/bulk-delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ uids }),
  });
  const data = await parseJson<{ ok: boolean; removed: number }>(res);
  return data.removed;
}

export async function clearChannelQuota(uid: string): Promise<SocialChannel> {
  const res = await fetch(`/api/channels/${encodeURIComponent(uid)}/clear-quota`, {
    method: "POST",
  });
  const data = await parseJson<{ ok: boolean; channel: SocialChannel }>(res);
  return data.channel;
}

export async function clearChannelWarning(uid: string, code?: string): Promise<SocialChannel> {
  const res = await fetch(`/api/channels/${encodeURIComponent(uid)}/clear-warning`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(code ? { code } : {}),
  });
  const data = await parseJson<{ ok: boolean; channel: SocialChannel }>(res);
  return data.channel;
}

export async function fetchScanState(): Promise<ScanStateDTO> {
  const res = await fetch("/api/channels/scan");
  const data = await parseJson<{ scan: ScanStateDTO }>(res);
  return data.scan;
}

export async function startChannelScan(
  payload: StartScanPayload
): Promise<ScanStateDTO> {
  const res = await fetch("/api/channels/scan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await parseJson<{ scan: ScanStateDTO }>(res);
  return data.scan;
}

// --- Studio Settings, Voices Catalog & Clone Sample APIs ---

export async function fetchStudioSettings(): Promise<StudioSettingsDTO> {
  const res = await fetch("/api/settings");
  return parseJson<StudioSettingsDTO>(res);
}

export async function updateStudioSettings(
  payload: StudioSettingsUpdatePayload
): Promise<StudioSettingsDTO> {
  const res = await fetch("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJson<StudioSettingsDTO>(res);
}

export async function testGeminiConnection(payload?: {
  api_key?: string;
  model?: string;
}): Promise<GeminiTestResultDTO> {
  const res = await fetch("/api/settings/test-gemini", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
  });
  return parseJson<GeminiTestResultDTO>(res);
}

export async function uploadCloneSample(file: File): Promise<{
  path: string;
  filename: string;
  size_bytes: number;
}> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch("/api/settings/clone-sample", {
    method: "POST",
    body: form,
  });
  const data = await parseJson<{ sample: { path: string; filename: string; size_bytes: number } }>(
    res
  );
  return data.sample;
}

export async function fetchVoices(): Promise<VoicesCatalogDTO> {
  const res = await fetch("/api/voices");
  return parseJson<VoicesCatalogDTO>(res);
}

export async function previewVoiceAudio(
  payload: {
    text: string;
    voice_id: string;
    speed?: number;
  },
  signal?: AbortSignal
): Promise<string> {
  const res = await fetch("/api/voices/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const errData = (await res.json()) as { error?: string };
      if (errData?.error) msg = errData.error;
    } catch {
      // Ignore parse error
    }
    throw new ApiRequestError(msg, res.status);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}
