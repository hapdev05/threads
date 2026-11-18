import { useEffect, useState } from "react";
import {
  CalendarClock,
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  Play,
  RefreshCw,
  Send,
  Trash2,
  X,
} from "lucide-react";
import type { GeneratedVideoItem } from "../types/api";

interface GeneratedVideosGridProps {
  videos: GeneratedVideoItem[];
  onRefresh: () => void;
  onSelectForPublish: (video: GeneratedVideoItem) => void;
  onDeleteVideo: (video: GeneratedVideoItem) => Promise<void>;
}

function formatScheduledBadge(scheduledAt?: string): string {
  const raw = (scheduledAt || "").trim();
  if (!raw) return "Đã lên lịch";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return "Đã lên lịch";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  return `Lịch ${hh}:${mm} · ${dd}/${mo}`;
}

export function GeneratedVideosGrid({
  videos,
  onRefresh,
  onSelectForPublish,
  onDeleteVideo,
}: GeneratedVideosGridProps) {
  const [filter, setFilter] = useState<"pending" | "scheduled" | "published" | "all">("pending");
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [brokenThumbs, setBrokenThumbs] = useState<Record<string, boolean>>({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingPath, setDeletingPath] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState("");

  const pendingCount = videos.filter((v) => v.publish_status === "pending").length;
  const scheduledCount = videos.filter((v) => v.publish_status === "scheduled").length;
  const publishedCount = videos.filter((v) => v.publish_status === "published").length;

  const filtered = videos.filter((v) => {
    if (filter === "pending") return v.publish_status === "pending";
    if (filter === "scheduled") return v.publish_status === "scheduled";
    if (filter === "published") return v.publish_status === "published";
    return true;
  });

  useEffect(() => {
    if (playingId && !filtered.some((v) => v.id === playingId)) {
      setPlayingId(null);
    }
  }, [filtered, playingId]);

  useEffect(() => {
    if (!confirmDeleteId) return;
    const timer = window.setTimeout(() => setConfirmDeleteId(null), 4500);
    return () => window.clearTimeout(timer);
  }, [confirmDeleteId]);

  // Exact-second auto-reconcile trigger when the nearest scheduled publish time elapses
  useEffect(() => {
    let minDelayMs: number | null = null;
    const now = Date.now();
    for (const v of videos) {
      if (v.publish_status !== "scheduled" || !v.scheduled_at) continue;
      const ts = Date.parse(v.scheduled_at);
      if (Number.isNaN(ts)) continue;
      const delay = Math.max(400, ts - now + 500);
      if (minDelayMs === null || delay < minDelayMs) {
        minDelayMs = delay;
      }
    }
    if (minDelayMs === null) return;
    // Cap timer at 1 hour to avoid 32-bit setTimeout overflow (~24.8 days)
    const clampedDelay = Math.min(minDelayMs, 3_600_000);
    const timer = window.setTimeout(() => onRefresh(), clampedDelay);
    return () => window.clearTimeout(timer);
  }, [videos, onRefresh]);

  const executeDelete = async (item: GeneratedVideoItem) => {
    if (deletingPath) return;
    setDeleteError("");
    setConfirmDeleteId(null);
    if (playingId === item.id) {
      setPlayingId(null);
    }
    setDeletingPath(item.video_rel_path);
    try {
      await onDeleteVideo(item);
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : "Không thể xóa video và thư mục dự án."
      );
    } finally {
      setDeletingPath(null);
    }
  };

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
          <strong>Lên lịch ({scheduledCount})</strong>, <strong>Đã đăng ({publishedCount})</strong>{" "}
          hoặc <strong>Tất cả ({videos.length})</strong> để xem lại thành phẩm.
        </>
      );
    }
    if (filter === "scheduled") {
      return <>Chưa có video nào được hẹn giờ lên lịch.</>;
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
              className={`filter-chip ${filter === "scheduled" ? "active" : ""}`}
              onClick={() => setFilter("scheduled")}
            >
              Lên lịch ({scheduledCount})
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

      {deleteError && (
        <div className="alert-error" style={{ marginBottom: 12 }}>
          {deleteError}
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="muted" style={{ padding: "20px 8px", textAlign: "center" }}>
          {renderEmptyMessage()}
        </div>
      ) : (
        <div className="gen-grid">
          {filtered.map((item) => {
            const isPending = item.publish_status === "pending";
            const isPublishing = item.publish_status === "publishing";
            const isScheduled = item.publish_status === "scheduled";
            const isPlaying = playingId === item.id;
            const isConfirmingDelete = confirmDeleteId === item.id;
            const isDeleting = deletingPath === item.video_rel_path;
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

                    <div className="gen-card-top-actions">
                      {isConfirmingDelete ? (
                        <div className="gen-delete-confirm-pill" role="group" aria-label="Xác nhận xóa dự án">
                          <span>Xóa dự án?</span>
                          <button
                            type="button"
                            className="gen-confirm-yes"
                            disabled={isDeleting}
                            onClick={(e) => {
                              e.stopPropagation();
                              void executeDelete(item);
                            }}
                          >
                            {isDeleting ? "..." : "Xóa"}
                          </button>
                          <button
                            type="button"
                            className="gen-confirm-no"
                            onClick={(e) => {
                              e.stopPropagation();
                              setConfirmDeleteId(null);
                            }}
                          >
                            Hủy
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          className="gen-card-delete-btn"
                          disabled={isPublishing || isDeleting}
                          title={
                            isPublishing
                              ? "Video đang được tải lên kênh, không thể xóa"
                              : "Xóa video & toàn bộ thư mục dự án (Shift+Click xóa nhanh)"
                          }
                          aria-label={`Xóa video ${item.title}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (e.shiftKey) {
                              void executeDelete(item);
                            } else {
                              setConfirmDeleteId(item.id);
                            }
                          }}
                        >
                          {isDeleting ? (
                            <Loader2 size={13} className="spin" />
                          ) : (
                            <Trash2 size={13} />
                          )}
                        </button>
                      )}
                    </div>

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
                        {isScheduled && (
                          <span
                            className="status-badge status-scheduled gen-overlay-badge"
                            title={item.scheduled_at ? `Hẹn đăng lúc: ${item.scheduled_at}` : "Đã lên lịch"}
                          >
                            <CalendarClock size={11} />
                            {formatScheduledBadge(item.scheduled_at)}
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
