import { useLayoutEffect, useRef, useState } from "react";
import { Maximize2, Minimize2, RotateCcw } from "lucide-react";
import type { LayoutConfig } from "../types/api";

interface StageCanvasEditorProps {
  layout: LayoutConfig;
  onChange: (next: LayoutConfig) => void;
  onReset: () => void;
}

const STAGE_SAFE_X_PCT = 1.5;
const STAGE_SAFE_TOP_PCT = 2.0;
const STAGE_SAFE_BOTTOM_PCT = 2.0;
const STAGE_SNAP_GAP_PCT = 1.25;
const STAGE_BASE_CARD_W_RATIO = 880 / 1080;

interface SolvedStagePct {
  cardLeftPct: number;
  cardTopPct: number;
  cardWPct: number;
  cardHPct: number;
  subLeftPct: number;
  subTopPct: number;
  subWPct: number;
  subHPct: number;
  subPushed: boolean;
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
}

function parseNumberOr(raw: string, fallback: number, min: number, max: number): number {
  if (raw.trim() === "") return fallback;
  const n = Number(raw);
  if (Number.isNaN(n)) return fallback;
  return clamp(n, min, max);
}

/**
 * Mirrors `solve_stage_layout_pct` in `src/threadstudio/core/models.py` 1:1.
 * Priority 1: Clamp comment card inside safe 9:16 screen bounds (hitting top pushes downward).
 * Priority 2: Mode-1 collision push — secondary video only slides down when overlapped by card.
 */
export function solveStageLayoutPct(layout: LayoutConfig, rawCardHPct: number): SolvedStagePct {
  const maxWPct = 100 - 2 * STAGE_SAFE_X_PCT;
  const maxHPct = 100 - STAGE_SAFE_TOP_PCT - STAGE_SAFE_BOTTOM_PCT;

  const rawCardWPct = clamp(STAGE_BASE_CARD_W_RATIO * layout.card_scale_pct, 22.22, maxWPct);
  const safeMeasuredH = Math.max(4, rawCardHPct);

  let finalCardWPct = rawCardWPct;
  let finalCardHPct = safeMeasuredH;
  if (safeMeasuredH > maxHPct) {
    const fitRatio = maxHPct / safeMeasuredH;
    finalCardWPct = Math.max(15, rawCardWPct * fitRatio);
    finalCardHPct = maxHPct;
  }

  const cardLeftPct = clamp(
    layout.card_x_pct - finalCardWPct / 2,
    STAGE_SAFE_X_PCT,
    100 - STAGE_SAFE_X_PCT - finalCardWPct
  );
  const cardTopPct = clamp(
    layout.card_y_pct - finalCardHPct / 2,
    STAGE_SAFE_TOP_PCT,
    100 - STAGE_SAFE_BOTTOM_PCT - finalCardHPct
  );
  const cardBottomPct = cardTopPct + finalCardHPct;

  const subWPct = clamp(layout.sub_w_pct, 10, maxWPct);
  const subHPct = clamp(layout.sub_h_pct, 8, maxHPct);
  const subLeftPct = clamp(
    layout.sub_x_pct - subWPct / 2,
    STAGE_SAFE_X_PCT,
    100 - STAGE_SAFE_X_PCT - subWPct
  );
  const desiredSubTopPct = clamp(
    layout.sub_y_pct - subHPct / 2,
    STAGE_SAFE_TOP_PCT,
    100 - STAGE_SAFE_BOTTOM_PCT - subHPct
  );

  const horizOverlap =
    cardLeftPct < subLeftPct + subWPct && cardLeftPct + finalCardWPct > subLeftPct;
  const vertCollision =
    cardTopPct <= desiredSubTopPct + subHPct &&
    cardBottomPct + STAGE_SNAP_GAP_PCT > desiredSubTopPct;

  let subTopPct = desiredSubTopPct;
  let subPushed = false;
  if (layout.sub_enabled && layout.sub_auto_adjust && horizOverlap && vertCollision) {
    const pushedTopPct = cardBottomPct + STAGE_SNAP_GAP_PCT;
    const maxSubTopPct = Math.max(STAGE_SAFE_TOP_PCT, 100 - STAGE_SAFE_BOTTOM_PCT - subHPct);
    subTopPct = Math.min(pushedTopPct, maxSubTopPct);
    subPushed = subTopPct > desiredSubTopPct + 0.05;
  }

  return {
    cardLeftPct,
    cardTopPct,
    cardWPct: finalCardWPct,
    cardHPct: finalCardHPct,
    subLeftPct,
    subTopPct,
    subWPct,
    subHPct,
    subPushed,
  };
}

