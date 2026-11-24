import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Clapperboard,
  Film,
  Moon,
  Scissors,
  Send,
  Settings,
  Sun,
  Users,
  X,
} from "lucide-react";
import {
  approveGenerateJob,
  batchGenerateJobs,
  cancelGenerateJob,
  deleteGeneratedVideo,
  deleteGenerateJob,
  fetchChannels,
  fetchGeneratedVideos,
  fetchGenerateJobs,
  fetchJobs,
  fetchOutputs,
  fetchOutputThumbnails,
  fetchStudioSettings,
  pauseGenerateJob,
  resumeGenerateJob,
  retryPublishJob,
  submitPublishJob,
  updateGeneratedVideoThumbnail,
} from "./api/client";
import { AccountsPage } from "./components/AccountsPage";
import { AudioTrimmerPage } from "./components/AudioTrimmerPage";
import { ChannelSelector } from "./components/ChannelSelector";
import { canonicalHashtagKey } from "./components/HashtagInput";
import { JobQueuePanel } from "./components/JobQueuePanel";
import { MetadataForm, validatePublishAt } from "./components/MetadataForm";
import { ScriptReviewModal } from "./components/ScriptReviewModal";
import { SettingsPage } from "./components/SettingsPage";
import { ThreadsGeneratorPage } from "./components/ThreadsGeneratorPage";
import { VideoPicker } from "./components/VideoPicker";
import type {
  GeneratedVideoItem,
  GenerationBatchAction,
  GenerationJob,
  MetadataPreset,
  ProfilesSnapshotDTO,
  PublishJob,
  ScanStateDTO,
  SegmentItemDTO,
  SocialChannel,
  StoredThumbnail,
  StoredVideo,
  StudioSettingsDTO,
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
  const [activePage, setActivePage] = useState<
    "generate" | "publish" | "audio-trimmer" | "accounts" | "settings"
  >("generate");
  const [studioSettings, setStudioSettings] = useState<StudioSettingsDTO | null>(null);
  const [settingsSavedEpoch, setSettingsSavedEpoch] = useState(0);
  const [theme, setTheme] = useState<"dark" | "light">(
    () => (localStorage.getItem(THEME_STORAGE_KEY) as "dark" | "light") || "dark"
  );
  const [sseConnected, setSseConnected] = useState(false);

  const [channels, setChannels] = useState<SocialChannel[]>([]);
  const [loadingChannels, setLoadingChannels] = useState(false);
  const [selectedUids, setSelectedUids] = useState<string[]>([]);
  const [liveScanState, setLiveScanState] = useState<ScanStateDTO | null>(null);
  const [liveProfilesSnap, setLiveProfilesSnap] = useState<ProfilesSnapshotDTO | null>(null);

  const [outputs, setOutputs] = useState<StoredVideo[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<StoredVideo | null>(null);
  const [localVideoPreviewUrl, setLocalVideoPreviewUrl] = useState("");
  const [availableThumbnails, setAvailableThumbnails] = useState<StoredThumbnail[]>([]);
  const [loadingThumbnails, setLoadingThumbnails] = useState(false);

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [keywords, setKeywords] = useState<string[]>(["shorts"]);
  const [visibility, setVisibility] = useState<"PUBLIC" | "PRIVATE" | "UNLISTED">("PUBLIC");
  const [publishAt, setPublishAt] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [thumbnail, setThumbnail] = useState<StoredThumbnail | null>(null);
  const [presets, setPresets] = useState<MetadataPreset[]>(loadPresets);

  const [jobs, setJobs] = useState<PublishJob[]>([]);
  const [genJobs, setGenJobs] = useState<GenerationJob[]>([]);
  const [generatedVideos, setGeneratedVideos] = useState<GeneratedVideoItem[]>([]);
  const [reviewingJob, setReviewingJob] = useState<GenerationJob | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [dismissedDefaultHashtags, setDismissedDefaultHashtags] = useState<string[]>([]);

  const studioDefaultHashtags = useMemo(
    () => studioSettings?.publishing?.default_hashtags ?? [],
    [studioSettings?.publishing?.default_hashtags]
  );

  // Reset temporarily dismissed default hashtags whenever switching videos or Studio defaults change
  useEffect(() => {
    setDismissedDefaultHashtags([]);
  }, [selectedVideo?.source_type, selectedVideo?.source_id, studioDefaultHashtags]);

  const activeDefaultHashtags = useMemo(() => {
    const dismissedSet = new Set(dismissedDefaultHashtags.map((t) => canonicalHashtagKey(t)));
    return studioDefaultHashtags.filter((t) => !dismissedSet.has(canonicalHashtagKey(t)));
  }, [studioDefaultHashtags, dismissedDefaultHashtags]);

  // Directly remove duplicate blue (video) hashtags from state whenever active default (amber) tags match
  useEffect(() => {
    if (activeDefaultHashtags.length === 0) return;
    const defaultKeys = new Set(activeDefaultHashtags.map(canonicalHashtagKey).filter(Boolean));
    setKeywords((prev) => {
      const filtered = prev.filter((k) => !defaultKeys.has(canonicalHashtagKey(k)));
      return filtered.length === prev.length ? prev : filtered;
    });
  }, [activeDefaultHashtags, keywords]);

  const mergedPublishKeywords = useMemo(() => {
    const out: string[] = [];
    const seen = new Set<string>();
    for (const t of activeDefaultHashtags) {
      const clean = t.trim().replace(/^#+/, "").trim();
      if (!clean) continue;
      const key = canonicalHashtagKey(clean);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(clean);
    }
    for (const k of keywords) {
      const clean = k.trim().replace(/^#+/, "").trim();
      if (!clean) continue;
      const key = canonicalHashtagKey(clean);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(clean);
    }
    return out;
  }, [activeDefaultHashtags, keywords]);
  const [quotaToasts, setQuotaToasts] = useState<
    { id: string; message: string; createdAt: number }[]
  >([]);
  const [toastFocused, setToastFocused] = useState(false);
  const [liveAnnouncement, setLiveAnnouncement] = useState("");
  const reviewingRef = useRef<GenerationJob | null>(null);
  reviewingRef.current = reviewingJob;

  const pushQuotaToast = useCallback((id: string, message: string) => {
    setLiveAnnouncement(message);
    if (reviewingRef.current) {
      return;
    }
    setQuotaToasts((prev) => {
      if (prev.some((t) => t.id === id)) return prev;
      return [...prev, { id, message, createdAt: Date.now() }];
    });
  }, []);

  useEffect(() => {
    if (quotaToasts.length === 0 || toastFocused) return;
    const timer = window.setInterval(() => {
      const now = Date.now();
      setQuotaToasts((prev) => prev.filter((t) => now - t.createdAt < 8500));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [quotaToasts.length, toastFocused]);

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

  const loadGeneratedVideos = useCallback(async () => {
    try {
      const videos = await fetchGeneratedVideos();
      setGeneratedVideos(videos);
    } catch {
      // Ignore
    }
  }, []);

  useEffect(() => {
    void loadChannels();
    void loadOutputs();
    void loadGeneratedVideos();
    void fetchJobs().then(setJobs).catch(() => {});
    void fetchGenerateJobs().then(setGenJobs).catch(() => {});
    void fetchStudioSettings().then(setStudioSettings).catch(() => {});
  }, [loadChannels, loadOutputs, loadGeneratedVideos]);

  useEffect(() => {
    if (!selectedVideo || selectedVideo.source_type !== "output") {
      setAvailableThumbnails([]);
      setThumbnail(null);
      setLoadingThumbnails(false);
      return;
    }

    let cancelled = false;
    setLoadingThumbnails(true);
    setAvailableThumbnails([]);
    setThumbnail(null);

    void fetchOutputThumbnails(selectedVideo.source_id)
      .then((list) => {
        if (cancelled) return;
        setAvailableThumbnails(list);
        const matchedGen = generatedVideos.find(
          (gv) => gv.video_rel_path === selectedVideo.source_id
        );
        const savedTid = matchedGen?.selected_thumbnail_id;
        if (savedTid === "") {
          setThumbnail(null);
        } else if (savedTid) {
          const foundInList = list.find((t) => t.thumbnail_id === savedTid);
          if (foundInList) {
            setThumbnail(foundInList);
          } else if (matchedGen?.thumbnail_url) {
            setThumbnail({
              thumbnail_id: savedTid,
              filename: "thumbnail-da-chon.jpg",
              size_bytes: 0,
              preview_url: matchedGen.thumbnail_url,
              label: "Ảnh bìa đã chọn",
            });
          } else {
            setThumbnail(list.length > 0 ? list[0] : null);
          }
        } else {
          setThumbnail(list.length > 0 ? list[0] : null);
        }
      })
      .catch(() => {
        if (cancelled) return;
        setAvailableThumbnails([]);
        setThumbnail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingThumbnails(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedVideo?.source_type, selectedVideo?.source_id]);

  useEffect(() => {
    const es = new EventSource("/api/jobs/events");

    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);

    es.addEventListener("snapshot", (evt) => {
      setSseConnected(true);
      const data = JSON.parse((evt as MessageEvent).data) as {
        jobs?: PublishJob[];
        gen_jobs?: GenerationJob[];
        generated_videos?: GeneratedVideoItem[];
        scan_state?: ScanStateDTO;
      };
      if (data.jobs) setJobs(data.jobs);
      if (data.gen_jobs) setGenJobs(data.gen_jobs);
      if (data.generated_videos) setGeneratedVideos(data.generated_videos);
      if (data.scan_state) setLiveScanState(data.scan_state);
    });

    es.addEventListener("job_created", (evt) => {
      const job = JSON.parse((evt as MessageEvent).data) as PublishJob;
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
    });

    es.addEventListener("job_updated", (evt) => {
      const job = JSON.parse((evt as MessageEvent).data) as PublishJob;
      setJobs((prev) => {
        const old = prev.find((j) => j.id === job.id);
        const wasDone =
          old && (old.status === "completed" || old.status === "partial" || old.status === "failed");
        const isDone =
          job.status === "completed" || job.status === "partial" || job.status === "failed";
        if (!wasDone && isDone) {
          const quotaHit = job.channels.filter((c) => c.status === "quota_exceeded");
          if (quotaHit.length > 0) {
            const names = quotaHit.map((c) => `${c.display_name} (${c.platform_label})`).join(", ");
            pushQuotaToast(`${job.id}-quota`, `Đã hết lượt upload: ${names}`);
          }
          for (const ch of job.channels) {
            const chWarnings = ch.warnings ?? [];
            if (chWarnings.length > 0) {
              const summary = chWarnings.map((w) => w.message || w.badge).join(" · ");
              pushQuotaToast(
                `${job.id}-warn-${ch.uid}`,
                `${ch.display_name} (${ch.platform_label}): ${summary}`
              );
            }
          }
        }
        return prev.map((j) => (j.id === job.id ? job : j));
      });
    });

    es.addEventListener("channels_updated", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as { channels?: SocialChannel[] };
      if (data.channels) setChannels(data.channels);
    });

    es.addEventListener("scan_updated", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as ScanStateDTO;
      setLiveScanState(data);
    });

    es.addEventListener("profiles_updated", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as ProfilesSnapshotDTO;
      setLiveProfilesSnap(data);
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

    es.addEventListener("gen_job_created", (evt) => {
      const g = JSON.parse((evt as MessageEvent).data) as GenerationJob;
      setGenJobs((prev) => [g, ...prev.filter((item) => item.job_id !== g.job_id)]);
    });

    es.addEventListener("gen_job_updated", (evt) => {
      const g = JSON.parse((evt as MessageEvent).data) as GenerationJob;
      setGenJobs((prev) => {
        const exists = prev.some((item) => item.job_id === g.job_id);
        return exists
          ? prev.map((item) => (item.job_id === g.job_id ? g : item))
          : [g, ...prev];
      });
    });

    es.addEventListener("gen_job_deleted", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as { job_id?: string };
      if (data.job_id) {
        setGenJobs((prev) => prev.filter((item) => item.job_id !== data.job_id));
      }
    });

    es.addEventListener("gen_jobs_snapshot", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as { gen_jobs?: GenerationJob[] };
      if (data.gen_jobs) {
        setGenJobs(data.gen_jobs);
      }
    });

    es.addEventListener("generated_videos_updated", (evt) => {
      const data = JSON.parse((evt as MessageEvent).data) as { videos?: GeneratedVideoItem[] };
      if (data.videos) setGeneratedVideos(data.videos);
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

  const toLocalIsoWithOffset = (dtLocal: string): string | null => {
    const raw = (dtLocal || "").trim();
    if (!raw) return null;
    if (/[zZ]|[+-]\d{2}:\d{2}$/.test(raw)) return raw;
    const d = new Date(raw);
    if (Number.isNaN(d.getTime())) return raw;
    const offsetMin = -d.getTimezoneOffset();
    const sign = offsetMin >= 0 ? "+" : "-";
    const absMin = Math.abs(offsetMin);
    const hh = String(Math.floor(absMin / 60)).padStart(2, "0");
    const mm = String(absMin % 60).padStart(2, "0");
    const withSec = raw.length === 16 ? `${raw}:00` : raw;
    return `${withSec}${sign}${hh}:${mm}`;
  };

  const handleSubmit = async () => {
    if (!selectedVideo || selectedUids.length === 0) return;
    const scheduleErr = validatePublishAt(publishAt, selectedPlatforms, Date.now());
    if (scheduleErr) {
      setSubmitError(scheduleErr);
      return;
    }
    setSubmitError("");
    setSubmitting(true);
    try {
      const job = await submitPublishJob({
        source_type: selectedVideo.source_type,
        source_id: selectedVideo.source_id,
        channel_uids: selectedUids,
        title: title.trim() || selectedVideo.filename.replace(/\.[^.]+$/, ""),
        description,
        keywords: mergedPublishKeywords,
        visibility,
        publish_at: toLocalIsoWithOffset(publishAt),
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

  const handleRetry = async (jobId: string, includeQuota = false) => {
    setSubmitError("");
    try {
      const newJob = await retryPublishJob(jobId, includeQuota);
      setJobs((prev) => [newJob, ...prev.filter((j) => j.id !== newJob.id)]);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Không thể đăng lại.");
    }
  };

  const handleApproveReview = async (
    jobId: string,
    segments: Pick<SegmentItemDTO, "seg_id" | "spoken_text" | "enabled">[]
  ) => {
    const updated = await approveGenerateJob(jobId, segments);
    setGenJobs((prev) => prev.map((g) => (g.job_id === updated.job_id ? updated : g)));
  };

  const handleCancelGenJob = async (jobId: string) => {
    try {
      const updated = await cancelGenerateJob(jobId);
      setGenJobs((prev) => prev.map((g) => (g.job_id === updated.job_id ? updated : g)));
    } catch {
      // Ignore
    }
  };

  const handlePauseGenJob = async (jobId: string) => {
    try {
      const updated = await pauseGenerateJob(jobId);
      setGenJobs((prev) => prev.map((g) => (g.job_id === updated.job_id ? updated : g)));
    } catch {
      // Ignore
    }
  };

  const handleResumeGenJob = async (jobId: string, fromScratch = false) => {
    try {
      const updated = await resumeGenerateJob(jobId, fromScratch);
      setGenJobs((prev) => prev.map((g) => (g.job_id === updated.job_id ? updated : g)));
    } catch {
      // Ignore
    }
  };

  const handleDeleteGenJob = async (jobId: string) => {
    try {
      await deleteGenerateJob(jobId);
      setGenJobs((prev) => prev.filter((g) => g.job_id !== jobId));
    } catch {
      // Ignore
    }
  };

  const handleBatchGenJobs = async (action: GenerationBatchAction) => {
    try {
      const res = await batchGenerateJobs(action);
      setGenJobs(res.jobs);
    } catch {
      // Ignore
    }
  };

  const handleSelectGeneratedForPublish = (item: GeneratedVideoItem) => {
    setLocalVideoPreviewUrl("");
    setSelectedVideo({
      source_type: "output",
      source_id: item.video_rel_path,
      filename: item.filename,
      size_bytes: item.size_bytes,
      modified_at: item.created_at,
      preview_url: item.preview_url,
    });
    setTitle(item.title);
    setDescription(item.description);
    if (item.keywords.length > 0) setKeywords(item.keywords);
    setActivePage("publish");
  };

  const handleDeleteGeneratedVideo = async (item: GeneratedVideoItem) => {
    const res = await deleteGeneratedVideo(item.video_rel_path);
    setGeneratedVideos((prev) => prev.filter((v) => v.video_rel_path !== item.video_rel_path));
    if (res.deleted_job_id) {
      setGenJobs((prev) => prev.filter((g) => g.job_id !== res.deleted_job_id));
    }
    if (selectedVideo?.source_type === "output" && selectedVideo.source_id === item.video_rel_path) {
      setSelectedVideo(null);
      setAvailableThumbnails([]);
      setThumbnail(null);
    }
    void loadOutputs();
  };

  const videoPreviewUrl =
    selectedVideo?.source_type === "upload" && localVideoPreviewUrl
      ? localVideoPreviewUrl
      : selectedVideo?.preview_url || "";

  const pendingGenCount = generatedVideos.filter((v) => v.publish_status === "pending").length;
  const activeBgCount =
    jobs.filter((j) => j.status === "running" || j.status === "queued").length +
    genJobs.filter(
      (g) =>
        g.stage === "queued" ||
        g.stage === "scraping" ||
        g.stage === "normalizing" ||
        g.stage === "awaiting_review" ||
        g.stage === "generating_metadata" ||
        g.stage === "synthesizing" ||
        g.stage === "rendering"
    ).length;

  const selectedPlatforms = Array.from(
    new Set(
      channels
        .filter((ch) => selectedUids.includes(ch.uid))
        .map((ch) => ch.platform_label || ch.platform)
    )
  );
  const isFullWidthPage =
    activePage === "accounts" ||
    activePage === "settings" ||
    activePage === "audio-trimmer";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">
            <Clapperboard size={20} />
          </div>
          <div>
            <div className="brand-title">Threads Studio</div>
            <div className="brand-sub">Tạo Video Threads, Quản Lý Kênh &amp; Đăng Đa Nền Tảng</div>
          </div>
        </div>

        <nav className="nav-tabs" aria-label="Chuyển trang">
          <button
            type="button"
            className={`nav-tab ${activePage === "generate" ? "active" : ""}`}
            onClick={() => setActivePage("generate")}
          >
            <Film size={15} />
            Tạo Video Threads
            {pendingGenCount > 0 && <span className="nav-badge">{pendingGenCount}</span>}
          </button>
          <button
            type="button"
            className={`nav-tab ${activePage === "publish" ? "active" : ""}`}
            onClick={() => setActivePage("publish")}
          >
            <Send size={15} />
            Đăng Video Đa Kênh
          </button>
          <button
            type="button"
            className={`nav-tab ${activePage === "audio-trimmer" ? "active" : ""}`}
            onClick={() => setActivePage("audio-trimmer")}
          >
            <Scissors size={15} />
            Cắt Audio Hàng Loạt
          </button>
          <button
            type="button"
            className={`nav-tab ${activePage === "accounts" ? "active" : ""}`}
            onClick={() => setActivePage("accounts")}
          >
            <Users size={15} />
            Tài Khoản &amp; Profile
            {channels.length > 0 && <span className="nav-badge">{channels.length}</span>}
          </button>
          <button
            type="button"
            className={`nav-tab ${activePage === "settings" ? "active" : ""}`}
            onClick={() => setActivePage("settings")}
          >
            <Settings size={15} />
            Cài Đặt Studio
          </button>
        </nav>

        <div className="topbar-actions">
          <span className={`sse-pill ${sseConnected ? "" : "offline"}`}>
            <span className="sse-dot" />
            {sseConnected
              ? activeBgCount > 0
                ? `Live Queue (${activeBgCount})`
                : "Live Queue"
              : "Mất kết nối"}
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

      <main className={`workspace ${isFullWidthPage ? "workspace-full" : ""}`}>
        {activePage === "accounts" ? (
          <AccountsPage
            channels={channels}
            loadingChannels={loadingChannels}
            externalScanState={liveScanState}
            externalProfilesSnapshot={liveProfilesSnap}
            onRefreshChannels={() => void loadChannels()}
            onChannelsMutated={() => void loadChannels()}
            onJumpToPublish={(uids) => {
              setSelectedUids(uids);
              setActivePage("publish");
            }}
          />
        ) : activePage === "settings" ? (
          <SettingsPage
            initialSettings={studioSettings}
            onSettingsSaved={(next) => {
              setStudioSettings(next);
              try {
                localStorage.removeItem("ts_web_audio_mix_v1");
                localStorage.removeItem("ts_web_voice_speed_v1");
              } catch {
                // Ignore
              }
              setSettingsSavedEpoch((n) => n + 1);
              void loadOutputs();
            }}
          />
        ) : activePage === "audio-trimmer" ? (
          <AudioTrimmerPage />
        ) : activePage === "generate" ? (
          <ThreadsGeneratorPage
            generatedVideos={generatedVideos}
            studioSettings={studioSettings}
            settingsSavedEpoch={settingsSavedEpoch}
            onJobsCreated={(created) =>
              setGenJobs((prev) => {
                const ids = new Set(created.map((c) => c.job_id));
                return [...created, ...prev.filter((p) => !ids.has(p.job_id))];
              })
            }
            onRefreshVideos={() => void loadGeneratedVideos()}
            onSelectForPublish={handleSelectGeneratedForPublish}
            onDeleteVideo={handleDeleteGeneratedVideo}
            onOpenSettings={() => setActivePage("settings")}
          />
        ) : (
          <div className="col-stack">
            <VideoPicker
              selectedVideo={selectedVideo}
              outputs={outputs}
              onSelectVideo={(v) => {
                setSelectedVideo(v);
                if (v.source_type === "output") {
                  const matchedSidecar = generatedVideos.find(
                    (gv) => gv.video_rel_path === v.source_id
                  );
                  if (matchedSidecar) {
                    setTitle(matchedSidecar.title);
                    setDescription(matchedSidecar.description);
                    if (matchedSidecar.keywords.length > 0) {
                      setKeywords(matchedSidecar.keywords);
                    }
                    return;
                  }
                }
                if (!title.trim()) {
                  setTitle(v.filename.replace(/\.[^.]+$/, ""));
                }
              }}
              onRefreshOutputs={() => void loadOutputs()}
              onLocalPreviewChange={setLocalVideoPreviewUrl}
            />

            <ChannelSelector
              channels={channels}
              selectedUids={selectedUids}
              loading={loadingChannels}
              onChange={setSelectedUids}
              onRefresh={() => void loadChannels()}
              onOpenAccounts={() => setActivePage("accounts")}
            />

            {submitError && <div className="alert-error">{submitError}</div>}

            <MetadataForm
              selectedVideo={selectedVideo}
              selectedPlatforms={selectedPlatforms}
              videoPreviewUrl={videoPreviewUrl}
              availableThumbnails={availableThumbnails}
              loadingThumbnails={loadingThumbnails}
              title={title}
              description={description}
              keywords={keywords}
              defaultHashtags={activeDefaultHashtags}
              hasDismissedDefaultHashtags={dismissedDefaultHashtags.length > 0}
              visibility={visibility}
              publishAt={publishAt}
              dryRun={dryRun}
              thumbnail={thumbnail}
              canSubmit={Boolean(selectedVideo && selectedUids.length > 0)}
              submitting={submitting}
              presets={presets}
              onChangeTitle={setTitle}
              onChangeDescription={setDescription}
              onChangeKeywords={setKeywords}
              onDismissDefaultHashtag={(tag) =>
                setDismissedDefaultHashtags((prev) =>
                  prev.some((t) => t.toLowerCase() === tag.toLowerCase()) ? prev : [...prev, tag]
                )
              }
              onRestoreDefaultHashtags={() => setDismissedDefaultHashtags([])}
              onChangeVisibility={setVisibility}
              onChangePublishAt={setPublishAt}
              onChangeDryRun={setDryRun}
              onChangeThumbnail={(nextThumb) => {
                setThumbnail(nextThumb);
                if (selectedVideo?.source_type === "output") {
                  void updateGeneratedVideoThumbnail(
                    selectedVideo.source_id,
                    nextThumb?.thumbnail_id ?? ""
                  ).catch(() => {});
                }
              }}
              onApplyPreset={handleApplyPreset}
              onSavePreset={handleSavePreset}
              onSubmit={() => void handleSubmit()}
            />
          </div>
        )}

        {!isFullWidthPage && (
          <JobQueuePanel
            jobs={jobs}
            genJobs={genJobs}
            onRetryJob={(id, includeQuota) => void handleRetry(id, includeQuota)}
            onOpenReview={(g) => setReviewingJob(g)}
            onPauseGenJob={(id) => void handlePauseGenJob(id)}
            onResumeGenJob={(id, fromScratch) => void handleResumeGenJob(id, fromScratch)}
            onCancelGenJob={(id) => void handleCancelGenJob(id)}
            onDeleteGenJob={(id) => void handleDeleteGenJob(id)}
            onBatchGenJobs={(act) => void handleBatchGenJobs(act)}
          />
        )}
      </main>

      <p className="sr-only">Thông báo trạng thái hệ thống</p>
      <div className="sr-only" aria-live="polite">
        {liveAnnouncement}
      </div>

      {quotaToasts.length > 0 && !reviewingJob && (
        <div
          className="toast-stack"
          role="region"
          aria-label="Thông báo hệ thống"
          onFocusCapture={() => setToastFocused(true)}
          onBlurCapture={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
              setToastFocused(false);
            }
          }}
        >
          {quotaToasts.map((t) => (
            <div key={t.id} className="toast-warning">
              <AlertTriangle size={16} aria-hidden="true" style={{ flexShrink: 0 }} />
              <span style={{ flex: 1 }}>{t.message}</span>
              <button
                type="button"
                className="toast-close"
                aria-label={`Đóng thông báo: ${t.message}`}
                onClick={() => setQuotaToasts((prev) => prev.filter((item) => item.id !== t.id))}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      )}

      {reviewingJob && (
        <ScriptReviewModal
          job={reviewingJob}
          onClose={() => setReviewingJob(null)}
          onApprove={handleApproveReview}
        />
      )}
    </div>
  );
}

export default App;
