import { useState } from "react";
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

const DEFAULT_LAYOUT: LayoutConfig = {
  card_x_pct: 50,
  card_y_pct: 28,
  card_scale_pct: 108,
  card_radius_px: 0,
  card_theme: "light",
  hide_username: false,
  sub_enabled: true,
  sub_x_pct: 50,
  sub_y_pct: 64,
  sub_w_pct: 86,
  sub_h_pct: 26,
  sub_radius_px: 0,
  sub_fit: "cover",
};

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
  const [hideUsername, setHideUsername] = useState(false);
  const [requireReview, setRequireReview] = useState(true);
  const [layout, setLayout] = useState<LayoutConfig>(DEFAULT_LAYOUT);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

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
        hide_username: hideUsername,
        require_review: requireReview,
        layout: { ...layout, hide_username: hideUsername },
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
        {/* Card 1: Dán link Threads & Cấu hình */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <span className="step-badge">1</span>
              Nhập Link Threads ({parsedUrls.length} link)
            </div>
          </div>

          <div className="form-grid">
            <div>
              <textarea
                className="textarea"
                style={{ minHeight: 150, fontFamily: "ui-monospace, monospace", fontSize: 12.5 }}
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

            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={hideUsername}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setHideUsername(checked);
                    setLayout((prev) => ({ ...prev, hide_username: checked }));
                  }}
                />
                Che tên tài khoản
              </label>

              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={requireReview}
                  onChange={(e) => setRequireReview(e.target.checked)}
                />
                Duyệt và sửa từ viết tắt trước khi xuất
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

        {/* Card 2: Sân khấu 9:16 kéo thả */}
        <StageCanvasEditor
          layout={layout}
          onChange={setLayout}
          onReset={() => setLayout({ ...DEFAULT_LAYOUT, hide_username: hideUsername })}
        />
      </div>

      {/* Card 3: Grid Video Đã Tạo (ẩn JSON sidecar) */}
      <GeneratedVideosGrid
        videos={generatedVideos}
        onRefresh={onRefreshVideos}
        onSelectForPublish={onSelectForPublish}
      />
    </div>
  );
}
