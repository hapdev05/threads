import { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  Edit3,
  ExternalLink,
  Film,
  Loader2,
  RotateCcw,
  Send,
  Square,
} from "lucide-react";
import type { GenerationJob, PublishJob } from "../types/api";

interface JobQueuePanelProps {
  jobs: PublishJob[];
  genJobs: GenerationJob[];
  onRetryJob: (jobId: string, includeQuota?: boolean) => void;
  onOpenReview: (job: GenerationJob) => void;
  onCancelGenJob: (jobId: string) => void;
}

const JOB_STATUS_LABELS: Record<PublishJob["status"], string> = {
  queued: "Đang chờ",
  running: "Đang thực hiện",
  completed: "Hoàn tất",
  partial: "Xong một phần",
  failed: "Thất bại",
};

export function JobQueuePanel({
  jobs,
  genJobs,
  onRetryJob,
  onOpenReview,
  onCancelGenJob,
}: JobQueuePanelProps) {
  const [expandedLogs, setExpandedLogs] = useState<Record<string, boolean>>({});
  const [copiedLink, setCopiedLink] = useState<string>("");

  const activeGenStages = new Set(["scraping", "normalizing", "synthesizing", "rendering"]);
  const runningCount =
    jobs.filter((j) => j.status === "running").length +
    genJobs.filter((g) => activeGenStages.has(g.stage)).length;
  const queuedCount =
    jobs.filter((j) => j.status === "queued").length +
    genJobs.filter((g) => g.stage === "queued" || g.stage === "awaiting_review").length;
  const doneCount =
    jobs.filter((j) => j.status === "completed" || j.status === "partial" || j.status === "failed").length +
    genJobs.filter((g) => g.stage === "completed" || g.stage === "failed" || g.stage === "cancelled").length;

  const totalCount = jobs.length + genJobs.length;

  const toggleLogs = (jobId: string) => {
    setExpandedLogs((prev) => ({ ...prev, [jobId]: !prev[jobId] }));
  };

  const copyLink = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedLink(url);
      setTimeout(() => setCopiedLink(""), 1800);
    } catch {
      // Ignore clipboard permission errors
    }
  };

  const renderStatusIcon = (status: string) => {
    if (status === "running" || activeGenStages.has(status)) {
      return <Loader2 size={13} className="spin" />;
    }
    if (status === "queued" || status === "awaiting_review") return <Clock size={13} />;
    if (status === "completed" || status === "success") return <CheckCircle2 size={13} />;
    if (status === "quota_exceeded") return <AlertTriangle size={13} />;
    return <AlertCircle size={13} />;
  };

  const genBadgeClass = (stage: GenerationJob["stage"]) => {
    if (stage === "completed") return "status-completed";
    if (stage === "failed" || stage === "cancelled") return "status-failed";
    if (stage === "queued" || stage === "awaiting_review") return "status-queued";
    return "status-running";
  };

  return (
    <aside className="card queue-sticky">
      <div className="card-header" style={{ flexWrap: "wrap" }}>
        <div className="card-title">Hàng Đợi & Trạng Thái ({totalCount})</div>
        <div className="queue-stats">
          <span className="stat-pill running">{runningCount} đang chạy</span>
          <span className="stat-pill queued">{queuedCount} đang chờ</span>
          <span className="stat-pill done">{doneCount} đã xong</span>
        </div>
      </div>

      {totalCount === 0 ? (
        <div className="muted" style={{ padding: "24px 8px", textAlign: "center" }}>
          Chưa có job nào. Tạo video Threads hoặc đăng bài ở cột bên trái để theo dõi tại đây.
        </div>
      ) : (
        <div className="job-list">
          {/* Video Generation Jobs */}
          {genJobs.map((g) => {
            const isActive = g.stage === "queued" || activeGenStages.has(g.stage);
            const isReview = g.stage === "awaiting_review";
            return (
              <div key={`gen-${g.job_id}`} className={`job-card ${isActive || isReview ? "active" : ""}`}>
                <div className="job-top">
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontWeight: 700,
                        fontSize: 13.5,
                      }}
                    >
                      <Film size={14} style={{ color: "var(--accent)", flexShrink: 0 }} />
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {g.title_slug || g.job_id}
                      </span>
                    </div>
                    <div className="dim" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {g.source_url || g.created_at}
                    </div>
                  </div>
                  <span className={`status-badge ${genBadgeClass(g.stage)}`}>
                    {renderStatusIcon(g.stage)}
                    {g.stage_label}
                  </span>
                </div>

                <div>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }} className="dim">
                    <span>{g.status_detail}</span>
                    <span>{Math.round(g.progress_pct)}%</span>
                  </div>
                  <div className="progress-bar-wrap" style={{ marginTop: 0, height: 6 }}>
                    <div className="progress-bar-fill" style={{ width: `${g.progress_pct}%` }} />
                  </div>
                </div>

                {(isReview || isActive) && (
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                    {isReview && (
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => onOpenReview(g)}
                      >
                        <Edit3 size={12} />
                        Duyệt & Sửa Từ Viết Tắt
                      </button>
                    )}
                    {isActive && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => onCancelGenJob(g.job_id)}
                      >
                        <Square size={11} />
                        Dừng
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {/* Publish Jobs */}
          {jobs.map((job) => {
            const isRunningOrQueued = job.status === "running" || job.status === "queued";
            const techErrors = job.channels.filter((c) => c.status === "error");
            const quotaChannels = job.channels.filter((c) => c.status === "quota_exceeded");
            const allFailedAreQuota =
              !isRunningOrQueued && techErrors.length === 0 && quotaChannels.length > 0;
            const showLogs = expandedLogs[job.id] ?? isRunningOrQueued;

            const topBadgeClass = allFailedAreQuota ? "status-quota" : `status-${job.status}`;
            const topBadgeIcon = allFailedAreQuota ? "quota_exceeded" : job.status;
            const topBadgeText = allFailedAreQuota
              ? job.status === "partial"
                ? "Xong một phần · Đã hết lượt upload"
                : "Đã hết lượt upload"
              : JOB_STATUS_LABELS[job.status];

            return (
              <div key={job.id} className={`job-card ${isRunningOrQueued ? "active" : ""}`}>
                <div className="job-top">
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontWeight: 700,
                        fontSize: 13.5,
                      }}
                    >
                      <Send size={13} style={{ color: "var(--success)", flexShrink: 0 }} />
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {job.title}
                      </span>
                    </div>
                    <div className="dim">
                      {job.video_name} · {job.visibility}
                      {job.dry_run ? " · DRY-RUN" : ""} · {job.created_at}
                    </div>
                  </div>
                  <span className={`status-badge ${topBadgeClass}`}>
                    {renderStatusIcon(topBadgeIcon)}
                    {topBadgeText}
                  </span>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {job.channels.map((ch) => (
                    <div key={ch.uid} className="job-channel-row">
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <span style={{ fontWeight: 600 }}>{ch.display_name}</span>
                          <span className="dim">({ch.platform_label})</span>
                        </div>
                        <div className="dim">{ch.detail}</div>
                      </div>

                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                        {ch.video_link && (
                          <>
                            <a
                              href={ch.video_link}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="link-btn"
                            >
                              Xem video
                              <ExternalLink size={12} />
                            </a>
                            <button
                              type="button"
                              className="btn btn-sm"
                              title="Copy link"
                              onClick={() => void copyLink(ch.video_link)}
                            >
                              {copiedLink === ch.video_link ? <Check size={12} /> : <Copy size={12} />}
                            </button>
                          </>
                        )}
                        {ch.status === "quota_exceeded" ? (
                          <span className="status-badge status-quota">
                            <AlertTriangle size={13} />
                            Đã hết lượt upload
                          </span>
                        ) : (
                          <span className={`status-badge status-${ch.status}`}>
                            {renderStatusIcon(ch.status)}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={() => toggleLogs(job.id)}
                  >
                    {showLogs ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    {showLogs ? "Ẩn log" : `Xem log (${job.logs.length})`}
                  </button>

                  {!isRunningOrQueued && techErrors.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onRetryJob(job.id, false)}
                    >
                      <RotateCcw size={12} />
                      Đăng lại kênh lỗi
                    </button>
                  )}

                  {!isRunningOrQueued && techErrors.length === 0 && quotaChannels.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      title="Chỉ bấm sau khi đã xác minh kênh hoặc qua 24 giờ"
                      onClick={() => onRetryJob(job.id, true)}
                    >
                      <RotateCcw size={12} />
                      Thử lại (đã hết lượt)
                    </button>
                  )}
                </div>

                {showLogs && job.logs.length > 0 && (
                  <div className="log-box">{job.logs.join("\n")}</div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </aside>
  );
}
