import { useRef, useState } from "react";
import { Film, FolderOpen, UploadCloud } from "lucide-react";
import { uploadVideoWithProgress } from "../api/client";
import type { StoredVideo } from "../types/api";

interface VideoPickerProps {
  selectedVideo: StoredVideo | null;
  outputs: StoredVideo[];
  onSelectVideo: (video: StoredVideo) => void;
  onRefreshOutputs: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function VideoPicker({
  selectedVideo,
  outputs,
  onSelectVideo,
  onRefreshOutputs,
}: VideoPickerProps) {
  const [tab, setTab] = useState<"upload" | "output">("upload");
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");
  const [localPreview, setLocalPreview] = useState<string>("");
  const inputRef = useRef<HTMLInputElement | null>(null);

  const handleFile = async (file: File) => {
    setError("");
    setUploading(true);
    setProgress(0);
    const blobUrl = URL.createObjectURL(file);
    setLocalPreview(blobUrl);
    try {
      const stored = await uploadVideoWithProgress(file, setProgress);
      onSelectVideo(stored);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload thất bại.");
    } finally {
      setUploading(false);
    }
  };

  const previewSrc =
    selectedVideo?.source_type === "upload" && localPreview
      ? localPreview
      : selectedVideo?.preview_url || "";

  return (
    <section className="card">
      <div className="card-header">
        <div className="card-title">
          <span className="step-badge">1</span>
          Chọn hoặc Tải Video Lên
        </div>
        <div className="tabs">
          <button
            type="button"
            className={`tab-btn ${tab === "upload" ? "active" : ""}`}
            onClick={() => setTab("upload")}
          >
            <UploadCloud size={14} />
            Tải từ máy
          </button>
          <button
            type="button"
            className={`tab-btn ${tab === "output" ? "active" : ""}`}
            onClick={() => {
              setTab("output");
              onRefreshOutputs();
            }}
          >
            <FolderOpen size={14} />
            Từ Output ({outputs.length})
          </button>
        </div>
      </div>

      <div className="video-layout">
        <div>
          {tab === "upload" ? (
            <div
              className={`dropzone ${dragging ? "dragging" : ""}`}
              onClick={() => inputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                const file = e.dataTransfer.files?.[0];
                if (file) void handleFile(file);
              }}
            >
              <input
                ref={inputRef}
                type="file"
                accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.mkv,.webm"
                style={{ display: "none" }}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void handleFile(file);
                }}
              />
              <div className="dropzone-icon">
                <UploadCloud size={22} />
              </div>
              <div style={{ fontWeight: 600, fontSize: 14 }}>
                {uploading
                  ? `Đang tải lên (${progress}%)...`
                  : "Kéo thả video vào đây hoặc bấm để chọn"}
              </div>
              <div className="dim" style={{ marginTop: 4 }}>
                Hỗ trợ MP4, MOV, MKV, WebM · Tối đa 1 GB
              </div>
              {uploading && (
                <div className="progress-bar-wrap">
                  <div className="progress-bar-fill" style={{ width: `${progress}%` }} />
                </div>
              )}
            </div>
          ) : (
            <div className="output-list">
              {outputs.length === 0 ? (
                <div className="muted" style={{ padding: 12 }}>
                  Chưa có video nào trong thư mục <code>output/</code>.
                </div>
              ) : (
                outputs.map((item) => {
                  const isSelected =
                    selectedVideo?.source_type === "output" &&
                    selectedVideo.source_id === item.source_id;
                  return (
                    <button
                      key={item.source_id}
                      type="button"
                      className={`output-item ${isSelected ? "selected" : ""}`}
                      onClick={() => {
                        setLocalPreview("");
                        onSelectVideo(item);
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div
                          style={{
                            fontWeight: 600,
                            fontSize: 13,
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {item.filename}
                        </div>
                        <div className="dim">{item.source_id}</div>
                      </div>
                      <span className="dim" style={{ flexShrink: 0 }}>
                        {formatBytes(item.size_bytes)}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          )}

          {selectedVideo && (
            <div
              className="muted"
              style={{
                marginTop: 10,
                display: "flex",
                justifyContent: "space-between",
                gap: 8,
              }}
            >
              <span>
                Đã chọn: <strong>{selectedVideo.filename}</strong>
              </span>
              <span>{formatBytes(selectedVideo.size_bytes)}</span>
            </div>
          )}

          {error && (
            <div className="alert-error" style={{ marginTop: 10 }}>
              {error}
            </div>
          )}
        </div>

        <div className="preview-box">
          {previewSrc ? (
            <video id="studio-video-preview" src={previewSrc} controls playsInline muted />
          ) : (
            <div>
              <Film size={24} style={{ marginBottom: 6, opacity: 0.6 }} />
              <div>Preview 9:16</div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
