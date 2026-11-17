import { useState } from "react";
import { Check, X } from "lucide-react";
import type { GenerationJob, SegmentItemDTO } from "../types/api";

interface ScriptReviewModalProps {
  job: GenerationJob;
  onClose: () => void;
  onApprove: (
    jobId: string,
    segments: Pick<SegmentItemDTO, "seg_id" | "spoken_text" | "enabled">[]
  ) => Promise<void>;
}

export function ScriptReviewModal({ job, onClose, onApprove }: ScriptReviewModalProps) {
  const [segments, setSegments] = useState<SegmentItemDTO[]>(() =>
    job.segments.map((s) => ({ ...s }))
  );
  const [saving, setSaving] = useState(false);

  const handleConfirm = async () => {
    setSaving(true);
    try {
      await onApprove(
        job.job_id,
        segments.map((s) => ({
          seg_id: s.seg_id,
          spoken_text: s.spoken_text,
          enabled: s.enabled,
        }))
      );
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
        <div className="card-header" style={{ padding: "16px 20px", marginBottom: 0, borderBottom: "1px solid var(--border)" }}>
          <div className="card-title">
            Duyệt & Sửa Từ Viết Tắt ({job.title_slug || job.job_id})
          </div>
          <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {segments.length === 0 ? (
            <div className="muted">Không có đoạn lời đọc nào.</div>
          ) : (
            segments.map((seg, idx) => (
              <div
                key={seg.seg_id}
                style={{
                  border: "1px solid var(--border)",
                  background: "var(--bg-input)",
                  borderRadius: 10,
                  padding: 12,
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  opacity: seg.enabled ? 1 : 0.55,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, fontWeight: 600 }}>
                    <input
                      type="checkbox"
                      checked={seg.enabled}
                      onChange={(e) => {
                        const checked = e.target.checked;
                        setSegments((prev) =>
                          prev.map((item, i) => (i === idx ? { ...item, enabled: checked } : item))
                        );
                      }}
                    />
                    <span>
                      {seg.is_root_post ? "Bài gốc" : `Bình luận #${idx}`} · @{seg.username}
                    </span>
                  </label>
                  <span className="dim">♥ {seg.likes}</span>
                </div>

                {seg.raw_text && (
                  <div className="dim">
                    <strong>Chữ gốc trên thẻ:</strong> {seg.raw_text}
                  </div>
                )}

                <textarea
                  className="textarea"
                  style={{ minHeight: 62 }}
                  value={seg.spoken_text}
                  onChange={(e) => {
                    const val = e.target.value;
                    setSegments((prev) =>
                      prev.map((item, i) => (i === idx ? { ...item, spoken_text: val } : item))
                    );
                  }}
                />
              </div>
            ))
          )}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose}>
            Đóng
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => void handleConfirm()}
          >
            <Check size={15} />
            {saving ? "Đang gửi..." : "Duyệt & Render MP4"}
          </button>
        </div>
      </div>
    </div>
  );
}
