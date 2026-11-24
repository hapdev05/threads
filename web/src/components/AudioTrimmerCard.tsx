import { useCallback, useRef, useState } from "react";
import { Check, Download, Music, Pause, Play, RotateCcw, Trash2 } from "lucide-react";
import { formatTime, type AudioItem } from "../utils/audioTrimmer";

interface AudioTrimmerCardProps {
  item: AudioItem;
  isPlaying: boolean;
  playProgress: number; // 0..1 relative to total duration
  onPlayToggle: (id: string) => void;
  onChangeRange: (id: string, start: number, end: number) => void;
  onDownload: (item: AudioItem) => void;
  onRemove: (id: string) => void;
  onReset: (id: string) => void;
}

export function AudioTrimmerCard({
  item,
  isPlaying,
  playProgress,
  onPlayToggle,
  onChangeRange,
  onDownload,
  onRemove,
  onReset,
}: AudioTrimmerCardProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [dragMode, setDragMode] = useState<"start" | "end" | "middle" | null>(null);
  const dragStartRef = useRef<{ clientX: number; initialStart: number; initialEnd: number }>({
    clientX: 0,
    initialStart: 0,
    initialEnd: 0,
  });

  const duration = Math.max(0.1, item.duration);
  const trimmedLength = Math.max(0, item.endTime - item.startTime);
  const diffSec = duration - trimmedLength;

  const startPercent = Math.max(0, Math.min(100, (item.startTime / duration) * 100));
  const endPercent = Math.max(0, Math.min(100, (item.endTime / duration) * 100));
  const rangeWidthPercent = Math.max(0, endPercent - startPercent);

  // Playhead position
  const playheadPercent = Math.max(0, Math.min(100, playProgress * 100));

  // Pointer drag handling for range trimmer
  const handlePointerDown = useCallback(
    (e: React.PointerEvent, mode: "start" | "end" | "middle") => {
      e.preventDefault();
      e.stopPropagation();
      setDragMode(mode);
      dragStartRef.current = {
        clientX: e.clientX,
        initialStart: item.startTime,
        initialEnd: item.endTime,
      };
      (e.target as HTMLElement).setPointerCapture(e.pointerId);
    },
    [item.startTime, item.endTime]
  );

  const handlePointerMove = useCallback(
    (e: React.PointerEvent) => {
      if (!dragMode || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      if (rect.width <= 0) return;

      const deltaX = e.clientX - dragStartRef.current.clientX;
      const deltaTime = (deltaX / rect.width) * duration;

      const minTrim = 0.2; // Minimum length allowed: 0.2s

      if (dragMode === "start") {
        let newStart = dragStartRef.current.initialStart + deltaTime;
        newStart = Math.max(0, Math.min(item.endTime - minTrim, newStart));
        onChangeRange(item.id, Number(newStart.toFixed(2)), item.endTime);
      } else if (dragMode === "end") {
        let newEnd = dragStartRef.current.initialEnd + deltaTime;
        newEnd = Math.max(item.startTime + minTrim, Math.min(duration, newEnd));
        onChangeRange(item.id, item.startTime, Number(newEnd.toFixed(2)));
      } else if (dragMode === "middle") {
        const windowLen =
          dragStartRef.current.initialEnd - dragStartRef.current.initialStart;
        let newStart = dragStartRef.current.initialStart + deltaTime;
        let newEnd = newStart + windowLen;

        if (newStart < 0) {
          newStart = 0;
          newEnd = windowLen;
        } else if (newEnd > duration) {
          newEnd = duration;
          newStart = Math.max(0, duration - windowLen);
        }
        onChangeRange(item.id, Number(newStart.toFixed(2)), Number(newEnd.toFixed(2)));
      }
    },
    [dragMode, duration, item.id, item.startTime, item.endTime, onChangeRange]
  );

  const handlePointerUp = useCallback(
    (e: React.PointerEvent) => {
      if (dragMode) {
        setDragMode(null);
        try {
          (e.target as HTMLElement).releasePointerCapture(e.pointerId);
        } catch {
          // ignore
        }
      }
    },
    [dragMode]
  );

  // Direct numeric input adjustments
  const handleStartInputChange = (val: number) => {
    const clamped = Math.max(0, Math.min(item.endTime - 0.2, val));
    onChangeRange(item.id, Number(clamped.toFixed(2)), item.endTime);
  };

  const handleEndInputChange = (val: number) => {
    const clamped = Math.max(item.startTime + 0.2, Math.min(duration, val));
    onChangeRange(item.id, item.startTime, Number(clamped.toFixed(2)));
  };

  return (
    <div className={`audio-card ${item.isDownloaded ? "is-downloaded" : ""}`}>
      {/* Top row: Title, badges, remove */}
      <div className="audio-card-header">
        <div className="audio-card-meta">
          <span className="audio-icon-badge">
            <Music size={16} />
          </span>
          <div className="audio-title-group">
            <span className="audio-filename" title={item.name}>
              {item.name}
            </span>
            <div className="audio-duration-badges">
              <span className="badge-dim">Gốc: {formatTime(item.duration)}</span>
              <span className="badge-arrow">➔</span>
              <span className="badge-active">Sau cắt: {formatTime(trimmedLength)}</span>
              {diffSec > 0.05 && (
                <span className="badge-cut">(-{formatTime(diffSec)})</span>
              )}
            </div>
          </div>
        </div>

        <div className="audio-card-top-actions">
          <button
            type="button"
            className="btn-icon-subtle"
            title="Khôi phục mặc định"
            onClick={() => onReset(item.id)}
          >
            <RotateCcw size={14} />
          </button>
          <button
            type="button"
            className="btn-icon-subtle danger"
            title="Xóa khỏi danh sách"
            onClick={() => onRemove(item.id)}
          >
            <Trash2 size={14} />
          </button>
        </div>
      </div>

      {/* Main row: Play Button + Waveform + Download Button */}
      <div className="audio-card-body">
        {/* Play/Pause Button */}
        <button
          type="button"
          className={`audio-play-btn ${isPlaying ? "playing" : ""}`}
          onClick={() => onPlayToggle(item.id)}
          title={isPlaying ? "Tạm dừng" : "Nghe thử đoạn cắt"}
          disabled={item.status !== "ready"}
        >
          {isPlaying ? <Pause size={18} /> : <Play size={18} style={{ marginLeft: 2 }} />}
        </button>

        {/* Waveform Track */}
        <div
          ref={containerRef}
          className="audio-waveform-container"
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
        >
          {/* Background Peaks */}
          <div className="audio-waveform-bars">
            {item.peaks.map((p, idx) => {
              const barPercent = (idx / item.peaks.length) * 100;
              const isInRange = barPercent >= startPercent && barPercent <= endPercent;
              return (
                <span
                  key={idx}
                  className={`waveform-bar ${isInRange ? "active" : "dimmed"}`}
                  style={{
                    height: `${Math.max(12, p * 100)}%`,
                  }}
                />
              );
            })}
          </div>

          {/* Left Dimmed Overlay (Cut zone) */}
          <div
            className="waveform-dimmed-zone left"
            style={{ width: `${startPercent}%` }}
          />

          {/* Active Highlighted Window */}
          <div
            className="waveform-active-zone"
            style={{
              left: `${startPercent}%`,
              width: `${rangeWidthPercent}%`,
            }}
            onPointerDown={(e) => handlePointerDown(e, "middle")}
            title="Kéo để di chuyển vùng chọn"
          >
            {/* Left Handle */}
            <div
              className="waveform-handle handle-left"
              onPointerDown={(e) => handlePointerDown(e, "start")}
              title={`Bắt đầu: ${formatTime(item.startTime)} (Kéo để chỉnh)`}
            >
              <div className="handle-bar" />
              <div className="handle-time-tooltip">{formatTime(item.startTime)}</div>
            </div>

            {/* Right Handle */}
            <div
              className="waveform-handle handle-right"
              onPointerDown={(e) => handlePointerDown(e, "end")}
              title={`Kết thúc: ${formatTime(item.endTime)} (Kéo để chỉnh)`}
            >
              <div className="handle-bar" />
              <div className="handle-time-tooltip">{formatTime(item.endTime)}</div>
            </div>
          </div>

          {/* Right Dimmed Overlay (Cut zone) */}
          <div
            className="waveform-dimmed-zone right"
            style={{
              left: `${endPercent}%`,
              width: `${Math.max(0, 100 - endPercent)}%`,
            }}
          />

          {/* Live Playhead Indicator */}
          {isPlaying && (
            <div
              className="waveform-playhead"
              style={{ left: `${playheadPercent}%` }}
            />
          )}
        </div>

        {/* Action Button: Download or Green Checkmark */}
        <div className="audio-card-action">
          {item.isDownloaded ? (
            <button
              type="button"
              className="btn-downloaded"
              onClick={() => onDownload(item)}
              title="Đã tải xong! Bấm lại nếu muốn tải tiếp."
            >
              <Check size={16} />
              <span>Đã tải</span>
            </button>
          ) : (
            <button
              type="button"
              className="btn-download"
              onClick={() => onDownload(item)}
              title="Tải đoạn âm thanh đã cắt (WAV)"
              disabled={item.status !== "ready"}
            >
              <Download size={16} />
              <span>Tải file</span>
            </button>
          )}
        </div>
      </div>

      {/* Fine-tuning row: Exact time numeric controls */}
      <div className="audio-card-footer">
        <div className="time-controls-group">
          <div className="time-control-item">
            <span className="time-label">Bắt đầu:</span>
            <input
              type="number"
              step="0.1"
              min="0"
              max={Number((item.endTime - 0.2).toFixed(2))}
              value={Number(item.startTime.toFixed(2))}
              onChange={(e) => handleStartInputChange(parseFloat(e.target.value) || 0)}
              className="time-input"
            />
            <span className="time-unit">giây</span>
          </div>

          <div className="time-control-item">
            <span className="time-label">Kết thúc:</span>
            <input
              type="number"
              step="0.1"
              min={Number((item.startTime + 0.2).toFixed(2))}
              max={Number(duration.toFixed(2))}
              value={Number(item.endTime.toFixed(2))}
              onChange={(e) => handleEndInputChange(parseFloat(e.target.value) || 0)}
              className="time-input"
            />
            <span className="time-unit">giây</span>
          </div>

          <div className="quick-nudge-buttons">
            <button
              type="button"
              className="btn-nudge"
              title="Lùi 1s"
              onClick={() => {
                const step = 1;
                const newStart = Math.max(0, item.startTime - step);
                const newEnd = Math.max(newStart + 0.2, item.endTime - step);
                onChangeRange(item.id, Number(newStart.toFixed(2)), Number(newEnd.toFixed(2)));
              }}
            >
              -1s
            </button>
            <button
              type="button"
              className="btn-nudge"
              title="Tiến 1s"
              onClick={() => {
                const step = 1;
                const newEnd = Math.min(duration, item.endTime + step);
                const newStart = Math.min(newEnd - 0.2, item.startTime + step);
                onChangeRange(item.id, Number(newStart.toFixed(2)), Number(newEnd.toFixed(2)));
              }}
            >
              +1s
            </button>
          </div>
        </div>

        <div className="audio-footer-hint">
          {item.status === "decoding" && <span className="status-decoding">Đang nạp sóng âm...</span>}
          {item.status === "error" && <span className="status-error">Lỗi file âm thanh</span>}
        </div>
      </div>
    </div>
  );
}
