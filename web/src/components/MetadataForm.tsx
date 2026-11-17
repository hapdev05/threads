import { useRef, useState } from "react";
import { BookmarkPlus, Camera, ImagePlus, Rocket, Sparkles, Trash2 } from "lucide-react";
import { uploadThumbnail } from "../api/client";
import type { MetadataPreset, StoredThumbnail } from "../types/api";

interface MetadataFormProps {
  title: string;
  description: string;
  keywords: string[];
  visibility: "PUBLIC" | "PRIVATE" | "UNLISTED";
  publishAt: string;
  dryRun: boolean;
  thumbnail: StoredThumbnail | null;
  hasVideo: boolean;
  canSubmit: boolean;
  submitting: boolean;
  presets: MetadataPreset[];
  onChangeTitle: (v: string) => void;
  onChangeDescription: (v: string) => void;
  onChangeKeywords: (v: string[]) => void;
  onChangeVisibility: (v: "PUBLIC" | "PRIVATE" | "UNLISTED") => void;
  onChangePublishAt: (v: string) => void;
  onChangeDryRun: (v: boolean) => void;
  onChangeThumbnail: (t: StoredThumbnail | null) => void;
  onApplyPreset: (preset: MetadataPreset) => void;
  onSavePreset: (name: string) => void;
  onSubmit: () => void;
}

export function MetadataForm({
  title,
  description,
  keywords,
  visibility,
  publishAt,
  dryRun,
  thumbnail,
  hasVideo,
  canSubmit,
  submitting,
  presets,
  onChangeTitle,
  onChangeDescription,
  onChangeKeywords,
  onChangeVisibility,
  onChangePublishAt,
  onChangeDryRun,
  onChangeThumbnail,
  onApplyPreset,
  onSavePreset,
  onSubmit,
}: MetadataFormProps) {
  const [tagDraft, setTagDraft] = useState("");
  const [presetName, setPresetName] = useState("");
  const [showPresetSave, setShowPresetSave] = useState(false);
  const [uploadingThumb, setUploadingThumb] = useState(false);
  const [thumbError, setThumbError] = useState("");
  const thumbInputRef = useRef<HTMLInputElement | null>(null);

  const handleThumbFile = async (blob: Blob, filename: string) => {
    setThumbError("");
    setUploadingThumb(true);
    try {
      const stored = await uploadThumbnail(blob, filename);
      onChangeThumbnail(stored);
    } catch (err) {
      setThumbError(err instanceof Error ? err.message : "Upload thumbnail thất bại.");
    } finally {
      setUploadingThumb(false);
    }
  };

  const handleCaptureFrame = () => {
    const videoEl = document.getElementById("studio-video-preview") as HTMLVideoElement | null;
    if (!videoEl || !videoEl.videoWidth || !videoEl.videoHeight) {
      setThumbError("Video chưa sẵn sàng để chụp frame (hãy bấm Play/Load video trước).");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = videoEl.videoWidth;
    canvas.height = videoEl.videoHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (blob) {
          void handleThumbFile(blob, `frame_${Math.round(videoEl.currentTime || 0)}s.png`);
        }
      },
      "image/png",
      0.95
    );
  };

  const commitTag = (rawInput?: string) => {
    const source = rawInput !== undefined ? rawInput : tagDraft;
    const parts = source
      .split(/[,，\n]+/)
      .map((s) => s.trim().replace(/^#+/, "").trim())
      .filter(Boolean);
    if (parts.length > 0) {
      const merged = [...keywords];
      for (const p of parts) {
        if (!merged.includes(p)) merged.push(p);
      }
      onChangeKeywords(merged);
    }
    setTagDraft("");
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
            onClick={() => setShowPresetSave((s) => !s)}
          >
            <BookmarkPlus size={13} />
            Lưu mẫu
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

      <div className="form-grid">
        <div className="meta-split">
          {/* Cột 1 (30%): Thumbnail */}
          <div className="thumb-col">
            <label className="field-label">
              <span>Ảnh bìa (Thumbnail)</span>
            </label>
            <input
              ref={thumbInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void handleThumbFile(f, f.name);
                e.target.value = "";
              }}
            />
            <div
              className={`thumb-drop-card ${thumbnail ? "has-image" : ""}`}
              onClick={() => thumbInputRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const f = e.dataTransfer.files?.[0];
                if (f) void handleThumbFile(f, f.name);
              }}
              title="Bấm hoặc kéo thả ảnh thumbnail vào đây"
            >
              {thumbnail ? (
                <img src={thumbnail.preview_url} alt="Thumbnail preview" />
              ) : (
                <>
                  <ImagePlus size={26} />
                  <span style={{ fontSize: 12.5, fontWeight: 600 }}>
                    {uploadingThumb ? "Đang tải..." : "Chọn / Kéo ảnh bìa"}
                  </span>
                  <span className="dim">PNG, JPG, WebP</span>
                </>
              )}
            </div>

            <div className="thumb-actions">
              <button
                type="button"
                className="btn btn-sm"
                disabled={uploadingThumb}
                onClick={() => thumbInputRef.current?.click()}
              >
                <ImagePlus size={13} />
                {thumbnail ? "Đổi ảnh" : "Chọn ảnh"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!hasVideo || uploadingThumb}
                onClick={handleCaptureFrame}
                title="Cắt khung hình hiện tại từ video preview ở Bước 1"
              >
                <Camera size={13} />
                Lấy frame
              </button>
              {thumbnail && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => onChangeThumbnail(null)}
                  title="Xóa thumbnail"
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>

            {thumbnail && (
              <div className="dim">
                {thumbnail.filename} · {Math.round(thumbnail.size_bytes / 1024)} KB
              </div>
            )}
            {thumbError && <div className="alert-error">{thumbError}</div>}
          </div>

          {/* Cột 2 (70%): Tiêu đề, Mô tả, Hashtag, Visibility & Hẹn giờ */}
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
              </label>
              <div className="tag-input-box">
                {keywords.map((kw) => (
                  <span key={kw} className="tag-chip">
                    #{kw}
                    <button
                      type="button"
                      onClick={() => onChangeKeywords(keywords.filter((k) => k !== kw))}
                      aria-label={`Xóa ${kw}`}
                    >
                      ×
                    </button>
                  </span>
                ))}
                <input
                  className="tag-raw-input"
                  placeholder="shorts, threads, tam_su..."
                  value={tagDraft}
                  onChange={(e) => setTagDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === ",") {
                      e.preventDefault();
                      commitTag();
                    } else if (e.key === "Backspace" && !tagDraft && keywords.length > 0) {
                      onChangeKeywords(keywords.slice(0, -1));
                    }
                  }}
                  onBlur={() => commitTag()}
                />
              </div>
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
                </label>
                <input
                  type="datetime-local"
                  className="input"
                  value={publishAt}
                  onChange={(e) => onChangePublishAt(e.target.value)}
                />
              </div>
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
          disabled={!canSubmit || submitting}
          onClick={onSubmit}
        >
          <Rocket size={17} />
          {submitting ? "Đang đưa vào hàng đợi..." : "Đăng Video Lên Các Kênh Đã Chọn"}
        </button>
      </div>
    </section>
  );
}
