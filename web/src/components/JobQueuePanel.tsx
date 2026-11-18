import { useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  Clock,
  Copy,
  Edit3,
  ExternalLink,
  Film,
  Loader2,
  MinusCircle,
  Pause,
  Play,
  RotateCcw,
  Send,
  Trash2,
  X,
} from "lucide-react";
import type {
  GenerationBatchAction,
  GenerationJob,
  GenerationStepStatus,
  PublishJob,
} from "../types/api";

interface JobQueuePanelProps {
  jobs: PublishJob[];
  genJobs: GenerationJob[];
  onRetryJob: (jobId: string, includeQuota?: boolean) => void;
  onOpenReview: (job: GenerationJob) => void;
  onPauseGenJob: (jobId: string) => void;
  onResumeGenJob: (jobId: string, fromScratch?: boolean) => void;
  onCancelGenJob: (jobId: string) => void;
  onDeleteGenJob: (jobId: string) => void;
  onBatchGenJobs: (action: GenerationBatchAction) => void;
}

const JOB_STATUS_LABELS: Record<PublishJob["status"], string> = {
  queued: "Đang chờ",
  running: "Đang thực hiện",
  completed: "Hoàn tất",
  partial: "Xong một phần",
  failed: "Thất bại",
};

function parseQueueTimestamp(raw?: string | null): number {
  if (!raw) return 0;
  const normalized = raw.trim().replace(" ", "T");
  const ms = Date.parse(normalized);
  return Number.isFinite(ms) ? ms : 0;
}

function getGenJobLatestMs(g: GenerationJob): number {
  const baseMs = parseQueueTimestamp(g.created_at);
  const dateMatch = /^(\d{4}-\d{2}-\d{2})/.exec((g.created_at || "").trim());
  const logs = g.logs ?? [];
  if (dateMatch && logs.length > 0) {
    const timeMatch = /^\[(\d{2}:\d{2}:\d{2})\]/.exec(logs[logs.length - 1]);
    if (timeMatch) {
      const logMs = parseQueueTimestamp(`${dateMatch[1]}T${timeMatch[1]}`);
      if (logMs > baseMs) return logMs;
    }
  }
  return baseMs;
}

type UnifiedQueueItem =
  | { kind: "gen"; sortMs: number; seq: number; gen: GenerationJob }
  | { kind: "pub"; sortMs: number; seq: number; pub: PublishJob };

