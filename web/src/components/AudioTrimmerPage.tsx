import { useCallback, useEffect, useRef, useState } from "react";
import {
  Archive,
  CheckCheck,
  FolderOpen,
  Scissors,
  Sparkles,
  Trash2,
  Upload,
  Volume2,
  Zap,
} from "lucide-react";
import {
  audioBufferToWav,
  decodeAudioFile,
  detectSilenceBounds,
  downloadAllAsZip,
  downloadBlob,
  getAudioContext,
  sliceAudioBuffer,
  type AudioItem,
} from "../utils/audioTrimmer";
import { AudioTrimmerCard } from "./AudioTrimmerCard";

export function AudioTrimmerPage() {
  const [items, setItems] = useState<AudioItem[]>([]);
  const [activePlayingId, setActivePlayingId] = useState<string | null>(null);
  const [playProgress, setPlayProgress] = useState(0);

  // Batch presets state
  const [batchMode, setBatchMode] = useState<"trim_ends" | "fixed_length" | "auto_silence">(
    "trim_ends"
  );
  const [cutStartSec, setCutStartSec] = useState<number>(3);
  const [cutEndSec, setCutEndSec] = useState<number>(3);
  const [fixedLengthSec, setFixedLengthSec] = useState<number>(30);

  // Exporting state
  const [isExportingAll, setIsExportingAll] = useState(false);
  const [exportProgressText, setExportProgressText] = useState("");

  // Playback refs
  const sourceNodeRef = useRef<AudioBufferSourceNode | null>(null);
  const animFrameRef = useRef<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Stop any active audio playback
  const stopPlayback = useCallback(() => {
    if (sourceNodeRef.current) {
      try {
        sourceNodeRef.current.stop();
        sourceNodeRef.current.disconnect();
      } catch {
        // ignore
      }
      sourceNodeRef.current = null;
    }
    if (animFrameRef.current !== null) {
      cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
    setActivePlayingId(null);
    setPlayProgress(0);
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      stopPlayback();
    };
  }, [stopPlayback]);

  // Handle Play/Pause toggle for an item
  const handlePlayToggle = useCallback(
    (id: string) => {
      const target = items.find((it) => it.id === id);
      if (!target || !target.audioBuffer) return;

      if (activePlayingId === id) {
        stopPlayback();
        return;
      }

      // Stop previous playback
      stopPlayback();

      const audioCtx = getAudioContext();
      const source = audioCtx.createBufferSource();
      source.buffer = target.audioBuffer;
      source.connect(audioCtx.destination);

      const trimStart = target.startTime;
      const trimEnd = target.endTime;
      const durationToPlay = Math.max(0.1, trimEnd - trimStart);
      const startCtxTime = audioCtx.currentTime;

      source.start(0, trimStart, durationToPlay);
      sourceNodeRef.current = source;
      setActivePlayingId(id);

      source.onended = () => {
        stopPlayback();
      };

      // Animate playhead
      const updatePlayhead = () => {
        const elapsed = audioCtx.currentTime - startCtxTime;
        if (elapsed >= durationToPlay) {
          stopPlayback();
          return;
        }
        const currentAudioTime = trimStart + elapsed;
        setPlayProgress(currentAudioTime / target.duration);
        animFrameRef.current = requestAnimationFrame(updatePlayhead);
      };

      animFrameRef.current = requestAnimationFrame(updatePlayhead);
    },
    [items, activePlayingId, stopPlayback]
  );

  // Load and decode files
  const handleAddFiles = async (fileList: FileList | File[]) => {
    const rawFiles = Array.from(fileList).filter((f) =>
      /\.(mp3|wav|m4a|aac|ogg|flac|webm|opus)$/i.test(f.name)
    );

    if (rawFiles.length === 0) return;

    const newItems: AudioItem[] = rawFiles.map((file) => ({
      id: `${file.name}_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      file,
      name: file.name,
      size: file.size,
      duration: 0,
      startTime: 0,
      endTime: 0,
      peaks: [],
      audioBuffer: null,
      isDownloaded: false,
      status: "decoding",
    }));

    setItems((prev) => [...prev, ...newItems]);

    // Decode files asynchronously in background
    for (const item of newItems) {
      try {
        const { audioBuffer, duration, peaks } = await decodeAudioFile(item.file);
        setItems((prev) =>
          prev.map((it) => {
            if (it.id !== item.id) return it;
            return {
              ...it,
              audioBuffer,
              duration,
              peaks,
              startTime: 0,
              endTime: duration,
              status: "ready",
            };
          })
        );
      } catch (err) {
        console.error("Decode audio error:", item.name, err);
        setItems((prev) =>
          prev.map((it) =>
            it.id === item.id
              ? { ...it, status: "error", error: "Không giải mã được audio" }
              : it
          )
        );
      }
    }
  };

  // Change range for an item (Resets isDownloaded to false!)
  const handleChangeRange = useCallback((id: string, start: number, end: number) => {
    setItems((prev) =>
      prev.map((it) => {
        if (it.id !== id) return it;
        return {
          ...it,
          startTime: start,
          endTime: end,
          // CRITICAL REQUIREMENT: if user modifies cut range, green check reverts to download button
          isDownloaded: false,
        };
      })
    );
  }, []);

  // Reset an item to its original full duration
  const handleResetItem = useCallback((id: string) => {
    setItems((prev) =>
      prev.map((it) => {
        if (it.id !== id) return it;
        return {
          ...it,
          startTime: 0,
          endTime: it.duration,
          isDownloaded: false,
        };
      })
    );
  }, []);

  // Remove single item
  const handleRemoveItem = useCallback(
    (id: string) => {
      if (activePlayingId === id) {
        stopPlayback();
      }
      setItems((prev) => prev.filter((it) => it.id !== id));
    },
    [activePlayingId, stopPlayback]
  );

  // Clear all items
  const handleClearAll = () => {
    stopPlayback();
    setItems([]);
  };

  // Apply Batch Preset across all items
  const handleApplyBatchPreset = () => {
    stopPlayback();
    setItems((prev) =>
      prev.map((item) => {
        if (item.status !== "ready" || !item.audioBuffer) return item;

        let newStart = 0;
        let newEnd = item.duration;

        if (batchMode === "trim_ends") {
          newStart = Math.min(item.duration - 0.2, Math.max(0, cutStartSec));
          newEnd = Math.max(newStart + 0.2, Math.max(0, item.duration - cutEndSec));
        } else if (batchMode === "fixed_length") {
          newStart = 0;
          newEnd = Math.min(item.duration, Math.max(0.2, fixedLengthSec));
        } else if (batchMode === "auto_silence") {
          const bounds = detectSilenceBounds(item.audioBuffer);
          newStart = bounds.start;
          newEnd = bounds.end;
        }

        return {
          ...item,
          startTime: Number(newStart.toFixed(2)),
          endTime: Number(newEnd.toFixed(2)),
          isDownloaded: false, // Reverts checkmark when batch applied
        };
      })
    );
  };

  // Download single audio file
  const handleDownloadSingle = (item: AudioItem) => {
    if (!item.audioBuffer) return;

    try {
      const sliced = sliceAudioBuffer(item.audioBuffer, item.startTime, item.endTime);
      const wavBlob = audioBufferToWav(sliced);

      const dotIdx = item.name.lastIndexOf(".");
      const baseName = dotIdx !== -1 ? item.name.slice(0, dotIdx) : item.name;
      const downloadName = `${baseName}_trimmed.wav`;

      downloadBlob(wavBlob, downloadName);

      // Set downloaded state -> triggers green checkmark
      setItems((prev) =>
        prev.map((it) => (it.id === item.id ? { ...it, isDownloaded: true } : it))
      );
    } catch (err) {
      console.error("Download single error:", err);
      alert("Lỗi khi xuất audio. Vui lòng thử lại!");
    }
  };

  // Download All as a ZIP file
  const handleDownloadAll = async () => {
    const readyItems = items.filter((it) => it.status === "ready" && it.audioBuffer);
    if (readyItems.length === 0) {
      alert("Chưa có file âm thanh nào sẵn sàng để tải!");
      return;
    }

    setIsExportingAll(true);
    setExportProgressText("Đang cắt và đóng gói zip...");

    try {
      const filesToZip: { name: string; blob: Blob }[] = [];

      for (let i = 0; i < readyItems.length; i++) {
        const item = readyItems[i];
        setExportProgressText(`Đang xử lý ${i + 1}/${readyItems.length}: ${item.name}`);
        // Allow UI to update
        await new Promise((resolve) => setTimeout(resolve, 10));

        if (item.audioBuffer) {
          const sliced = sliceAudioBuffer(item.audioBuffer, item.startTime, item.endTime);
          const wavBlob = audioBufferToWav(sliced);
          filesToZip.push({ name: item.name, blob: wavBlob });
        }
      }

      setExportProgressText("Đang nén file ZIP...");
      await downloadAllAsZip(filesToZip, `trimmed_audios_${Date.now()}.zip`);

      // Mark all processed items as downloaded -> all show green checkmark
      setItems((prev) =>
        prev.map((it) => (it.status === "ready" ? { ...it, isDownloaded: true } : it))
      );
    } catch (err) {
      console.error("Export all error:", err);
      alert("Lỗi khi nén tải tất cả. Vui lòng thử lại!");
    } finally {
      setIsExportingAll(false);
      setExportProgressText("");
    }
  };

  // Drag and drop file upload onto dropzone
  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      void handleAddFiles(e.dataTransfer.files);
    }
  };

  const downloadedCount = items.filter((it) => it.isDownloaded).length;

  return (
    <div className="audio-trimmer-page">
      {/* Top Banner / Hero */}
      <div className="audio-trimmer-header">
        <div>
          <h1 className="audio-page-title">
            <Scissors size={24} className="title-icon" />
            Cắt Audio Số Lượng Lớn (Batch Audio Trimmer)
          </h1>
          <p className="audio-page-subtitle">
            Cắt ngắn hàng loạt file âm thanh trực tiếp trên trình duyệt. Tốc độ cao, không cần upload
            lên server, nghe thử tức thì.
          </p>
        </div>

        <div className="header-actions">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.flac,.webm"
            style={{ display: "none" }}
            onChange={(e) => {
              if (e.target.files) {
                void handleAddFiles(e.target.files);
                e.target.value = "";
              }
            }}
          />

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={16} />
            <span>Thêm Files Âm Thanh</span>
          </button>

          {items.length > 0 && (
            <button
              type="button"
              className="btn btn-download-all"
              onClick={() => void handleDownloadAll()}
              disabled={isExportingAll}
              title="Tải toàn bộ các file đã cắt thành 1 file ZIP"
            >
              <Archive size={16} />
              <span>
                {isExportingAll
                  ? exportProgressText
                  : `Tải Tất Cả (ZIP - ${items.length} files)`}
              </span>
            </button>
          )}

          {items.length > 0 && (
            <button
              type="button"
              className="btn btn-ghost danger"
              onClick={handleClearAll}
              title="Xóa danh sách hiện tại"
            >
              <Trash2 size={16} />
            </button>
          )}
        </div>
      </div>

      {/* Quick Batch Controls Toolbar */}
      {items.length > 0 && (
        <div className="batch-preset-bar">
          <div className="preset-bar-title">
            <Zap size={16} className="zap-icon" />
            <span>Công cụ cắt nhanh hàng loạt:</span>
          </div>

          <div className="preset-modes">
            <label className={`preset-radio ${batchMode === "trim_ends" ? "active" : ""}`}>
              <input
                type="radio"
                name="batchMode"
                checked={batchMode === "trim_ends"}
                onChange={() => setBatchMode("trim_ends")}
              />
              <span>Cắt đầu / đuôi</span>
            </label>

            <label className={`preset-radio ${batchMode === "fixed_length" ? "active" : ""}`}>
              <input
                type="radio"
                name="batchMode"
                checked={batchMode === "fixed_length"}
                onChange={() => setBatchMode("fixed_length")}
              />
              <span>Độ dài cố định</span>
            </label>

            <label className={`preset-radio ${batchMode === "auto_silence" ? "active" : ""}`}>
              <input
                type="radio"
                name="batchMode"
                checked={batchMode === "auto_silence"}
                onChange={() => setBatchMode("auto_silence")}
              />
              <span>Auto cắt im lặng</span>
            </label>
          </div>

          {/* Conditional inputs based on preset */}
          <div className="preset-inputs">
            {batchMode === "trim_ends" && (
              <div className="preset-input-group">
                <span>Bỏ</span>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={cutStartSec}
                  onChange={(e) => setCutStartSec(Math.max(0, parseFloat(e.target.value) || 0))}
                  className="preset-number-input"
                />
                <span>giây đầu &amp; Bỏ</span>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={cutEndSec}
                  onChange={(e) => setCutEndSec(Math.max(0, parseFloat(e.target.value) || 0))}
                  className="preset-number-input"
                />
                <span>giây cuối</span>
              </div>
            )}

            {batchMode === "fixed_length" && (
              <div className="preset-input-group">
                <span>Lấy đúng</span>
                <input
                  type="number"
                  step="1"
                  min="1"
                  value={fixedLengthSec}
                  onChange={(e) =>
                    setFixedLengthSec(Math.max(1, parseFloat(e.target.value) || 1))
                  }
                  className="preset-number-input"
                />
                <span>giây từ đầu file</span>
              </div>
            )}

            {batchMode === "auto_silence" && (
              <span className="preset-hint">
                Tự động phát hiện và loại bỏ tạp âm/khoảng lặng &lt; -40dB ở đầu và đuôi file.
              </span>
            )}

            <button
              type="button"
              className="btn btn-apply-batch"
              onClick={handleApplyBatchPreset}
              title="Áp dụng quy tắc cắt này cho tất cả file trong danh sách"
            >
              <Sparkles size={14} />
              <span>Áp dụng tất cả ({items.length})</span>
            </button>
          </div>
        </div>
      )}

      {/* Main List Area */}
      {items.length === 0 ? (
        <div
          className="audio-dropzone"
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          onClick={() => fileInputRef.current?.click()}
        >
          <div className="dropzone-icon-box">
            <Volume2 size={40} />
          </div>
          <h3 className="dropzone-title">Kéo &amp; thả các file âm thanh vào đây</h3>
          <p className="dropzone-desc">
            Hỗ trợ MP3, WAV, M4A, AAC, FLAC, OGG... Chọn cùng lúc hàng chục file. Xử lý trực tiếp
            bằng Web Audio API.
          </p>
          <button type="button" className="btn btn-secondary">
            <FolderOpen size={16} />
            <span>Chọn Files Từ Máy Tính</span>
          </button>
        </div>
      ) : (
        <div className="audio-stream-list">
          <div className="audio-list-meta-bar">
            <span>
              Tổng cộng: <strong>{items.length}</strong> file âm thanh
            </span>
            {downloadedCount > 0 && (
              <span className="downloaded-badge-count">
                <CheckCheck size={14} /> Đã tải {downloadedCount}/{items.length} file
              </span>
            )}
          </div>

          {items.map((item) => (
            <AudioTrimmerCard
              key={item.id}
              item={item}
              isPlaying={activePlayingId === item.id}
              playProgress={activePlayingId === item.id ? playProgress : 0}
              onPlayToggle={handlePlayToggle}
              onChangeRange={handleChangeRange}
              onDownload={handleDownloadSingle}
              onRemove={handleRemoveItem}
              onReset={handleResetItem}
            />
          ))}
        </div>
      )}
    </div>
  );
}
