import { useMemo, useState } from "react";
import { AlertTriangle, CheckSquare, RefreshCw, Square, Users } from "lucide-react";
import type { SocialChannel } from "../types/api";
import { ChannelAvatar } from "./ChannelAvatar";

interface ChannelSelectorProps {
  channels: SocialChannel[];
  selectedUids: string[];
  loading: boolean;
  onChange: (uids: string[]) => void;
  onRefresh: () => void;
  onOpenAccounts?: () => void;
}

export function ChannelSelector({
  channels,
  selectedUids,
  loading,
  onChange,
  onRefresh,
  onOpenAccounts,
}: ChannelSelectorProps) {
  const [platformFilter, setPlatformFilter] = useState<string>("all");

  const platforms = useMemo(() => {
    const counts = new Map<string, number>();
    for (const ch of channels) {
      counts.set(ch.platform, (counts.get(ch.platform) || 0) + 1);
    }
    return Array.from(counts.entries());
  }, [channels]);

  const filtered = useMemo(() => {
    if (platformFilter === "all") return channels;
    return channels.filter((c) => c.platform === platformFilter);
  }, [channels, platformFilter]);

  const selectableFiltered = filtered.filter((c) => c.supported);
  const autoSelectableFiltered = useMemo(() => {
    const fresh = selectableFiltered.filter((c) => !c.quota_exhausted);
    return fresh.length > 0 ? fresh : selectableFiltered;
  }, [selectableFiltered]);
  const allFilteredSelected =
    autoSelectableFiltered.length > 0 &&
    autoSelectableFiltered.every((c) => selectedUids.includes(c.uid));

  const toggleOne = (uid: string) => {
    if (selectedUids.includes(uid)) {
      onChange(selectedUids.filter((id) => id !== uid));
    } else {
      onChange([...selectedUids, uid]);
    }
  };

  const toggleAllVisible = () => {
    const visibleUids = selectableFiltered.map((c) => c.uid);
    if (allFilteredSelected) {
      onChange(selectedUids.filter((id) => !visibleUids.includes(id)));
    } else {
      const targetUids = autoSelectableFiltered.map((c) => c.uid);
      const merged = new Set([...selectedUids, ...targetUids]);
      onChange(Array.from(merged));
    }
  };

  const platformClass = (platform: string) => {
    if (platform === "youtube") return "platform-youtube";
    if (platform === "tiktok") return "platform-tiktok";
    return "platform-other";
  };

  return (
    <section className="card">
      <div className="card-header">
        <div className="card-title">
          <span className="step-badge">2</span>
          Chọn Nền tảng & Kênh Đăng ({selectedUids.length} đã chọn)
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn btn-sm"
            onClick={toggleAllVisible}
            disabled={selectableFiltered.length === 0}
          >
            {allFilteredSelected ? "Bỏ chọn nhóm này" : "Chọn tất cả hỗ trợ"}
          </button>
          <button type="button" className="btn btn-sm" onClick={onRefresh} disabled={loading}>
            <RefreshCw size={13} className={loading ? "spin" : ""} />
            Làm mới
          </button>
        </div>
      </div>

      <div className="chip-row">
        <button
          type="button"
          className={`filter-chip ${platformFilter === "all" ? "active" : ""}`}
          onClick={() => setPlatformFilter("all")}
        >
          Tất cả ({channels.length})
        </button>
        {platforms.map(([plat, count]) => (
          <button
            key={plat}
            type="button"
            className={`filter-chip ${platformFilter === plat ? "active" : ""}`}
            onClick={() => setPlatformFilter(plat)}
          >
            {plat.toUpperCase()} ({count})
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div
          className="muted"
          style={{
            padding: "16px 12px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
            borderRadius: 10,
            border: "1px dashed var(--border)",
            background: "var(--bg-input)",
          }}
        >
          <span>
            Chưa có kênh nào trong nhóm này. Hãy quét từ Browser Profile hoặc thêm kênh trong trang{" "}
            <strong>Tài Khoản &amp; Profile</strong>.
          </span>
          {onOpenAccounts && (
            <button type="button" className="btn btn-sm btn-primary" onClick={onOpenAccounts}>
              <Users size={13} />
              Mở Tài Khoản &amp; Profile
            </button>
          )}
        </div>
      ) : (
        <div className="channel-grid">
          {filtered.map((ch) => {
            const isSelected = selectedUids.includes(ch.uid);
            return (
              <button
                key={ch.uid}
                type="button"
                disabled={!ch.supported}
                title={
                  ch.supported
                    ? `${ch.display_name} (${ch.provider_id})`
                    : `Nền tảng ${ch.platform_label} chưa có script uploader`
                }
                className={`channel-card ${isSelected ? "selected" : ""} ${
                  !ch.supported ? "disabled" : ""
                }`}
                onClick={() => ch.supported && toggleOne(ch.uid)}
              >
                <div style={{ paddingTop: 6, color: isSelected ? "var(--accent)" : "var(--text-dim)" }}>
                  {isSelected ? <CheckSquare size={17} /> : <Square size={17} />}
                </div>
                <ChannelAvatar
                  name={ch.display_name}
                  avatarUrl={ch.avatar_url}
                  platform={ch.platform}
                  size={34}
                />
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 3, flexWrap: "wrap" }}>
                    <span className={`platform-tag ${platformClass(ch.platform)}`}>
                      {ch.platform_label}
                    </span>
                    {ch.quota_exhausted && (
                      <span className="quota-pill" title="Kênh này đã đạt giới hạn tải lên trong 24h gần nhất">
                        <AlertTriangle size={11} aria-hidden="true" />
                        Đã hết lượt upload
                      </span>
                    )}
                    {(ch.warnings ?? []).map((w) => (
                      <span key={w.code} className="quota-pill" title={w.message}>
                        <AlertTriangle size={11} aria-hidden="true" />
                        {w.badge}
                      </span>
                    ))}
                    {!ch.supported && <span className="dim">Chưa hỗ trợ</span>}
                  </div>
                  <div
                    style={{
                      fontWeight: 600,
                      fontSize: 13.5,
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {ch.display_name}
                  </div>
                  <div className="dim">
                    {ch.handle || ch.account_id} · {ch.provider_id}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
