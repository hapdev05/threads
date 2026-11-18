import { useEffect, useState } from "react";
import { Mic, Music, Play, RotateCcw, Settings, Volume2, VolumeX, Zap } from "lucide-react";
import { submitGenerateJobs } from "../api/client";
import type {
  CommentMode,
  GeneratedVideoItem,
  GenerationJob,
  LayoutConfig,
  StudioSettingsDTO,
} from "../types/api";
import { GeneratedVideosGrid } from "./GeneratedVideosGrid";
import { StageCanvasEditor } from "./StageCanvasEditor";

interface ThreadsGeneratorPageProps {
  generatedVideos: GeneratedVideoItem[];
  studioSettings?: StudioSettingsDTO | null;
  settingsSavedEpoch?: number;
  onJobsCreated: (jobs: GenerationJob[]) => void;
  onRefreshVideos: () => void;
  onSelectForPublish: (video: GeneratedVideoItem) => void;
  onDeleteVideo: (video: GeneratedVideoItem) => Promise<void>;
  onOpenSettings?: () => void;
}

interface StoredGenFlags {
  hideUsername: boolean;
  useOfflineNormalizer: boolean;
  useAiNormalizer: boolean;
  generateHighCtrMetadata: boolean;
  requireReview: boolean;
}

const GEN_FLAGS_STORAGE_KEY = "ts_web_gen_flags_v1";
const LAYOUT_STORAGE_KEY = "ts_web_layout_v1";
const AUDIO_MIX_STORAGE_KEY = "ts_web_audio_mix_v1";
const VOICE_SPEED_STORAGE_KEY = "ts_web_voice_speed_v1";

function loadStoredVoiceSpeed(): number | null {
  try {
    const raw = localStorage.getItem(VOICE_SPEED_STORAGE_KEY);
    if (!raw) return null;
    const n = Number(raw);
    if (!Number.isFinite(n)) return null;
    return Math.max(0.7, Math.min(1.8, n));
  } catch {
    return null;
  }
}

interface StoredAudioMix {
  bgmVolumePct: number;
  sfxVolumePct: number;
}

function loadStoredAudioMix(): StoredAudioMix | null {
  try {
    const raw = localStorage.getItem(AUDIO_MIX_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredAudioMix>;
    if (typeof parsed.bgmVolumePct !== "number" || typeof parsed.sfxVolumePct !== "number") {
      return null;
    }
    return {
      bgmVolumePct: Math.max(0, Math.min(100, Math.round(parsed.bgmVolumePct))),
      sfxVolumePct: Math.max(0, Math.min(100, Math.round(parsed.sfxVolumePct))),
    };
  } catch {
    return null;
  }
}

const DEFAULT_FLAGS: StoredGenFlags = {
  hideUsername: false,
  useOfflineNormalizer: true,
  useAiNormalizer: true,
  generateHighCtrMetadata: true,
  requireReview: false,
};

function loadInitialFlags(): StoredGenFlags {
  try {
    const raw = localStorage.getItem(GEN_FLAGS_STORAGE_KEY);
    if (!raw) return DEFAULT_FLAGS;
    const parsed = JSON.parse(raw) as Partial<StoredGenFlags>;
    return {
      hideUsername: Boolean(parsed.hideUsername ?? DEFAULT_FLAGS.hideUsername),
      useOfflineNormalizer: Boolean(parsed.useOfflineNormalizer ?? DEFAULT_FLAGS.useOfflineNormalizer),
      useAiNormalizer: Boolean(parsed.useAiNormalizer ?? DEFAULT_FLAGS.useAiNormalizer),
      generateHighCtrMetadata: Boolean(
        parsed.generateHighCtrMetadata ?? DEFAULT_FLAGS.generateHighCtrMetadata
      ),
      requireReview: Boolean(parsed.requireReview ?? DEFAULT_FLAGS.requireReview),
    };
  } catch {
    return DEFAULT_FLAGS;
  }
}

const DEFAULT_LAYOUT: LayoutConfig = {
  card_x_pct: 50,
  card_y_pct: 28,
  card_scale_pct: 108,
  card_radius_px: 0,
  card_theme: "light",
  hide_username: false,
  sub_enabled: true,
  sub_auto_adjust: true,
  sub_x_pct: 50,
  sub_y_pct: 64,
  sub_w_pct: 86,
  sub_h_pct: 26,
  sub_radius_px: 0,
  sub_fit: "cover",
};

function loadInitialLayout(hideUsername: boolean): LayoutConfig {
  try {
    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_LAYOUT, hide_username: hideUsername };
    const parsed = JSON.parse(raw) as Partial<LayoutConfig>;
    return {
      ...DEFAULT_LAYOUT,
      ...parsed,
      sub_auto_adjust: Boolean(parsed.sub_auto_adjust ?? DEFAULT_LAYOUT.sub_auto_adjust),
      sub_enabled: Boolean(parsed.sub_enabled ?? DEFAULT_LAYOUT.sub_enabled),
      hide_username: hideUsername,
    };
  } catch {
    return { ...DEFAULT_LAYOUT, hide_username: hideUsername };
  }
}