export function JobQueuePanel({
  jobs,
  genJobs,
  onRetryJob,
  onOpenReview,
  onPauseGenJob,
  onResumeGenJob,
  onCancelGenJob,
  onDeleteGenJob,
  onBatchGenJobs,
}: JobQueuePanelProps) {
  const [expandedLogs, setExpandedLogs] = useState<Record<string, boolean>>({});
  const [copiedLink, setCopiedLink] = useState<string>("");

  const activeGenStages = new Set([
    "scraping",
    "normalizing",
    "generating_metadata",
    "synthesizing",
    "rendering",
  ]);
  const runningCount =
    jobs.filter((j) => j.status === "running").length +
    genJobs.filter((g) => activeGenStages.has(g.stage)).length;
  const queuedCount =
    jobs.filter((j) => j.status === "queued").length +
    genJobs.filter(
      (g) => g.stage === "queued" || g.stage === "awaiting_review" || g.stage === "paused"
    ).length;
  const doneCount =
    jobs.filter(
      (j) => j.status === "completed" || j.status === "partial" || j.status === "failed"
    ).length +
    genJobs.filter(
      (g) => g.stage === "completed" || g.stage === "failed" || g.stage === "cancelled"
    ).length;

  const failedGenCount = genJobs.filter((g) => g.stage === "failed").length;
  const pausedGenCount = genJobs.filter((g) => g.stage === "paused").length;
  const pausableGenCount = genJobs.filter(
    (g) => g.stage === "queued" || g.stage === "awaiting_review" || activeGenStages.has(g.stage)
  ).length;
  const finishedGenCount = genJobs.filter(
    (g) => g.stage === "completed" || g.stage === "cancelled"
  ).length;
  const showBatchToolbar =
    failedGenCount > 0 || pausedGenCount > 0 || pausableGenCount > 0 || finishedGenCount > 0;

  const totalCount = jobs.length + genJobs.length;

  const unifiedQueueItems = useMemo<UnifiedQueueItem[]>(() => {
    const merged: UnifiedQueueItem[] = [];
    let seq = 0;
    for (const g of genJobs) {
      merged.push({
        kind: "gen",
        sortMs: getGenJobLatestMs(g),
        seq: seq++,
        gen: g,
      });
    }
    for (const j of jobs) {
      const latestMs = Math.max(
        parseQueueTimestamp(j.created_at),
        parseQueueTimestamp(j.started_at),
        parseQueueTimestamp(j.finished_at)
      );
      merged.push({
        kind: "pub",
        sortMs: latestMs,
        seq: seq++,
        pub: j,
      });
    }
    merged.sort((a, b) => {
      if (b.sortMs !== a.sortMs) return b.sortMs - a.sortMs;
      return a.seq - b.seq;
    });
    return merged;
  }, [genJobs, jobs]);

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
      return <Loader2 size={13} className="spin" aria-hidden="true" />;
    }
    if (status === "paused") return <Pause size={13} aria-hidden="true" />;
    if (status === "queued" || status === "awaiting_review") {
      return <Clock size={13} aria-hidden="true" />;
    }
    if (status === "completed" || status === "success") {
      return <CheckCircle2 size={13} aria-hidden="true" />;
    }
    if (status === "quota_exceeded" || status === "warning") {
      return <AlertTriangle size={13} aria-hidden="true" />;
    }
    return <AlertCircle size={13} aria-hidden="true" />;
  };

  const genBadgeClass = (stage: GenerationJob["stage"]) => {
    if (stage === "completed") return "status-completed";
    if (stage === "failed" || stage === "cancelled") return "status-failed";
    if (stage === "paused") return "status-paused";
    if (stage === "queued" || stage === "awaiting_review") return "status-queued";
    return "status-running";
  };

  const renderStepIcon = (status: GenerationStepStatus) => {
    if (status === "running") return <Loader2 size={12} className="spin" />;
    if (status === "done") return <CheckCircle2 size={12} />;
    if (status === "warning") return <AlertTriangle size={12} />;
    if (status === "waiting") return <Clock size={12} />;
    if (status === "error") return <AlertCircle size={12} />;
    if (status === "skipped") return <MinusCircle size={12} />;
    return <Circle size={10} />;
  };

  return (
    <aside className="card queue-sticky">
      <div className="card-header" style={{ flexWrap: "wrap", marginBottom: showBatchToolbar ? 10 : 14 }}>
        <div className="card-title">Hàng Đợi &amp; Trạng Thái ({totalCount})</div>
        <div className="queue-stats">
          <span className="stat-pill running">{runningCount} đang chạy</span>
          <span className="stat-pill queued">{queuedCount} đang chờ</span>
          <span className="stat-pill done">{doneCount} đã xong</span>
        </div>
      </div>

      {showBatchToolbar && (
        <div className="queue-batch-bar">
          {failedGenCount > 0 && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              title="Tiếp tục toàn bộ các video bị lỗi ngay từ công đoạn bị gãy"
              onClick={() => onBatchGenJobs("retry_failed")}
            >
              <RotateCcw size={12} />
              Thử lại lỗi ({failedGenCount})
            </button>
          )}
          {pausedGenCount > 0 && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => onBatchGenJobs("resume_paused")}
            >
              <Play size={12} />
              Tiếp tục ({pausedGenCount})
            </button>
          )}
          {pausableGenCount > 0 && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => onBatchGenJobs("pause_all")}
            >
              <Pause size={12} />
              Tạm dừng lô ({pausableGenCount})
            </button>
          )}
          {finishedGenCount > 0 && (
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              title="Xóa gọn các thẻ đã hoàn tất / đã hủy khỏi bảng hàng đợi (giữ nguyên video đã tạo)"
              onClick={() => onBatchGenJobs("clear_finished")}
            >
              <Trash2 size={12} />
              Dọn đã xong ({finishedGenCount})
            </button>
          )}
        </div>
      )}

      {totalCount === 0 ? (
        <div className="muted" style={{ padding: "24px 8px", textAlign: "center" }}>
          Chưa có job nào. Tạo video Threads hoặc đăng bài ở cột bên trái để theo dõi tại đây.
        </div>
      ) : (
        <div className="job-list">
          {unifiedQueueItems.map((entry) => {
            if (entry.kind === "gen") {
              const g = entry.gen;
              const isActive = g.stage === "queued" || activeGenStages.has(g.stage);
              const isReview = g.stage === "awaiting_review";
              const isPaused = g.stage === "paused";
              const isFailed = g.stage === "failed";
              const isCancelled = g.stage === "cancelled";
              const isCompleted = g.stage === "completed";
              const logKey = `gen-${g.job_id}`;
              const genLogs = g.logs ?? [];
              const showGenLogs = expandedLogs[logKey] ?? false;
              const steps = g.steps ?? [];

              return (
                <div
                  key={`gen-${g.job_id}`}
                  className={`job-card ${isActive || isReview ? "active" : ""} ${isPaused ? "paused" : ""}`}
                >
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
                        <Film size={14} aria-hidden="true" style={{ color: "var(--accent)", flexShrink: 0 }} />
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {g.title_slug || g.job_id}
                        </span>
                      </div>
                      <div className="dim" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {g.source_url ? `${g.source_url} · ${g.created_at}` : g.created_at}
                      </div>
                      {typeof g.bgm_volume_pct === "number" && (
                        <div className="dim" style={{ fontSize: 11, marginTop: 2 }}>
                          Nhạc nền: {g.bgm_enabled && g.bgm_volume_pct > 0 ? `${g.bgm_volume_pct}%` : "Tắt"} · SFX:{" "}
                          {g.sfx_enabled && (g.sfx_volume_pct ?? 0) > 0 ? `${g.sfx_volume_pct}%` : "Tắt"}
                        </div>
                      )}
                    </div>
                    <span className={`status-badge ${genBadgeClass(g.stage)}`}>
                      {renderStatusIcon(g.stage)}
                      {g.stage_label}
                    </span>
                  </div>

                <div>
                  <div
                    style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 4 }}
                    className="dim"
                  >
                    <span className="gen-status-summary" title={g.status_detail}>
                      {g.status_detail}
                    </span>
                    <span style={{ flexShrink: 0 }}>{Math.round(g.progress_pct)}%</span>
                  </div>
                  <div className="progress-bar-wrap" style={{ marginTop: 0, height: 6 }}>
                    <div className="progress-bar-fill" style={{ width: `${g.progress_pct}%` }} />
                  </div>
                </div>

                {steps.length > 0 && (
                  <div className="gen-steps-list">
                    {steps.map((st) => (
                      <div key={st.key} className={`gen-step-row step-${st.status}`}>
                        <span className="gen-step-left">
                          <span className="gen-step-icon">{renderStepIcon(st.status)}</span>
                          <span className="gen-step-label">{st.label}</span>
                        </span>
                        {st.detail && (
                          <span className="gen-step-detail" title={st.detail}>
                            {st.detail}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                <div className="gen-card-footer">
                  <div>
                    {genLogs.length > 0 && (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        onClick={() => toggleLogs(logKey)}
                      >
                        {showGenLogs ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        {showGenLogs ? "Ẩn log" : `Xem log (${genLogs.length})`}
                      </button>
                    )}
                  </div>

                  <div className="gen-card-actions">
                    {isReview && (
                      <>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          onClick={() => onOpenReview(g)}
                        >
                          <Edit3 size={12} />
                          Duyệt &amp; Sửa
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => onPauseGenJob(g.job_id)}
                        >
                          <Pause size={12} />
                          Tạm dừng
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          onClick={() => onCancelGenJob(g.job_id)}
                        >
                          <X size={12} />
                          Hủy
                        </button>
                      </>
                    )}

                    {isActive && (
                      <>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="Tạm dừng an toàn và bảo toàn các bước đã xong"
                          onClick={() => onPauseGenJob(g.job_id)}
                        >
                          <Pause size={12} />
                          Tạm dừng
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          title="Hủy tác vụ này"
                          onClick={() => onCancelGenJob(g.job_id)}
                        >
                          <X size={12} />
                          Hủy
                        </button>
                      </>
                    )}

                    {isPaused && (
                      <>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          title="Chạy nối tiếp ngay từ công đoạn đang tạm dừng"
                          onClick={() => onResumeGenJob(g.job_id, false)}
                        >
                          <Play size={12} />
                          Tiếp tục
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => onCancelGenJob(g.job_id)}
                        >
                          <X size={12} />
                          Hủy
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          title="Xóa khỏi hàng đợi"
                          aria-label="Xóa khỏi hàng đợi"
                          onClick={() => onDeleteGenJob(g.job_id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </>
                    )}

                    {isFailed && (
                      <>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          title="Giữ nguyên các bước đã xong (✓) và chạy tiếp ngay từ bước bị lỗi"
                          onClick={() => onResumeGenJob(g.job_id, false)}
                        >
                          <RotateCcw size={12} />
                          Thử lại bước lỗi
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="Chạy lại mới toàn bộ từ khâu cào bài"
                          onClick={() => onResumeGenJob(g.job_id, true)}
                        >
                          Chạy lại mới
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          title="Xóa khỏi hàng đợi"
                          aria-label="Xóa khỏi hàng đợi"
                          onClick={() => onDeleteGenJob(g.job_id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </>
                    )}

                    {isCancelled && (
                      <>
                        <button
                          type="button"
                          className="btn btn-sm"
                          title="Tiếp tục chạy lại từ checkpoint đã lưu"
                          onClick={() => onResumeGenJob(g.job_id, false)}
                        >
                          <RotateCcw size={12} />
                          Chạy lại
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          title="Xóa khỏi hàng đợi"
                          aria-label="Xóa khỏi hàng đợi"
                          onClick={() => onDeleteGenJob(g.job_id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </>
                    )}

                    {isCompleted && (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        title="Xóa thẻ khỏi hàng đợi (giữ nguyên video thành phẩm)"
                        onClick={() => onDeleteGenJob(g.job_id)}
                      >
                        <Trash2 size={12} />
                        Xóa
                      </button>
                    )}
                  </div>
                </div>

                {showGenLogs && genLogs.length > 0 && (
                  <div className="log-box">{genLogs.join("\n")}</div>
                )}
              </div>
              );
            }

            const job = entry.pub;
            const isRunningOrQueued = job.status === "running" || job.status === "queued";
            const techErrors = job.channels.filter((c) => c.status === "error");
            const quotaChannels = job.channels.filter((c) => c.status === "quota_exceeded");
            const totalWarnings = job.channels.reduce(
              (sum, c) => sum + (c.warnings?.length ?? 0),
              0
            );
            const allFailedAreQuota =
              !isRunningOrQueued && techErrors.length === 0 && quotaChannels.length > 0;
            const completedWithWarnings =
              !isRunningOrQueued && job.status === "completed" && totalWarnings > 0;
            const showLogs = expandedLogs[job.id] ?? isRunningOrQueued;

            const topBadgeClass = allFailedAreQuota
              ? "status-quota"
              : completedWithWarnings
                ? "status-warning"
                : `status-${job.status}`;
            const topBadgeIcon = allFailedAreQuota
              ? "quota_exceeded"
              : completedWithWarnings
                ? "warning"
                : job.status;
            const topBadgeText = allFailedAreQuota
              ? job.status === "partial"
                ? "Xong một phần · Đã hết lượt upload"
                : "Đã hết lượt upload"
              : completedWithWarnings
                ? `Hoàn tất · ${totalWarnings} cảnh báo`
                : job.status === "partial" && totalWarnings > 0
                  ? `Xong một phần · ${totalWarnings} cảnh báo`
                  : JOB_STATUS_LABELS[job.status];

            return (
              <div
                key={`pub-${job.id}`}
                className={`job-card ${isRunningOrQueued ? "active" : ""} ${
                  completedWithWarnings ? "has-warning" : ""
                }`}
              >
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
                      <Send size={13} aria-hidden="true" style={{ color: "var(--success)", flexShrink: 0 }} />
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
                  {job.channels.map((ch) => {
                    const chWarnings = ch.warnings ?? [];
                    const hasChWarning = chWarnings.length > 0;

                    return (
                      <div
                        key={ch.uid}
                        className={`job-channel-row ${hasChWarning ? "has-warning" : ""}`}
                      >
                        <div className="job-channel-main">
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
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
                                  <ExternalLink size={12} aria-hidden="true" />
                                </a>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  aria-label={`Sao chép link video trên ${ch.display_name}`}
                                  onClick={() => void copyLink(ch.video_link)}
                                >
                                  {copiedLink === ch.video_link ? (
                                    <Check size={12} aria-hidden="true" />
                                  ) : (
                                    <Copy size={12} aria-hidden="true" />
                                  )}
                                </button>
                              </>
                            )}
                            {ch.status === "quota_exceeded" ? (
                              <span className="status-badge status-quota">
                                <AlertTriangle size={13} aria-hidden="true" />
                                Đã hết lượt upload
                              </span>
                            ) : ch.status === "success" && hasChWarning ? (
                              <span className="status-badge status-warning">
                                <AlertTriangle size={13} aria-hidden="true" />
                                {chWarnings.length === 1
                                  ? chWarnings[0].badge
                                  : `${chWarnings.length} cảnh báo`}
                              </span>
                            ) : (
                              <span className={`status-badge status-${ch.status}`}>
                                {renderStatusIcon(ch.status)}
                              </span>
                            )}
                          </div>
                        </div>

                        {hasChWarning && (
                          <div className="job-warning-list">
                            {chWarnings.map((w, idx) => (
                              <div key={`${w.code}-${idx}`} className="job-warning-item">
                                <AlertTriangle
                                  size={12}
                                  aria-hidden="true"
                                  style={{ flexShrink: 0, marginTop: 2 }}
                                />
                                <span>
                                  {chWarnings.length > 1 && <strong>{w.badge}: </strong>}
                                  {w.message}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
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
