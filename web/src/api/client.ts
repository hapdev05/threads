import type {
  GeneratedVideoItem,
  GeneratePayload,
  GenerationJob,
  PublishJob,
  PublishPayload,
  SegmentItemDTO,
  SocialChannel,
  StoredThumbnail,
  StoredVideo,
} from "../types/api";

async function parseJson<T>(res: Response): Promise<T> {
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || `HTTP ${res.status}`);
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

export async function fetchGeneratedVideos(): Promise<GeneratedVideoItem[]> {
  const res = await fetch("/api/generated-videos");
  const data = await parseJson<{ videos: GeneratedVideoItem[] }>(res);
  return data.videos;
}
