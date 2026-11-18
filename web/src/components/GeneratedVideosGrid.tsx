import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  Play,
  RefreshCw,
  Send,
  X,
} from "lucide-react";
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
  const [filter, setFilter] = useState<"pending" | "published" | "all">("pending");
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [brokenThumbs, setBrokenThumbs] = useState<Record<string, boolean>>({});

  const pendingCount = videos.filter((v) => v.publish_status === "pending").length;
  const publishedCount = videos.filter((v) => v.publish_status === "published").length;

  const filtered = videos.filter((v) => {
    if (filter === "pending") return v.publish_status === "pending";
    if (filter === "published") return v.publish_status === "published";
    return true;
  });

  useEffect(() => {
    if (playingId && !filtered.some((v) => v.id === playingId)) {
      setPlayingId(null);
    }
  }, [filtered, playingId]);

  const renderEmptyMessage = () => {
    if (videos.length === 0) {
      return (
        <>
          Chưa có video nào được tạo. Dán link Threads ở trên và bấm{" "}
          <strong>Tạo Video Đa Luồng</strong>.
        </>
      );
    }
    if (filter === "pending") {
      return (
        <>
          Không có video nào đang chờ đăng. Chuyển sang mục{" "}
          <strong>Đã đăng ({publishedCount})</strong> hoặc <strong>Tất cả ({videos.length})</strong>{" "}
          để xem lại thành phẩm.
        </>
      );
    }
    return <>Chưa có video nào ở trạng thái đã đăng.</>;
  };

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
            <button
              type="button"
              className={`filter-chip ${filter === "all" ? "active" : ""}`}
              onClick={() => setFilter("all")}
            >
              Tất cả ({videos.length})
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
          {renderEmptyMessage()}
        </div>
      ) : (
        <div className="gen-grid">
          {filtered.map((item) => {
            const isPending = item.publish_status === "pending";
            const isPublishing = item.publish_status === "publishing";
            const isPlaying = playingId === item.id;
            const hasCoverArt = Boolean(item.thumbnail_url && !brokenThumbs[item.id]);

            return (
              <article
                key={item.id}
                className={`gen-video-card ${isPlaying ? "is-playing" : ""}`}
              >
                {isPlaying ? (
                  <>
                    <video
                      className="gen-video-media"
                      src={item.preview_url}
                      width={360}
                      height={640}
                      controls
                      autoPlay
                      playsInline
                      onEnded={() => setPlayingId(null)}
                    />
                    <div className="gen-playing-topbar">
                      <button
                        type="button"
                        className="btn btn-sm btn-primary gen-playing-action"
                        onClick={() => onSelectForPublish(item)}
                      >
                        <Send size={11} />
                        Đăng bài
                      </button>
                      <button
                        type="button"
                        className="gen-close-play-btn"
                        onClick={() => setPlayingId(null)}
                        aria-label="Đóng trình phát video"
                        title="Đóng trình phát"
                      >
                        <X size={14} />
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    {hasCoverArt ? (
                      <img
                        className="gen-video-media"
                        src={item.thumbnail_url}
                        alt={item.title}
                        loading="lazy"
                        onError={() =>
                          setBrokenThumbs((prev) => ({ ...prev, [item.id]: true }))
                        }
                      />
                    ) : (
                      <video
                        className="gen-video-media"
                        src={item.preview_url}
                        width={360}
                        height={640}
                        playsInline
                        preload="metadata"
                        {...({ loading: "lazy" } as Record<string, string>)}
                      />
                    )}

                    <button
                      type="button"
                      className="gen-play-trigger"
                      onClick={() => setPlayingId(item.id)}
                      aria-label={`Phát video: ${item.title}`}
                    >
                      <span className="gen-play-circle" aria-hidden="true">
                        <Play size={20} fill="currentColor" style={{ marginLeft: 2 }} />
                      </span>
                    </button>

                    <footer className="gen-video-overlay">
                      <h3 className="gen-video-title" title={item.title}>
                        {item.title}
                      </h3>

                      <div className="gen-video-meta">
                        <span>
                          {item.duration_sec > 0 ? `${item.duration_sec}s · ` : ""}
                          {(item.size_bytes / (1024 * 1024)).toFixed(1)} MB
                        </span>
                        {item.published_links.length > 0 && (
                          <a
                            href={item.published_links[0]}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="gen-overlay-link"
                            title="Mở video đã đăng"
                          >
                            Xem bài
                            <ExternalLink size={11} />
                          </a>
                        )}
                      </div>

                      <div className="gen-video-footer-row">
                        {isPending && (
                          <span className="status-badge status-queued gen-overlay-badge">
                            <Clock size={11} />
                            Đang chờ
                          </span>
                        )}
                        {isPublishing && (
                          <span className="status-badge status-running gen-overlay-badge">
                            <Loader2 size={11} className="spin" />
                            Đang đăng
                          </span>
                        )}
                        {item.publish_status === "published" && (
                          <span className="status-badge status-completed gen-overlay-badge">
                            <CheckCircle2 size={11} />
                            Đã đăng
                          </span>
                        )}

                        <button
                          type="button"
                          className="btn btn-sm btn-primary gen-overlay-publish-btn"
                          onClick={() => onSelectForPublish(item)}
                        >
                          <Send size={12} />
                          Đăng bài
                        </button>
                      </div>
                    </footer>
                  </>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
