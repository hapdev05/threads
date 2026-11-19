import { useEffect, useState } from "react";
import { BookmarkPlus, Check, Film, ImageOff, Loader2, Rocket, Sparkles } from "lucide-react";
import { generateAiMetadata } from "../api/client";
import type { MetadataPreset, StoredThumbnail, StoredVideo } from "../types/api";
import { GeminiIcon } from "./GeminiIcon";
import { HashtagInput } from "./HashtagInput";

export interface PublishScheduleBounds {
  minMinutes: number;
  maxDays: number;
  hasTikTok: boolean;
}

export function getPublishScheduleBounds(selectedPlatforms?: string[]): PublishScheduleBounds {
  const hasTikTok = Boolean(selectedPlatforms?.some((p) => p.toLowerCase() === "tiktok"));
  return hasTikTok
    ? { minMinutes: 15, maxDays: 10, hasTikTok: true }
    : { minMinutes: 5, maxDays: 365, hasTikTok: false };
}

export function formatDateTimeLocal(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function validatePublishAt(
  publishAt: string,
  selectedPlatforms?: string[],
  nowMs: number = Date.now()
): string {
  const raw = (publishAt || "").trim();
  if (!raw) return "";

  const targetMs = new Date(raw).getTime();
  if (Number.isNaN(targetMs)) {
    return "Định dạng thời gian hẹn đăng không hợp lệ.";
  }

  const { minMinutes, maxDays, hasTikTok } = getPublishScheduleBounds(selectedPlatforms);
  if (targetMs <= nowMs) {
    return "Thời gian hẹn đăng phải ở tương lai.";
  }

  const minMs = nowMs + minMinutes * 60 * 1000;
  if (targetMs < minMs) {
    return hasTikTok
      ? `TikTok yêu cầu hẹn đăng sau hiện tại ít nhất ${minMinutes} phút.`
      : `Thời gian hẹn đăng cần sau hiện tại ít nhất ${minMinutes} phút.`;
  }

  const maxMs = nowMs + maxDays * 24 * 60 * 60 * 1000;
  if (targetMs > maxMs) {
    return hasTikTok
      ? `TikTok chỉ hỗ trợ hẹn đăng tối đa ${maxDays} ngày tới.`
      : `Thời gian hẹn đăng không được vượt quá ${maxDays} ngày tới.`;
  }

  return "";
}

interface MetadataFormProps {
  selectedVideo: StoredVideo | null;
  selectedPlatforms?: string[];
  videoPreviewUrl: string;
  availableThumbnails: StoredThumbnail[];
  loadingThumbnails: boolean;
  title: string;
  description: string;
  keywords: string[];
  defaultHashtags?: string[];
  hasDismissedDefaultHashtags?: boolean;
  visibility: "PUBLIC" | "PRIVATE" | "UNLISTED";
  publishAt: string;
  dryRun: boolean;
  thumbnail: StoredThumbnail | null;
  canSubmit: boolean;
  submitting: boolean;
  presets: MetadataPreset[];
  onChangeTitle: (v: string) => void;
  onChangeDescription: (v: string) => void;
  onChangeKeywords: (v: string[]) => void;
  onDismissDefaultHashtag?: (tag: string) => void;
  onRestoreDefaultHashtags?: () => void;
  onChangeVisibility: (v: "PUBLIC" | "PRIVATE" | "UNLISTED") => void;
  onChangePublishAt: (v: string) => void;
  onChangeDryRun: (v: boolean) => void;
  onChangeThumbnail: (t: StoredThumbnail | null) => void;
  onApplyPreset: (preset: MetadataPreset) => void;
  onSavePreset: (name: string) => void;
  onSubmit: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function MetadataForm({
  selectedVideo,
  selectedPlatforms,
  videoPreviewUrl,
  availableThumbnails,
  loadingThumbnails,
  title,
  description,
  keywords,
  defaultHashtags = [],
  hasDismissedDefaultHashtags = false,
  visibility,
  publishAt,
  dryRun,
  thumbnail,
  canSubmit,
  submitting,
  presets,
  onChangeTitle,
  onChangeDescription,
  onChangeKeywords,
  onDismissDefaultHashtag,
  onRestoreDefaultHashtags,
  onChangeVisibility,
  onChangePublishAt,
  onChangeDryRun,
  onChangeThumbnail,
  onApplyPreset,
  onSavePreset,
  onSubmit,
}: MetadataFormProps) {
  const [presetName, setPresetName] = useState("");
  const [showPresetSave, setShowPresetSave] = useState(false);

  const [showAiBar, setShowAiBar] = useState(false);
  const [aiPrompt, setAiPrompt] = useState("");
  const [generatingAi, setGeneratingAi] = useState(false);
  const [aiError, setAiError] = useState("");
  const [aiSuccessNote, setAiSuccessNote] = useState("");

  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    setNowMs(Date.now());
    const id = window.setInterval(() => setNowMs(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, [publishAt, selectedPlatforms]);

  const scheduleBounds = getPublishScheduleBounds(selectedPlatforms);
  const minPublishAt = formatDateTimeLocal(new Date(nowMs + scheduleBounds.minMinutes * 60 * 1000));
  const maxPublishAt = formatDateTimeLocal(
    new Date(nowMs + scheduleBounds.maxDays * 24 * 60 * 60 * 1000)
  );
  const publishAtError = validatePublishAt(publishAt, selectedPlatforms, nowMs);

  const handleGenerateAi = async () => {
    setAiError("");
    setAiSuccessNote("");
    setGeneratingAi(true);
    try {
      const meta = await generateAiMetadata({
        source_type: selectedVideo?.source_type || "",
        source_id: selectedVideo?.source_id || "",
        video_filename: selectedVideo?.filename || "",
        title,
        description,
        keywords,
        prompt: aiPrompt,
        platforms: selectedPlatforms && selectedPlatforms.length > 0 ? selectedPlatforms : undefined,
      });
      onChangeTitle(meta.title);
      onChangeDescription(meta.description);
      if (meta.keywords.length > 0) {
        onChangeKeywords(meta.keywords);
      }
      setAiSuccessNote(`Đã tạo bộ Metadata High CTR (${meta.keywords.length} hashtag).`);
      setTimeout(() => setAiSuccessNote(""), 4500);
    } catch (err) {
      setAiError(err instanceof Error ? err.message : "Không thể tạo Metadata bằng Gemini.");
    } finally {
      setGeneratingAi(false);
    }
  };

  return (
    <section className="card">
      <div className="card-header">
        <div className="card-title">
          <span className="step-badge">3</span>
          Nội dung & Cấu hình Đăng bài
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {presets.length > 0 && (
            <select
              className="select"
              style={{ width: "auto", padding: "5px 10px", fontSize: 12 }}
              defaultValue=""
              onChange={(e) => {
                const found = presets.find((p) => p.id === e.target.value);
                if (found) onApplyPreset(found);
                e.target.value = "";
              }}
            >
              <option value="" disabled>
                Áp dụng Preset...
              </option>
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setShowPresetSave((s) => !s);
              setShowAiBar(false);
            }}
          >
            <BookmarkPlus size={13} />
            Lưu mẫu
          </button>
          <button
            type="button"
            className={`btn btn-sm btn-gemini ${showAiBar ? "active" : ""}`}
            onClick={() => {
              setShowAiBar((s) => !s);
              setShowPresetSave(false);
              setAiError("");
            }}
          >
            <GeminiIcon size={14} />
            Generate
          </button>
        </div>
      </div>

      {showPresetSave && (
        <div
          style={{
            display: "flex",
            gap: 8,
            marginBottom: 12,
            padding: 10,
            borderRadius: 9,
            background: "var(--bg-input)",
            border: "1px solid var(--border)",
          }}
        >
          <input
            className="input"
            placeholder="Tên mẫu (vd: Shorts Hài, Kể chuyện đêm)..."
            value={presetName}
            onChange={(e) => setPresetName(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              if (presetName.trim()) {
                onSavePreset(presetName.trim());
                setPresetName("");
                setShowPresetSave(false);
              }
            }}
          >
            Lưu
          </button>
        </div>
      )}

      {showAiBar && (
        <div className="ai-prompt-bar">
          <div className="ai-prompt-row">
            <input
              className="input"
              placeholder="Nhập định hướng riêng (vd: Giật tít tò mò kiểu drama công sở, giọng hài GenZ...) hoặc để trống dùng chuẩn High CTR"
              value={aiPrompt}
              disabled={generatingAi}
              onChange={(e) => setAiPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !generatingAi) {
                  e.preventDefault();
                  void handleGenerateAi();
                }
              }}
            />
            <button
              type="button"
              className="btn btn-gemini-solid"
              disabled={generatingAi}
              onClick={() => void handleGenerateAi()}
            >
              {generatingAi ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <GeminiIcon size={14} />
              )}
              {generatingAi ? "Đang tạo..." : "Tạo High CTR"}
            </button>
          </div>
          {aiError && <div className="ai-prompt-msg error">{aiError}</div>}
          {!aiError && aiSuccessNote && (
            <div className="ai-prompt-msg success">{aiSuccessNote}</div>
          )}
        </div>
      )}

      <div className="form-grid">
        <div className="meta-split">
          {/* Cột 1 (Vị trí mũi tên vàng): Video Preview 9:16 */}
          <div className="meta-preview-col">
            <label className="field-label">
              <span>Xem trước Video (9:16)</span>
            </label>
            <div className="step3-video-preview">
              {videoPreviewUrl ? (
                <video
                  key={videoPreviewUrl}
                  id="studio-video-preview"
                  src={videoPreviewUrl}
                  controls
                  playsInline
                  preload="metadata"
                />
              ) : (
                <div className="step3-video-empty">
                  <Film size={28} style={{ opacity: 0.55 }} />
                  <div style={{ fontWeight: 600, fontSize: 13 }}>Chưa chọn video</div>
                  <div className="dim">Chọn video ở Bước 1 để xem trước tại đây</div>
                </div>
              )}
            </div>
            {selectedVideo && (
              <div className="meta-preview-caption">
                <span className="meta-preview-name" title={selectedVideo.filename}>
                  {selectedVideo.filename}
                </span>
                <span className="dim" style={{ flexShrink: 0 }}>
                  {formatBytes(selectedVideo.size_bytes)}
                </span>
              </div>
            )}
          </div>

          {/* Cột 2: Tiêu đề, Mô tả, Hashtag, Visibility, Hẹn giờ & Hàng Thumbnail */}
          <div className="form-grid">
            <div>
              <label className="field-label">
                <span>Tiêu đề video (Title)</span>
                <span className="dim">{title.length}/100</span>
              </label>
              <input
                className="input"
                maxLength={100}
                placeholder="Nhập tiêu đề thu hút (để trống sẽ lấy tên file video)..."
                value={title}
                onChange={(e) => onChangeTitle(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Mô tả / Caption (Description)</span>
                <span className="dim">{description.length} ký tự</span>
              </label>
              <textarea
                className="textarea"
                placeholder="Nhập mô tả hoặc lời bình cho video..."
                value={description}
                onChange={(e) => onChangeDescription(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Hashtags / Từ khóa (nhấn Enter hoặc dấu phẩy để thêm)</span>
                {hasDismissedDefaultHashtags && onRestoreDefaultHashtags && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    style={{ padding: "1px 6px", fontSize: 11 }}
                    onClick={onRestoreDefaultHashtags}
                  >
                    Khôi phục mặc định
                  </button>
                )}
              </label>
              <HashtagInput
                tags={keywords}
                onChange={onChangeKeywords}
                pinnedTags={defaultHashtags}
                pinnedVariant="amber"
                onRemovePinnedTag={onDismissDefaultHashtag}
                placeholder="shorts, threads, tam_su..."
              />
            </div>

            <div className="two-col">
              <div>
                <label className="field-label">
                  <span>Chế độ hiển thị (Visibility)</span>
                </label>
                <select
                  className="select"
                  value={visibility}
                  onChange={(e) =>
                    onChangeVisibility(e.target.value as "PUBLIC" | "PRIVATE" | "UNLISTED")
                  }
                >
                  <option value="PUBLIC">Công khai (Public)</option>
                  <option value="UNLISTED">Không công khai (Unlisted)</option>
                  <option value="PRIVATE">Riêng tư (Private)</option>
                </select>
              </div>

              <div>
                <label className="field-label">
                  <span>Hẹn giờ đăng (Tùy chọn)</span>
                  {publishAt && (
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      style={{ padding: "1px 6px", fontSize: 11 }}
                      onClick={() => onChangePublishAt("")}
                    >
                      Xóa lịch
                    </button>
                  )}
                </label>
                <input
                  type="datetime-local"
                  className="input"
                  min={minPublishAt}
                  max={maxPublishAt}
                  aria-invalid={Boolean(publishAtError)}
                  style={publishAtError ? { borderColor: "var(--danger)" } : undefined}
                  value={publishAt}
                  onChange={(e) => onChangePublishAt(e.target.value)}
                />
                {publishAtError ? (
                  <div style={{ color: "var(--danger)", fontSize: 12, marginTop: 4 }}>
                    {publishAtError}
                  </div>
                ) : (
                  <div className="dim" style={{ fontSize: 11, marginTop: 4 }}>
                    {scheduleBounds.hasTikTok
                      ? `TikTok: tối thiểu sau ${scheduleBounds.minMinutes} phút, tối đa ${scheduleBounds.maxDays} ngày.`
                      : `Tối thiểu sau ${scheduleBounds.minMinutes} phút, tối đa ${scheduleBounds.maxDays} ngày.`}
                  </div>
                )}
              </div>
            </div>

            {/* Vị trí mũi tên đỏ: Danh sách 1 hàng ngang Thumbnail cào từ Threads */}
            <div className="thumb-strip-block">
              <div className="field-label">
                <span>
                  Ảnh bìa Thumbnail
                  {availableThumbnails.length > 0 ? ` (${availableThumbnails.length} ảnh)` : ""}
                </span>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  {thumbnail ? (
                    <>
                      <span
                        className="thumb-active-label"
                        title={thumbnail.label || thumbnail.filename}
                      >
                        Đang chọn: {thumbnail.label || thumbnail.filename}
                      </span>
                      <button
                        type="button"
                        className="thumb-clear-link"
                        onClick={() => onChangeThumbnail(null)}
                      >
                        Bỏ chọn
                      </button>
                    </>
                  ) : (
                    <span className="dim">
                      {availableThumbnails.length > 0 ? "Chưa chọn ảnh bìa" : "Mặc định từ video"}
                    </span>
                  )}
                </span>
              </div>

              {loadingThumbnails ? (
                <div className="thumb-empty-strip">
                  <Loader2 size={15} className="spin" />
                  <span>Đang tải ảnh từ bài Threads...</span>
                </div>
              ) : availableThumbnails.length > 0 ? (
                <div
                  className="thumb-row"
                  role="radiogroup"
                  aria-label="Danh sách ảnh bìa từ bài Threads"
                >
                  {availableThumbnails.map((item) => {
                    const isSelected = thumbnail?.thumbnail_id === item.thumbnail_id;
                    const isPost = item.source_kind === "post";
                    return (
                      <button
                        key={item.thumbnail_id}
                        type="button"
                        role="radio"
                        aria-checked={isSelected}
                        title={item.label ? `${item.label} · ${item.filename}` : item.filename}
                        className={`thumb-row-card ${isSelected ? "selected" : ""}`}
                        onClick={() => onChangeThumbnail(item)}
                      >
                        <img
                          src={item.preview_url}
                          alt={item.label || item.filename}
                          loading="lazy"
                        />
                        <span className={`thumb-kind-badge ${isPost ? "post" : "comment"}`}>
                          {isPost ? "Post" : "Cmt"}
                        </span>
                        {isSelected && (
                          <span className="thumb-selected-check" aria-hidden="true">
                            <Check size={11} strokeWidth={3} />
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="thumb-empty-strip">
                  <ImageOff size={15} style={{ flexShrink: 0, opacity: 0.7 }} />
                  <span>
                    {!selectedVideo
                      ? "Chọn video ở Bước 1 để hiển thị danh sách ảnh bìa từ bài Threads (nếu có)."
                      : selectedVideo.source_type === "upload"
                        ? "Video tải từ máy sẽ dùng khung hình mặc định của nền tảng."
                        : "Bài Threads này không có ảnh đính kèm — sẽ dùng khung hình mặc định của video."}
                  </span>
                </div>
              )}
            </div>
          </div>
        </div>

        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: 9,
            fontSize: 13,
            cursor: "pointer",
            padding: "8px 10px",
            borderRadius: 9,
            background: "var(--bg-input)",
            border: "1px solid var(--border)",
          }}
        >
          <input
            type="checkbox"
            checked={dryRun}
            onChange={(e) => onChangeDryRun(e.target.checked)}
          />
          <Sparkles size={15} style={{ color: "var(--warning)" }} />
          <span>
            <strong>Chế độ Dry-run (Chạy thử)</strong> — Mở trình duyệt & điền form nhưng không bấm nút Đăng thật
          </span>
        </label>

        <button
          type="button"
          className="btn btn-primary btn-lg"
          disabled={!canSubmit || submitting || Boolean(publishAtError)}
          onClick={onSubmit}
        >
          <Rocket size={17} />
          {submitting ? "Đang đưa vào hàng đợi..." : "Đăng Video Lên Các Kênh Đã Chọn"}
        </button>
      </div>
    </section>
  );
}
