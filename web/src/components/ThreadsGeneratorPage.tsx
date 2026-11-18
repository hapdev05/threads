import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { submitGenerateJobs } from "../api/client";
import type {
  CommentMode,
  GeneratedVideoItem,
  GenerationJob,
  LayoutConfig,
} from "../types/api";
import { GeneratedVideosGrid } from "./GeneratedVideosGrid";
import { StageCanvasEditor } from "./StageCanvasEditor";

interface ThreadsGeneratorPageProps {
  generatedVideos: GeneratedVideoItem[];
  onJobsCreated: (jobs: GenerationJob[]) => void;
  onRefreshVideos: () => void;
  onSelectForPublish: (video: GeneratedVideoItem) => void;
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
  onJobsCreated,
  onRefreshVideos,
  onSelectForPublish,
}: ThreadsGeneratorPageProps) {
  const [urlsText, setUrlsText] = useState("");
  const [commentMode, setCommentMode] = useState<CommentMode>("top_likes_no_author");
  const [maxComments, setMaxComments] = useState(8);
  const [voiceSpeed, setVoiceSpeed] = useState(1.25);

  const [flags, setFlags] = useState<StoredGenFlags>(loadInitialFlags);
  const [layout, setLayout] = useState<LayoutConfig>(() =>
    loadInitialLayout(loadInitialFlags().hideUsername)
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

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
                  onChange={(e) => setVoiceSpeed(Math.max(0.7, Number(e.target.value) || 1.25))}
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
      />
    </div>
  );
}
