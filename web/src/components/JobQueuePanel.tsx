import { useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  ExternalLink,
  Loader2,
  RotateCcw,
} from "lucide-react";
import type { PublishJob } from "../types/api";

interface JobQueuePanelProps {
  jobs: PublishJob[];
  onRetryJob: (jobId: string) => void;
}

const JOB_STATUS_LABELS: Record<PublishJob["status"], string> = {
  queued: "Đang chờ",
  running: "Đang thực hiện",
  completed: "Hoàn tất",
  partial: "Xong một phần",
  failed: "Thất bại",
};

export function JobQueuePanel({ jobs, onRetryJob }: JobQueuePanelProps) {
  const [expandedLogs, setExpandedLogs] = useState<Record<string, boolean>>({});
  const [copiedLink, setCopiedLink] = useState<string>("");

  const runningCount = jobs.filter((j) => j.status === "running").length;
  const queuedCount = jobs.filter((j) => j.status === "queued").length;
  const doneCount = jobs.filter((j) =>
    j.status === "completed" || j.status === "partial" || j.status === "failed"
  ).length;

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
    if (status === "running") return <Loader2 size={13} className="spin" />;
    if (status === "queued") return <Clock size={13} />;
    if (status === "completed" || status === "success") return <CheckCircle2 size={13} />;
    return <AlertCircle size={13} />;
  };

  return (
    <aside className="card queue-sticky">
      <div className="card-header" style={{ flexWrap: "wrap" }}>
        <div className="card-title">Hàng Đợi & Trạng Thái Đăng ({jobs.length})</div>
        <div className="queue-stats">
          <span className="stat-pill running">{runningCount} đang chạy</span>
          <span className="stat-pill queued">{queuedCount} đang chờ</span>
          <span className="stat-pill done">{doneCount} đã xong</span>
        </div>
      </div>

      {jobs.length === 0 ? (
        <div className="muted" style={{ padding: "24px 8px", textAlign: "center" }}>
          Chưa có job đăng bài nào. Chọn video & kênh ở bên trái rồi bấm <strong>Đăng Video</strong>.
        </div>
      ) : (
        <div className="job-list">
          {jobs.map((job) => {
            const isRunningOrQueued = job.status === "running" || job.status === "queued";
            const hasErrors = job.channels.some((c) => c.status === "error");
            const showLogs = expandedLogs[job.id] ?? isRunningOrQueued;

            return (
              <div key={job.id} className={`job-card ${isRunningOrQueued ? "active" : ""}`}>
                <div className="job-top">
                  <div style={{ minWidth: 0 }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: 14,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {job.title}
                    </div>
                    <div className="dim">
                      {job.video_name} · {job.visibility}
                      {job.dry_run ? " · DRY-RUN" : ""} · {job.created_at}
                    </div>
                  </div>
                  <span className={`status-badge status-${job.status}`}>
                    {renderStatusIcon(job.status)}
                    {JOB_STATUS_LABELS[job.status]}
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
                        <span className={`status-badge status-${ch.status}`}>
                          {renderStatusIcon(ch.status)}
                        </span>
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

                  {!isRunningOrQueued && hasErrors && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onRetryJob(job.id)}
                    >
                      <RotateCcw size={12} />
                      Đăng lại kênh lỗi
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
