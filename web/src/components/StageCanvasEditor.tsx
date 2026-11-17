import { useRef, useState } from "react";
import { RotateCcw } from "lucide-react";
import type { LayoutConfig } from "../types/api";

interface StageCanvasEditorProps {
  layout: LayoutConfig;
  onChange: (next: LayoutConfig) => void;
  onReset: () => void;
}

export function StageCanvasEditor({ layout, onChange, onReset }: StageCanvasEditorProps) {
  const [activeLayer, setActiveLayer] = useState<"card" | "sub">("card");
  const stageRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{
    layer: "card" | "sub";
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);

  const clamp = (val: number, min: number, max: number) => Math.max(min, Math.min(max, val));

  const onPointerDown = (layer: "card" | "sub", e: React.PointerEvent) => {
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setActiveLayer(layer);
    dragRef.current = {
      layer,
      startX: e.clientX,
      startY: e.clientY,
      origX: layer === "card" ? layout.card_x_pct : layout.sub_x_pct,
      origY: layer === "card" ? layout.card_y_pct : layout.sub_y_pct,
    };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!dragRef.current || !stageRef.current) return;
    const rect = stageRef.current.getBoundingClientRect();
    const dxPct = ((e.clientX - dragRef.current.startX) / rect.width) * 100;
    const dyPct = ((e.clientY - dragRef.current.startY) / rect.height) * 100;

    if (dragRef.current.layer === "card") {
      onChange({
        ...layout,
        card_x_pct: Number(clamp(dragRef.current.origX + dxPct, 10, 90).toFixed(1)),
        card_y_pct: Number(clamp(dragRef.current.origY + dyPct, 8, 92).toFixed(1)),
      });
    } else {
      onChange({
        ...layout,
        sub_x_pct: Number(clamp(dragRef.current.origX + dxPct, 10, 90).toFixed(1)),
        sub_y_pct: Number(clamp(dragRef.current.origY + dyPct, 10, 90).toFixed(1)),
      });
    }
  };

  const onPointerUp = () => {
    dragRef.current = null;
  };

  const cardWidthPct = clamp((layout.card_scale_pct / 108) * 86, 40, 96);

  return (
    <section className="card">
      <div className="card-header">
        <div className="card-title">
          <span className="step-badge">2</span>
          Sân Khấu 9:16 Kéo-Thả
        </div>
        <button type="button" className="btn btn-sm" onClick={onReset}>
          <RotateCcw size={13} />
          Đặt lại
        </button>
      </div>

      <div className="stage-wrapper">
        <div
          ref={stageRef}
          className="stage-box"
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
        >
          {layout.sub_enabled && (
            <div
              className={`stage-sub-node ${activeLayer === "sub" ? "selected" : ""}`}
              style={{
                left: `${layout.sub_x_pct}%`,
                top: `${layout.sub_y_pct}%`,
                width: `${layout.sub_w_pct}%`,
                height: `${layout.sub_h_pct}%`,
                borderRadius: `${Math.round(layout.sub_radius_px * 0.25)}px`,
              }}
              onPointerDown={(e) => onPointerDown("sub", e)}
            >
              <div>VIDEO PHỤ (MEME / ANIME)</div>
              <div style={{ fontSize: 9, opacity: 0.8 }}>Kéo thả để đổi vị trí</div>
            </div>
          )}

          <div
            className={`stage-card-node ${layout.card_theme} ${
              activeLayer === "card" ? "selected" : ""
            }`}
            style={{
              left: `${layout.card_x_pct}%`,
              top: `${layout.card_y_pct}%`,
              width: `${cardWidthPct}%`,
              borderRadius: `${Math.round(layout.card_radius_px * 0.3)}px`,
            }}
            onPointerDown={(e) => onPointerDown("card", e)}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700, marginBottom: 4 }}>
              <span>{layout.hide_username ? "@******" : "@yumemikawa"}</span>
              <span style={{ opacity: 0.6 }}>threads</span>
            </div>
            <div style={{ opacity: 0.9 }}>
              Có ai thích từ này trong tiếng Việt giống mình không...
            </div>
            <div style={{ marginTop: 5, opacity: 0.55, fontSize: 9 }}>♡ 81 · 💬 22 · ↻ 66</div>
          </div>
        </div>

        <div style={{ width: "100%" }}>
          <div className="tabs" style={{ width: "100%", marginBottom: 10 }}>
            <button
              type="button"
              className={`tab-btn ${activeLayer === "card" ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => setActiveLayer("card")}
            >
              Thẻ bình luận
            </button>
            <button
              type="button"
              className={`tab-btn ${activeLayer === "sub" ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => setActiveLayer("sub")}
            >
              Video phụ
            </button>
          </div>

          {activeLayer === "card" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="three-col">
                <div>
                  <label className="field-label">
                    <span>X %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.card_x_pct}
                    onChange={(e) =>
                      onChange({ ...layout, card_x_pct: Number(e.target.value) || 50 })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Y %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.card_y_pct}
                    onChange={(e) =>
                      onChange({ ...layout, card_y_pct: Number(e.target.value) || 28 })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Cỡ %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.card_scale_pct}
                    onChange={(e) =>
                      onChange({ ...layout, card_scale_pct: Number(e.target.value) || 100 })
                    }
                  />
                </div>
              </div>
              <div className="two-col">
                <div>
                  <label className="field-label">
                    <span>Bo góc (px)</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.card_radius_px}
                    onChange={(e) =>
                      onChange({ ...layout, card_radius_px: Math.max(0, Number(e.target.value) || 0) })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Nền thẻ</span>
                  </label>
                  <select
                    className="select"
                    value={layout.card_theme}
                    onChange={(e) =>
                      onChange({ ...layout, card_theme: e.target.value as "light" | "dark" })
                    }
                  >
                    <option value="light">Trắng (Chuẩn Threads)</option>
                    <option value="dark">Tối (Dark Card)</option>
                  </select>
                </div>
              </div>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                <input
                  type="checkbox"
                  checked={layout.sub_enabled}
                  onChange={(e) => onChange({ ...layout, sub_enabled: e.target.checked })}
                />
                Hiển thị khung Video phụ (Meme / Anime)
              </label>
              <div className="three-col">
                <div>
                  <label className="field-label">
                    <span>X %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.sub_x_pct}
                    onChange={(e) =>
                      onChange({ ...layout, sub_x_pct: Number(e.target.value) || 50 })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Y %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.sub_y_pct}
                    onChange={(e) =>
                      onChange({ ...layout, sub_y_pct: Number(e.target.value) || 64 })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Rộng %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.sub_w_pct}
                    onChange={(e) =>
                      onChange({ ...layout, sub_w_pct: Number(e.target.value) || 86 })
                    }
                  />
                </div>
              </div>
              <div className="two-col">
                <div>
                  <label className="field-label">
                    <span>Cao %</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.sub_h_pct}
                    onChange={(e) =>
                      onChange({ ...layout, sub_h_pct: Number(e.target.value) || 26 })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Bo góc (px)</span>
                  </label>
                  <input
                    type="number"
                    className="input"
                    value={layout.sub_radius_px}
                    onChange={(e) =>
                      onChange({ ...layout, sub_radius_px: Math.max(0, Number(e.target.value) || 0) })
                    }
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