export function StageCanvasEditor({ layout, onChange, onReset }: StageCanvasEditorProps) {
  const [activeLayer, setActiveLayer] = useState<"card" | "sub">("card");
  const [tallPreview, setTallPreview] = useState(false);
  const [measuredCardHPct, setMeasuredCardHPct] = useState(20);

  const stageRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{
    layer: "card" | "sub";
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);

  useLayoutEffect(() => {
    const stageEl = stageRef.current;
    const cardEl = cardRef.current;
    if (!stageEl || !cardEl) return;

    const measure = () => {
      const sh = stageEl.clientHeight;
      const ch = cardEl.offsetHeight;
      if (sh > 0 && ch > 0) {
        const nextPct = (ch / sh) * 100;
        setMeasuredCardHPct((prev) => (Math.abs(prev - nextPct) > 0.15 ? nextPct : prev));
      }
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(stageEl);
    ro.observe(cardEl);
    return () => ro.disconnect();
  }, [layout.card_scale_pct, tallPreview]);

  const solved = solveStageLayoutPct(layout, measuredCardHPct);

  const onPointerDown = (layer: "card" | "sub", e: React.PointerEvent) => {
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setActiveLayer(layer);
    const actualCardCenterX = solved.cardLeftPct + solved.cardWPct / 2;
    const actualCardCenterY = solved.cardTopPct + solved.cardHPct / 2;
    const actualSubCenterX = solved.subLeftPct + solved.subWPct / 2;
    const actualSubCenterY = solved.subTopPct + solved.subHPct / 2;

    dragRef.current = {
      layer,
      startX: e.clientX,
      startY: e.clientY,
      origX: layer === "card" ? actualCardCenterX : actualSubCenterX,
      origY: layer === "card" ? actualCardCenterY : actualSubCenterY,
    };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!dragRef.current || !stageRef.current) return;
    const rect = stageRef.current.getBoundingClientRect();
    const dxPct = ((e.clientX - dragRef.current.startX) / rect.width) * 100;
    const dyPct = ((e.clientY - dragRef.current.startY) / rect.height) * 100;

    if (dragRef.current.layer === "card") {
      const minX = STAGE_SAFE_X_PCT + solved.cardWPct / 2;
      const maxX = 100 - STAGE_SAFE_X_PCT - solved.cardWPct / 2;
      const minY = STAGE_SAFE_TOP_PCT + solved.cardHPct / 2;
      const maxY = 100 - STAGE_SAFE_BOTTOM_PCT - solved.cardHPct / 2;
      onChange({
        ...layout,
        card_x_pct: Number(clamp(dragRef.current.origX + dxPct, minX, Math.max(minX, maxX)).toFixed(1)),
        card_y_pct: Number(clamp(dragRef.current.origY + dyPct, minY, Math.max(minY, maxY)).toFixed(1)),
      });
    } else {
      const minX = STAGE_SAFE_X_PCT + solved.subWPct / 2;
      const maxX = 100 - STAGE_SAFE_X_PCT - solved.subWPct / 2;
      const minY = STAGE_SAFE_TOP_PCT + solved.subHPct / 2;
      const maxY = 100 - STAGE_SAFE_BOTTOM_PCT - solved.subHPct / 2;
      onChange({
        ...layout,
        sub_x_pct: Number(clamp(dragRef.current.origX + dxPct, minX, Math.max(minX, maxX)).toFixed(1)),
        sub_y_pct: Number(clamp(dragRef.current.origY + dyPct, minY, Math.max(minY, maxY)).toFixed(1)),
      });
    }
  };

  const onPointerUp = () => {
    dragRef.current = null;
  };

  return (
    <section className="card card-stretch">
      <div className="card-header">
        <div className="card-title">
          <span className="step-badge">2</span>
          Sân Khấu
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <button
            type="button"
            className={`btn btn-sm ${tallPreview ? "btn-stage-sim-active" : ""}`}
            onClick={() => setTallPreview((v) => !v)}
            title="Mô phỏng bài viết dài kèm ảnh để kiểm tra tự động đẩy Video phụ"
          >
            {tallPreview ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            {tallPreview ? "Thẻ chuẩn" : "Thử thẻ dài"}
          </button>
          <button type="button" className="btn btn-sm" onClick={onReset}>
            <RotateCcw size={13} />
            Đặt lại
          </button>
        </div>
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
              className={`stage-sub-node ${activeLayer === "sub" ? "selected" : ""} ${
                solved.subPushed ? "pushed" : ""
              }`}
              style={{
                left: `${solved.subLeftPct}%`,
                top: `${solved.subTopPct}%`,
                width: `${solved.subWPct}%`,
                height: `${solved.subHPct}%`,
                borderRadius: `${Math.round(layout.sub_radius_px * 0.25)}px`,
              }}
              onPointerDown={(e) => onPointerDown("sub", e)}
            >
              <div>VIDEO PHỤ (MEME / ANIME)</div>
              <div style={{ fontSize: 9, opacity: 0.85 }}>
                {solved.subPushed ? "Đã tự dính dưới đáy thẻ bình luận" : "Kéo thả để đổi vị trí"}
              </div>
            </div>
          )}

          <div
            ref={cardRef}
            className={`stage-card-node ${layout.card_theme} ${
              activeLayer === "card" ? "selected" : ""
            }`}
            style={{
              left: `${solved.cardLeftPct}%`,
              top: `${solved.cardTopPct}%`,
              width: `${solved.cardWPct}%`,
              borderRadius: `${Math.round(layout.card_radius_px * 0.3)}px`,
            }}
            onPointerDown={(e) => onPointerDown("card", e)}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700, marginBottom: 4 }}>
              <span>{layout.hide_username ? "@******" : "@yumemikawa"}</span>
              <span style={{ opacity: 0.6 }}>threads</span>
            </div>
            <div style={{ opacity: 0.92 }}>
              {tallPreview
                ? "Sao tự nhiên 1 ngày đang 500k nhảy lên được 2tr3 vậy mọi người, mình có nằm mơ không..."
                : "Có ai thích từ này trong tiếng Việt giống mình không..."}
            </div>
            {tallPreview && (
              <div className="stage-card-mock-photo" aria-hidden="true">
                Ảnh đính kèm bài gốc (Mô phỏng thẻ cao)
              </div>
            )}
            <div style={{ marginTop: 5, opacity: 0.55, fontSize: 9 }}>♡ 81 · 💬 22 · ↻ 66</div>
          </div>
        </div>

        <div className="stage-controls-panel">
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
            <div className="stage-tab-fields">
              <div className="stage-hint-note">
                Ưu tiên giữ thẻ trong khung 9:16: chạm đỉnh tự đẩy xuống dưới
                {layout.sub_enabled && layout.sub_auto_adjust
                  ? " và tự đẩy Video phụ dính theo đáy thẻ."
                  : "."}
              </div>
              <div className="three-col">
                <div>
                  <label className="field-label">
                    <span>X %</span>
                  </label>
                  <input
                    type="number"
                    min={5}
                    max={95}
                    className="input"
                    value={layout.card_x_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        card_x_pct: parseNumberOr(e.target.value, 50, 5, 95),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Y %</span>
                  </label>
                  <input
                    type="number"
                    min={2}
                    max={98}
                    className="input"
                    value={layout.card_y_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        card_y_pct: parseNumberOr(e.target.value, 28, 2, 98),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Cỡ %</span>
                  </label>
                  <input
                    type="number"
                    min={40}
                    max={125}
                    className="input"
                    value={layout.card_scale_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        card_scale_pct: parseNumberOr(e.target.value, 108, 40, 125),
                      })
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
                    min={0}
                    max={64}
                    className="input"
                    value={layout.card_radius_px}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        card_radius_px: Math.round(parseNumberOr(e.target.value, 0, 0, 64)),
                      })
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
            <div className="stage-tab-fields">
              <div className="gen-check-group stage-check-compact">
                <label className="gen-check-row">
                  <input
                    type="checkbox"
                    checked={layout.sub_enabled}
                    onChange={(e) => onChange({ ...layout, sub_enabled: e.target.checked })}
                  />
                  <span>Hiển thị khung Video phụ (Meme / Anime)</span>
                </label>
                <label
                  className="gen-check-row"
                  style={{ opacity: layout.sub_enabled ? 1 : 0.5 }}
                >
                  <input
                    type="checkbox"
                    checked={layout.sub_auto_adjust}
                    disabled={!layout.sub_enabled}
                    onChange={(e) =>
                      onChange({ ...layout, sub_auto_adjust: e.target.checked })
                    }
                  />
                  <span>Tự động tinh chỉnh (dính đáy thẻ khi bị đè)</span>
                </label>
              </div>
              <div className="three-col">
                <div>
                  <label className="field-label">
                    <span>X %</span>
                  </label>
                  <input
                    type="number"
                    min={5}
                    max={95}
                    className="input"
                    value={layout.sub_x_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_x_pct: parseNumberOr(e.target.value, 50, 5, 95),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Y %</span>
                  </label>
                  <input
                    type="number"
                    min={5}
                    max={95}
                    className="input"
                    value={layout.sub_y_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_y_pct: parseNumberOr(e.target.value, 64, 5, 95),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Rộng %</span>
                  </label>
                  <input
                    type="number"
                    min={15}
                    max={97}
                    className="input"
                    value={layout.sub_w_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_w_pct: parseNumberOr(e.target.value, 86, 15, 97),
                      })
                    }
                  />
                </div>
              </div>
              <div className="three-col">
                <div>
                  <label className="field-label">
                    <span>Cao %</span>
                  </label>
                  <input
                    type="number"
                    min={10}
                    max={80}
                    className="input"
                    value={layout.sub_h_pct}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_h_pct: parseNumberOr(e.target.value, 26, 10, 80),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Bo góc (px)</span>
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={64}
                    className="input"
                    value={layout.sub_radius_px}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_radius_px: Math.round(parseNumberOr(e.target.value, 0, 0, 64)),
                      })
                    }
                  />
                </div>
                <div>
                  <label className="field-label">
                    <span>Tỉ lệ khung</span>
                  </label>
                  <select
                    className="select"
                    value={layout.sub_fit}
                    onChange={(e) =>
                      onChange({
                        ...layout,
                        sub_fit: e.target.value as "cover" | "contain",
                      })
                    }
                  >
                    <option value="cover">Lấp đầy (Cover)</option>
                    <option value="contain">Vừa khít (Contain)</option>
                  </select>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