export function ThreadsGeneratorPage({
  generatedVideos,
  studioSettings,
  settingsSavedEpoch = 0,
  onJobsCreated,
  onRefreshVideos,
  onSelectForPublish,
  onDeleteVideo,
  onOpenSettings,
}: ThreadsGeneratorPageProps) {
  const [urlsText, setUrlsText] = useState("");
  const [commentMode, setCommentMode] = useState<CommentMode>("top_likes_no_author");
  const [maxComments, setMaxComments] = useState(8);
  const [voiceSpeedUserEdited, setVoiceSpeedUserEdited] = useState<boolean>(
    () => loadStoredVoiceSpeed() !== null
  );
  const [voiceSpeed, setVoiceSpeed] = useState<number>(() => loadStoredVoiceSpeed() ?? 1.25);

  const [audioMixUserEdited, setAudioMixUserEdited] = useState<boolean>(
    () => loadStoredAudioMix() !== null
  );
  const [bgmVolumePct, setBgmVolumePct] = useState<number>(
    () => loadStoredAudioMix()?.bgmVolumePct ?? 20
  );
  const [sfxVolumePct, setSfxVolumePct] = useState<number>(
    () => loadStoredAudioMix()?.sfxVolumePct ?? 0
  );
  const [lastBgmPct, setLastBgmPct] = useState<number>(20);
  const [lastSfxPct, setLastSfxPct] = useState<number>(40);

  const [flags, setFlags] = useState<StoredGenFlags>(loadInitialFlags);
  const [layout, setLayout] = useState<LayoutConfig>(() =>
    loadInitialLayout(loadInitialFlags().hideUsername)
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (settingsSavedEpoch > 0) {
      setAudioMixUserEdited(false);
      setVoiceSpeedUserEdited(false);
    }
  }, [settingsSavedEpoch]);

  useEffect(() => {
    if (!studioSettings) return;
    if (!audioMixUserEdited) {
      const defBgm = studioSettings.media.bgm_enabled ? studioSettings.media.bgm_volume_pct : 0;
      const defSfx = studioSettings.media.sfx_enabled ? studioSettings.media.sfx_volume_pct : 0;
      setBgmVolumePct(defBgm);
      setSfxVolumePct(defSfx);
      if (defBgm > 0) setLastBgmPct(defBgm);
      if (defSfx > 0) setLastSfxPct(defSfx);
    }
    if (!voiceSpeedUserEdited) {
      setVoiceSpeed(studioSettings.voice.voice_speed || 1.2);
    }
  }, [audioMixUserEdited, voiceSpeedUserEdited, studioSettings]);

  const updateVoiceSpeed = (nextSpeed: number) => {
    const clamped = Math.max(0.7, Math.min(1.8, Number(nextSpeed) || 1.2));
    setVoiceSpeedUserEdited(true);
    setVoiceSpeed(clamped);
    try {
      localStorage.setItem(VOICE_SPEED_STORAGE_KEY, String(clamped));
    } catch {
      // Ignore storage quota errors
    }
  };

  const resetAudioAndSpeedToSettings = () => {
    if (!studioSettings) return;
    const defBgm = studioSettings.media.bgm_enabled ? studioSettings.media.bgm_volume_pct : 0;
    const defSfx = studioSettings.media.sfx_enabled ? studioSettings.media.sfx_volume_pct : 0;
    setAudioMixUserEdited(false);
    setVoiceSpeedUserEdited(false);
    setBgmVolumePct(defBgm);
    setSfxVolumePct(defSfx);
    setVoiceSpeed(studioSettings.voice.voice_speed || 1.2);
    try {
      localStorage.removeItem(AUDIO_MIX_STORAGE_KEY);
      localStorage.removeItem(VOICE_SPEED_STORAGE_KEY);
    } catch {
      // Ignore
    }
  };

  const updateAudioMix = (nextBgm: number, nextSfx: number) => {
    const clampedBgm = Math.max(0, Math.min(100, Math.round(nextBgm)));
    const clampedSfx = Math.max(0, Math.min(100, Math.round(nextSfx)));
    setAudioMixUserEdited(true);
    setBgmVolumePct(clampedBgm);
    setSfxVolumePct(clampedSfx);
    if (clampedBgm > 0) setLastBgmPct(clampedBgm);
    if (clampedSfx > 0) setLastSfxPct(clampedSfx);
    try {
      localStorage.setItem(
        AUDIO_MIX_STORAGE_KEY,
        JSON.stringify({ bgmVolumePct: clampedBgm, sfxVolumePct: clampedSfx })
      );
    } catch {
      // Ignore storage quota errors
    }
  };

  useEffect(() => {
    try {
      localStorage.setItem(GEN_FLAGS_STORAGE_KEY, JSON.stringify(flags));
    } catch {
      // Ignore storage quota errors
    }
  }, [flags]);

  useEffect(() => {
    try {
      localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify(layout));
    } catch {
      // Ignore storage quota errors
    }
  }, [layout]);

  const parsedUrls = urlsText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  const handleGenerate = async () => {
    if (parsedUrls.length === 0) return;
    setError("");
    setSubmitting(true);
    try {
      const jobs = await submitGenerateJobs({
        urls: parsedUrls,
        comment_mode: commentMode,
        max_comments: maxComments,
        voice_speed: voiceSpeed,
        hide_username: flags.hideUsername,
        use_offline_normalizer: flags.useOfflineNormalizer,
        use_ai_normalizer: flags.useAiNormalizer,
        generate_high_ctr_metadata: flags.generateHighCtrMetadata,
        require_review: flags.requireReview,
        bgm_volume_pct: bgmVolumePct,
        sfx_volume_pct: sfxVolumePct,
        bgm_enabled: bgmVolumePct > 0,
        sfx_enabled: sfxVolumePct > 0,
        layout: { ...layout, hide_username: flags.hideUsername },
      });
      onJobsCreated(jobs);
      setUrlsText("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể tạo lô video.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="col-stack">
      <div className="gen-top-split">
        {/* Card 1: Dán link Threads & Cấu hình (chiều cao bằng cột Sân Khấu, textarea tự giãn) */}
        <section className="card card-stretch">
          <div className="card-header">
            <div className="card-title">
              <span className="step-badge">1</span>
              Nhập Link Threads ({parsedUrls.length} link)
            </div>
            {onOpenSettings && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={onOpenSettings}
                title="Cấu hình giọng đọc AI, clone giọng, kho nhạc nền & SFX"
              >
                <Settings size={13} />
                Giọng &amp; Kho Media
              </button>
            )}
          </div>

          <div className="form-grid form-grid-stretch">
            <div className="textarea-grow-wrap">
              <textarea
                className="textarea textarea-grow"
                placeholder={
                  "Dán 1 hoặc nhiều đường link bài viết Threads (mỗi dòng 1 link)...\nVí dụ:\nhttps://www.threads.com/@user/post/ABC123\nhttps://www.threads.com/share/XYZ789"
                }
                value={urlsText}
                onChange={(e) => setUrlsText(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Chế độ lấy bình luận</span>
              </label>
              <select
                className="select"
                value={commentMode}
                onChange={(e) => setCommentMode(e.target.value as CommentMode)}
              >
                <option value="top_likes_no_author">Nhiều tim · Không lấy tác giả</option>
                <option value="top_likes_with_author">Nhiều tim · Gồm bài tác giả</option>
                <option value="author_only">Chỉ lấy bài viết tác giả</option>
              </select>
            </div>

            <div className="two-col">
              <div>
                <label className="field-label">
                  <span>Số bình luận</span>
                </label>
                <input
                  type="number"
                  min={1}
                  max={30}
                  className="input"
                  value={maxComments}
                  onChange={(e) => setMaxComments(Math.max(1, Number(e.target.value) || 8))}
                />
              </div>

              <div>
                <label className="field-label">
                  <span>Tốc độ đọc</span>
                </label>
                <input
                  type="number"
                  step={0.05}
                  min={0.7}
                  max={1.8}
                  className="input"
                  value={voiceSpeed}
                  onChange={(e) => updateVoiceSpeed(Number(e.target.value))}
                />
              </div>
            </div>

            {studioSettings && (
              <div className="voice-summary-bar">
                <span className="voice-summary-text">
                  <Mic size={13} aria-hidden="true" />
                  <span>
                    Giọng đọc:{" "}
                    <strong>{studioSettings.voice.selected_voices.length} giọng</strong> ·{" "}
                    {studioSettings.voice.voice_assign_mode === "single"
                      ? "1 giọng cố định"
                      : "Ngẫu nhiên theo tác giả"}
                  </span>
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {(audioMixUserEdited || voiceSpeedUserEdited) && (
                    <button
                      type="button"
                      className="thumb-clear-link"
                      onClick={resetAudioAndSpeedToSettings}
                      title="Đưa tốc độ đọc, BGM & SFX về mặc định của Cài đặt Studio"
                    >
                      <RotateCcw size={11} style={{ verticalAlign: "middle", marginRight: 3 }} />
                      Theo cài đặt
                    </button>
                  )}
                  {onOpenSettings && (
                    <button
                      type="button"
                      className="thumb-clear-link"
                      style={{ color: "var(--accent)" }}
                      onClick={onOpenSettings}
                    >
                      Đổi giọng
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="audio-mix-panel">
              <div className="audio-mix-row">
                <div className="audio-mix-head">
                  <span className="audio-mix-label">
                    <Music size={14} aria-hidden="true" />
                    <span>Nhạc nền (BGM)</span>
                  </span>
                  <div className="audio-mix-controls">
                    <button
                      type="button"
                      className={`audio-mute-btn ${bgmVolumePct > 0 ? "active" : ""}`}
                      onClick={() =>
                        updateAudioMix(bgmVolumePct > 0 ? 0 : lastBgmPct || 20, sfxVolumePct)
                      }
                      title={bgmVolumePct > 0 ? "Tắt nhạc nền" : "Bật nhạc nền"}
                      aria-label={bgmVolumePct > 0 ? "Tắt nhạc nền" : "Bật nhạc nền"}
                    >
                      {bgmVolumePct > 0 ? <Volume2 size={13} /> : <VolumeX size={13} />}
                    </button>
                    <span className={`audio-pct-pill ${bgmVolumePct > 0 ? "on" : ""}`}>
                      {bgmVolumePct > 0 ? `${bgmVolumePct}%` : "Tắt"}
                    </span>
                  </div>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  className="range-slider"
                  aria-label="Âm lượng nhạc nền BGM"
                  value={bgmVolumePct}
                  onChange={(e) => updateAudioMix(Number(e.target.value), sfxVolumePct)}
                />
              </div>

              <div className="audio-mix-row">
                <div className="audio-mix-head">
                  <span className="audio-mix-label">
                    <Zap size={14} aria-hidden="true" />
                    <span>Hiệu ứng chuyển cảnh (SFX)</span>
                  </span>
                  <div className="audio-mix-controls">
                    <button
                      type="button"
                      className={`audio-mute-btn ${sfxVolumePct > 0 ? "active" : ""}`}
                      onClick={() =>
                        updateAudioMix(bgmVolumePct, sfxVolumePct > 0 ? 0 : lastSfxPct || 40)
                      }
                      title={sfxVolumePct > 0 ? "Tắt SFX chuyển thẻ" : "Bật SFX chuyển thẻ"}
                      aria-label={sfxVolumePct > 0 ? "Tắt SFX chuyển thẻ" : "Bật SFX chuyển thẻ"}
                    >
                      {sfxVolumePct > 0 ? <Volume2 size={13} /> : <VolumeX size={13} />}
                    </button>
                    <span className={`audio-pct-pill ${sfxVolumePct > 0 ? "on" : ""}`}>
                      {sfxVolumePct > 0 ? `${sfxVolumePct}%` : "Tắt"}
                    </span>
                  </div>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  className="range-slider"
                  aria-label="Âm lượng hiệu ứng chuyển cảnh SFX"
                  value={sfxVolumePct}
                  onChange={(e) => updateAudioMix(bgmVolumePct, Number(e.target.value))}
                />
              </div>
            </div>

            <div className="gen-check-group">
              <label className="gen-check-row">
                <input
                  type="checkbox"
                  checked={flags.hideUsername}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFlags((prev) => ({ ...prev, hideUsername: checked }));
                    setLayout((prev) => ({ ...prev, hide_username: checked }));
                  }}
                />
                <span>Che tên tài khoản</span>
              </label>

              <label className="gen-check-row">
                <input
                  type="checkbox"
                  checked={flags.useOfflineNormalizer}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFlags((prev) => ({ ...prev, useOfflineNormalizer: checked }));
                  }}
                />
                <span>Sửa từ viết tắt tự động (dùng từ điển offline)</span>
              </label>

              <label className="gen-check-row">
                <input
                  type="checkbox"
                  checked={flags.useAiNormalizer}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFlags((prev) => ({ ...prev, useAiNormalizer: checked }));
                  }}
                />
                <span>Sửa từ viết tắt bằng AI (dùng Gemini API)</span>
              </label>

              <label className="gen-check-row">
                <input
                  type="checkbox"
                  checked={flags.generateHighCtrMetadata}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFlags((prev) => ({ ...prev, generateHighCtrMetadata: checked }));
                  }}
                />
                <span>Tạo metadata High CTR</span>
              </label>

              <label className="gen-check-row">
                <input
                  type="checkbox"
                  checked={flags.requireReview}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFlags((prev) => ({ ...prev, requireReview: checked }));
                  }}
                />
                <span>Duyệt kịch bản</span>
              </label>
            </div>

            {error && <div className="alert-error">{error}</div>}

            <button
              type="button"
              className="btn btn-primary btn-lg"
              disabled={parsedUrls.length === 0 || submitting}
              onClick={() => void handleGenerate()}
            >
              <Play size={16} />
              {submitting ? "Đang xếp hàng..." : "Tạo Video Đa Luồng"}
            </button>
          </div>
        </section>

        {/* Card 2: Sân khấu 9:16 kéo thả (Dynamic clamp & collision-push) */}
        <StageCanvasEditor
          layout={layout}
          onChange={setLayout}
          onReset={() => setLayout({ ...DEFAULT_LAYOUT, hide_username: flags.hideUsername })}
        />
      </div>

      {/* Card 3: Grid Video Đã Tạo (Cover Art + Bottom Gradient Overlay) */}
      <GeneratedVideosGrid
        videos={generatedVideos}
        onRefresh={onRefreshVideos}
        onSelectForPublish={onSelectForPublish}
        onDeleteVideo={onDeleteVideo}
      />
    </div>
  );
}
