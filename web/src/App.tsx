import { useCallback, useEffect, useState } from "react";
import { Clapperboard, Moon, Sun } from "lucide-react";
import {
  fetchChannels,
  fetchJobs,
  fetchOutputs,
  retryPublishJob,
  submitPublishJob,
} from "./api/client";
import { ChannelSelector } from "./components/ChannelSelector";
import { JobQueuePanel } from "./components/JobQueuePanel";
import { MetadataForm } from "./components/MetadataForm";
import { VideoPicker } from "./components/VideoPicker";
import type {
  MetadataPreset,
  PublishJob,
  SocialChannel,
  StoredThumbnail,
  StoredVideo,
} from "./types/api";

const PRESETS_STORAGE_KEY = "ts_web_metadata_presets_v1";
const THEME_STORAGE_KEY = "ts_web_theme_v1";

function loadPresets(): MetadataPreset[] {
  try {
    const raw = localStorage.getItem(PRESETS_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as MetadataPreset[]) : [];
  } catch {
    return [];
  }
}

export function App() {
  const [theme, setTheme] = useState<"dark" | "light">(
    () => (localStorage.getItem(THEME_STORAGE_KEY) as "dark" | "light") || "dark"
  );
  const [sseConnected, setSseConnected] = useState(false);

  const [channels, setChannels] = useState<SocialChannel[]>([]);
  const [loadingChannels, setLoadingChannels] = useState(false);
  const [selectedUids, setSelectedUids] = useState<string[]>([]);

  const [outputs, setOutputs] = useState<StoredVideo[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<StoredVideo | null>(null);

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [keywords, setKeywords] = useState<string[]>(["shorts"]);
  const [visibility, setVisibility] = useState<"PUBLIC" | "PRIVATE" | "UNLISTED">("PUBLIC");
  const [publishAt, setPublishAt] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [thumbnail, setThumbnail] = useState<StoredThumbnail | null>(null);
  const [presets, setPresets] = useState<MetadataPreset[]>(loadPresets);

  const [jobs, setJobs] = useState<PublishJob[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  const loadChannels = useCallback(async () => {
    setLoadingChannels(true);
    try {
      const data = await fetchChannels();
      setChannels(data.channels);
    } catch {
      // Handled silently on initial load
    } finally {
      setLoadingChannels(false);
    }
  }, []);

  const loadOutputs = useCallback(async () => {
    try {
      const files = await fetchOutputs();
      setOutputs(files);
    } catch {
      // Ignore
    }
  }, []);

  useEffect(() => {
    void loadChannels();
    void loadOutputs();
    void fetchJobs().then(setJobs).catch(() => {});
  }, [loadChannels, loadOutputs]);

  useEffect(() => {
    const es = new EventSource("/api/jobs/events");

    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);

    es.addEventListener("snapshot", (evt) => {
      setSseConnected(true);
      const data = JSON.parse((evt as MessageEvent).data) as { jobs: PublishJob[] };
      setJobs(data.jobs);
    });

    es.addEventListener("job_created", (evt) => {
      const job = JSON.parse((evt as MessageEvent).data) as PublishJob;
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
    });

    es.addEventListener("job_updated", (evt) => {
      const job = JSON.parse((evt as MessageEvent).data) as PublishJob;
      setJobs((prev) => prev.map((j) => (j.id === job.id ? job : j)));
    });

    es.addEventListener("job_log", (evt) => {
      const { job_id, line } = JSON.parse((evt as MessageEvent).data) as {
        job_id: string;
        line: string;
      };
      setJobs((prev) =>
        prev.map((j) =>
          j.id === job_id ? { ...j, logs: [...j.logs, line].slice(-300) } : j
        )
      );
    });

    return () => {
      es.close();
    };
  }, []);

  const handleSavePreset = (name: string) => {
    const next: MetadataPreset[] = [
      ...presets,
      {
        id: `preset-${Date.now()}`,
        name,
        titleTemplate: title,
        description,
        keywords,
        visibility,
      },
    ];
    setPresets(next);
    localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(next));
  };

  const handleApplyPreset = (preset: MetadataPreset) => {
    if (preset.titleTemplate) setTitle(preset.titleTemplate);
    setDescription(preset.description);
    setKeywords(preset.keywords);
    setVisibility(preset.visibility);
  };

  const handleSubmit = async () => {
    if (!selectedVideo || selectedUids.length === 0) return;
    setSubmitError("");
    setSubmitting(true);
    try {
      const job = await submitPublishJob({
        source_type: selectedVideo.source_type,
        source_id: selectedVideo.source_id,
        channel_uids: selectedUids,
        title: title.trim() || selectedVideo.filename.replace(/\.[^.]+$/, ""),
        description,
        keywords,
        visibility,
        publish_at: publishAt || null,
        thumbnail_id: thumbnail?.thumbnail_id ?? null,
        dry_run: dryRun,
      });
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Không thể tạo job đăng bài.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleRetry = async (jobId: string) => {
    setSubmitError("");
    try {
      const newJob = await retryPublishJob(jobId);
      setJobs((prev) => [newJob, ...prev.filter((j) => j.id !== newJob.id)]);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Không thể đăng lại.");
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">
            <Clapperboard size={20} />
          </div>
          <div>
            <div className="brand-title">Threads Studio · Web Publisher</div>
            <div className="brand-sub">Cổng đăng video đa nền tảng độc lập (Port 8081)</div>
          </div>
        </div>

        <div className="topbar-actions">
          <span className={`sse-pill ${sseConnected ? "" : "offline"}`}>
            <span className="sse-dot" />
            {sseConnected ? "Live Queue" : "Mất kết nối"}
          </span>

          <button
            type="button"
            className="btn"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            title="Chuyển giao diện Sáng / Tối"
          >
            {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
            {theme === "dark" ? "Light" : "Dark"}
          </button>
        </div>
      </header>

      <main className="workspace">
        <div className="col-stack">
          <VideoPicker
            selectedVideo={selectedVideo}
            outputs={outputs}
            onSelectVideo={(v) => {
              setSelectedVideo(v);
              if (!title.trim()) {
                setTitle(v.filename.replace(/\.[^.]+$/, ""));
              }
            }}
            onRefreshOutputs={() => void loadOutputs()}
          />

          <ChannelSelector
            channels={channels}
            selectedUids={selectedUids}
            loading={loadingChannels}
            onChange={setSelectedUids}
            onRefresh={() => void loadChannels()}
          />

          {submitError && <div className="alert-error">{submitError}</div>}

          <MetadataForm
            title={title}
            description={description}
            keywords={keywords}
            visibility={visibility}
            publishAt={publishAt}
            dryRun={dryRun}
            thumbnail={thumbnail}
            hasVideo={Boolean(selectedVideo)}
            canSubmit={Boolean(selectedVideo && selectedUids.length > 0)}
            submitting={submitting}
            presets={presets}
            onChangeTitle={setTitle}
            onChangeDescription={setDescription}
            onChangeKeywords={setKeywords}
            onChangeVisibility={setVisibility}
            onChangePublishAt={setPublishAt}
            onChangeDryRun={setDryRun}
            onChangeThumbnail={setThumbnail}
            onApplyPreset={handleApplyPreset}
            onSavePreset={handleSavePreset}
            onSubmit={() => void handleSubmit()}
          />
        </div>

        <JobQueuePanel jobs={jobs} onRetryJob={(id) => void handleRetry(id)} />
      </main>
    </div>
  );
}

export default App;
