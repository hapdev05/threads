import { useState } from "react";
import { CheckCircle2, Clock, ExternalLink, Loader2, RefreshCw, Send } from "lucide-react";
import type { GeneratedVideoItem } from "../types/api";

interface GeneratedVideosGridProps {
  videos: GeneratedVideoItem[];
  onRefresh: () => void;
  onSelectForPublish: (video: GeneratedVideoItem) => void;
}

export function GeneratedVideosGrid({
  videos,
  onRefresh,
  onSelectForPublish,
}: GeneratedVideosGridProps) {
  const [filter, setFilter] = useState<"all" | "pending" | "published">("all");

  const pendingCount = videos.filter((v) => v.publish_status === "pending").length;
  const publishedCount = videos.filter((v) => v.publish_status === "published").length;

  const filtered = videos.filter((v) => {
    if (filter === "pending") return v.publish_status === "pending";
    if (filter === "published") return v.publish_status === "published";
    return true;
  });

  return (
    <section className="card">
      <div className="card-header" style={{ flexWrap: "wrap" }}>
        <div className="card-title">
          <span className="step-badge">3</span>
          Video Đã Tạo ({videos.length})
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div className="chip-row" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className={`filter-chip ${filter === "all" ? "active" : ""}`}
              onClick={() => setFilter("all")}
            >
              Tất cả ({videos.length})
            </button>
            <button
              type="button"
              className={`filter-chip ${filter === "pending" ? "active" : ""}`}
              onClick={() => setFilter("pending")}
            >
              Đang chờ ({pendingCount})
            </button>
            <button
              type="button"
              className={`filter-chip ${filter === "published" ? "active" : ""}`}
              onClick={() => setFilter("published")}
            >
              Đã đăng ({publishedCount})
            </button>
          </div>

          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <RefreshCw size={13} />
            Làm mới
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="muted" style={{ padding: "20px 8px", textAlign: "center" }}>
          Chưa có video nào được tạo trong phiên này. Dán link Threads ở trên và bấm{" "}
          <strong>Tạo Video Đa Luồng</strong>.
        </div>
      ) : (
        <div className="gen-grid">
          {filtered.map((item) => {
            const isPending = item.publish_status === "pending";
            const isPublishing = item.publish_status === "publishing";
            return (
              <div key={item.id} className="gen-video-card">
                <video
                  className="gen-video-player"
                  src={item.preview_url}
                  controls
                  playsInline
                  preload="metadata"
                />
                <div className="gen-video-body">
                  <div className="gen-video-title" title={item.title}>
                    {item.title}
                  </div>
                  <div className="dim">
                    {item.duration_sec > 0 ? `${item.duration_sec}s · ` : ""}
                    {(item.size_bytes / (1024 * 1024)).toFixed(1)} MB
                  </div>

                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, marginTop: "auto" }}>
                    {isPending && (
                      <span className="status-badge status-queued">
                        <Clock size={12} />
                        Đang chờ
                      </span>
                    )}
                    {isPublishing && (
                      <span className="status-badge status-running">
                        <Loader2 size={12} className="spin" />
                        Đang đăng
                      </span>
                    )}
                    {item.publish_status === "published" && (
                      <span className="status-badge status-completed">
                        <CheckCircle2 size={12} />
                        Đã đăng
                      </span>
                    )}

                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() => onSelectForPublish(item)}
                    >
                      <Send size={12} />
                      Đăng bài
                    </button>
                  </div>

                  {item.published_links.length > 0 && (
                    <a
                      href={item.published_links[0]}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="link-btn"
                      style={{ justifyContent: "center" }}
                    >
                      Xem video đã đăng
                      <ExternalLink size={12} />
                    </a>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
