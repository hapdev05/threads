import { useState } from "react";
import { Clock, Plus } from "lucide-react";

interface ScheduleTimesInputProps {
  times: string[];
  onChange: (next: string[]) => void;
  id?: string;
}

function normalizeTimeToken(raw: string): string | null {
  const s = raw.trim().replace(/[hH]/g, ":");
  if (!s) return null;
  let h: number;
  let m: number;
  if (s.includes(":")) {
    const [hPart, mPart] = s.split(":", 2);
    if (!/^\d{1,2}$/.test(hPart) || (mPart !== "" && !/^\d{1,2}$/.test(mPart))) {
      return null;
    }
    h = Number(hPart);
    m = mPart === "" ? 0 : Number(mPart);
  } else if (/^\d{1,2}$/.test(s)) {
    h = Number(s);
    m = 0;
  } else {
    return null;
  }
  if (!Number.isInteger(h) || !Number.isInteger(m) || h < 0 || h > 23 || m < 0 || m > 59) {
    return null;
  }
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

export function ScheduleTimesInput({ times, onChange, id }: ScheduleTimesInputProps) {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");

  const addDraftTime = () => {
    if (!draft.trim()) return;
    const parts = draft
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean);
    const nextSet = new Set(times);
    for (const part of parts) {
      const norm = normalizeTimeToken(part);
      if (!norm) {
        setError(`Giờ không hợp lệ: '${part}'. Nhập dạng 2, 03:00 hoặc 18:30 (00:00–23:59).`);
        return;
      }
      nextSet.add(norm);
    }
    setError("");
    onChange(Array.from(nextSet).sort());
    setDraft("");
  };

  return (
    <div>
      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <input
          id={id}
          className="input"
          style={{ flex: 1 }}
          placeholder="VD: 2, 03:00, 18:30 (nhấn Enter hoặc Thêm)"
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value);
            if (error) setError("");
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              addDraftTime();
            }
          }}
        />
        <button
          type="button"
          className="btn btn-sm"
          onClick={addDraftTime}
          disabled={!draft.trim()}
        >
          <Plus size={13} />
          Thêm giờ
        </button>
      </div>

      {error && (
        <div style={{ marginTop: 5, fontSize: 12, color: "var(--danger)" }}>
          ⚠ {error}
        </div>
      )}

      {times.length > 0 ? (
        <div className="schedule-chip-list">
          {times.map((t) => (
            <span key={t} className="schedule-chip">
              <Clock size={11} style={{ opacity: 0.75 }} />
              {t}
              <button
                type="button"
                onClick={() => onChange(times.filter((item) => item !== t))}
                aria-label={`Xóa khung giờ ${t}`}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      ) : (
        <div className="dim" style={{ marginTop: 5 }}>
          Chưa cấu hình khung giờ đăng cố định.
        </div>
      )}
    </div>
  );
}
