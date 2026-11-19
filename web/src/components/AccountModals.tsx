import { type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Globe,
  KeyRound,
  Loader2,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import type {
  AccountSettingsDTO,
  BrowserProfileDTO,
  CreateProfilePayload,
  ManualChannelPayload,
  SocialChannel,
  StartScanPayload,
  UpdateChannelPayload,
  UpdateProfilePayload,
} from "../types/api";
import { ChannelAvatar } from "./ChannelAvatar";
import { HashtagInput } from "./HashtagInput";
import { ScheduleTimesInput } from "./ScheduleTimesInput";

interface NativeModalProps {
  open: boolean;
  title: string;
  onClose: () => void;
  maxWidth?: number;
  lightDismiss?: boolean;
  children: ReactNode;
}

export function NativeModal({
  open,
  title,
  onClose,
  maxWidth = 520,
  lightDismiss = true,
  children,
}: NativeModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const pressedOutsideRef = useRef(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  if (!open) return null;

  const isPointerOutside = (
    evt: React.PointerEvent<HTMLDialogElement>,
    dialog: HTMLDialogElement
  ) => {
    const r = dialog.getBoundingClientRect();
    return (
      evt.clientX < r.left ||
      evt.clientX > r.right ||
      evt.clientY < r.top ||
      evt.clientY > r.bottom
    );
  };

  return (
    <dialog
      ref={dialogRef}
      className="native-modal"
      style={{ maxWidth }}
      aria-labelledby={titleId}
      {...({ closedby: lightDismiss ? "any" : "closerequest" } as Record<string, string>)}
      onClose={(e) => {
        e.currentTarget.returnValue = "";
        onClose();
      }}
      onPointerDown={(e) => {
        if (!lightDismiss || "closedBy" in HTMLDialogElement.prototype) return;
        pressedOutsideRef.current = isPointerOutside(e, e.currentTarget);
      }}
      onPointerUp={(e) => {
        if (!lightDismiss || "closedBy" in HTMLDialogElement.prototype) return;
        if (pressedOutsideRef.current && isPointerOutside(e, e.currentTarget)) {
          e.currentTarget.close();
        }
        pressedOutsideRef.current = false;
      }}
    >
      <div className="native-modal-header">
        <h2 id={titleId} className="native-modal-title">
          {title}
        </h2>
        <button
          type="button"
          className="btn btn-sm btn-ghost"
          aria-label="Đóng hộp thoại"
          onClick={() => dialogRef.current?.close()}
        >
          <X size={16} />
        </button>
      </div>
      {children}
    </dialog>
  );
}

// ---------------------------------------------------------------------------
// 1. Create Camoufox Profile Modal (with Smart MMO Proxy Preview)
// ---------------------------------------------------------------------------

function previewProxyFormat(raw: string): { valid: boolean; masked: string; hint: string } {
  const clean = raw.trim();
  if (!clean || clean.toLowerCase() === "direct") {
    return { valid: true, masked: "Direct (IP gốc của máy)", hint: "" };
  }

  let candidate = clean;
  if (!candidate.includes("@")) {
    let scheme = "http";
    let rest = candidate;
    if (candidate.includes("://")) {
      const idx = candidate.indexOf("://");
      scheme = candidate.slice(0, idx).toLowerCase() || "http";
      rest = candidate.slice(idx + 3);
    }
    const parts = rest.split(":");
    if (parts.length >= 4 && /^\d+$/.test(parts[1].trim())) {
      const host = parts[0].trim();
      const port = parts[1].trim();
      const user = parts[2].trim();
      const pw = parts.slice(3).join(":").trim();
      if (host && user) {
        candidate = `${scheme}://${encodeURIComponent(user)}:${encodeURIComponent(pw)}@${host}:${port}`;
      }
    } else if (!candidate.includes("://")) {
      candidate = `http://${candidate}`;
    }
  } else if (!candidate.includes("://")) {
    candidate = `http://${candidate}`;
  }

  try {
    const parsed = new URL(candidate);
    const portNum = Number(parsed.port);
    if (!parsed.hostname || !portNum || portNum < 1 || portNum > 65535) {
      return {
        valid: false,
        masked: "",
        hint: "Thiếu host hoặc port hợp lệ (VD: 103.1.2.3:8080:user:pass hoặc http://user:pass@ip:port)",
      };
    }
    const userPart = parsed.username
      ? parsed.password
        ? `${decodeURIComponent(parsed.username)}:••••@`
        : `${decodeURIComponent(parsed.username)}@`
      : "";
    return {
      valid: true,
      masked: `${parsed.protocol}//${userPart}${parsed.hostname}:${parsed.port}`,
      hint: "Tự động bật GeoIP & Humanize theo vùng địa lý của Proxy",
    };
  } catch {
    return {
      valid: false,
      masked: "",
      hint: "Định dạng đúng: ip:port:user:pass hoặc http://user:pass@ip:port",
    };
  }
}

interface CreateProfileModalProps {
  open: boolean;
  editingProfile?: BrowserProfileDTO | null;
  onClose: () => void;
  onCreate: (payload: CreateProfilePayload) => Promise<void>;
  onUpdate?: (profileId: string, payload: UpdateProfilePayload) => Promise<void>;
}

export function CreateProfileModal({
  open,
  editingProfile,
  onClose,
  onCreate,
  onUpdate,
}: CreateProfileModalProps) {
  const isEdit = Boolean(editingProfile);
  const [name, setName] = useState("");
  const [proxy, setProxy] = useState("");
  const [clearProxy, setClearProxy] = useState(false);
  const [osName, setOsName] = useState<"macos" | "windows" | "linux">("macos");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      setName(editingProfile ? editingProfile.name : "");
      setProxy("");
      setClearProxy(false);
      setOsName(
        editingProfile?.os_name === "windows" || editingProfile?.os_name === "linux"
          ? editingProfile.os_name
          : "macos"
      );
      setError("");
    }
  }, [open, editingProfile]);

  const proxyCheck = useMemo(
    () => (clearProxy ? { valid: true, masked: "", hint: "" } : previewProxyFormat(proxy)),
    [proxy, clearProxy]
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("Vui lòng nhập tên Profile.");
      return;
    }
    if (!proxyCheck.valid) {
      setError(proxyCheck.hint || "Proxy không hợp lệ.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      if (isEdit && editingProfile && onUpdate) {
        const payload: UpdateProfilePayload = {
          name: name.trim(),
          os_name: osName,
        };
        if (clearProxy) {
          payload.proxy = "";
        } else if (proxy.trim()) {
          payload.proxy = proxy.trim();
        }
        await onUpdate(editingProfile.id, payload);
      } else {
        await onCreate({ name: name.trim(), proxy: proxy.trim(), os_name: osName });
      }
      onClose();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : isEdit
            ? "Không thể cập nhật Profile."
            : "Không thể tạo Profile."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <NativeModal
      open={open}
      title={isEdit ? "Cài đặt Profile Camoufox" : "Tạo Profile Camoufox Mới"}
      onClose={onClose}
      maxWidth={480}
    >
      <form onSubmit={(e) => void handleSubmit(e)}>
        <div className="modal-body">
          <div>
            <label className="field-label" htmlFor="prof-name-input">
              <span>Tên Profile *</span>
            </label>
            <input
              id="prof-name-input"
              className="input"
              autoFocus
              placeholder="VD: yt-tam-su-01 hoặc tiktok-hai-02"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>

          <div>
            <label className="field-label" htmlFor="prof-proxy-input">
              <span>Proxy (Tuỳ chọn)</span>
              <span className="dim">Hỗ trợ ip:port:user:pass</span>
            </label>
            <input
              id="prof-proxy-input"
              className="input"
              placeholder={
                isEdit && editingProfile?.has_proxy && !clearProxy
                  ? `Đang dùng: ${editingProfile.proxy_label} — nhập mới để đổi`
                  : "ip:port:user:pass hoặc http://user:pass@ip:port"
              }
              value={proxy}
              disabled={clearProxy}
              onChange={(e) => {
                setClearProxy(false);
                setProxy(e.target.value);
              }}
            />
            {clearProxy ? (
              <div
                style={{
                  marginTop: 6,
                  fontSize: 12,
                  color: "var(--warning, #f59e0b)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <span>⚠ Sẽ xóa proxy và chuyển sang kết nối Direct IP.</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ padding: "2px 8px", fontSize: 11 }}
                  onClick={() => setClearProxy(false)}
                >
                  Hoàn tác
                </button>
              </div>
            ) : proxy.trim() ? (
              <div
                style={{
                  marginTop: 6,
                  fontSize: 12,
                  color: proxyCheck.valid ? "var(--success)" : "var(--danger)",
                }}
              >
                {proxyCheck.valid ? `✓ Sẽ lưu: ${proxyCheck.masked}` : `⚠ ${proxyCheck.hint}`}
              </div>
            ) : isEdit && editingProfile?.has_proxy ? (
              <div
                className="dim"
                style={{
                  marginTop: 6,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <span>Giữ nguyên proxy hiện tại ({editingProfile.proxy_label}).</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ padding: "2px 8px", fontSize: 11, color: "var(--danger)" }}
                  onClick={() => {
                    setProxy("");
                    setClearProxy(true);
                  }}
                >
                  Xóa proxy
                </button>
              </div>
            ) : (
              <div className="dim" style={{ marginTop: 5 }}>
                Để trống nếu muốn dùng kết nối mạng trực tiếp (Direct IP).
              </div>
            )}
          </div>

          <div>
            <span className="field-label">Hệ điều hành giả lập (Fingerprint OS)</span>
            <div className="os-seg-group" role="radiogroup" aria-label="Hệ điều hành giả lập">
              {(
                [
                  ["macos", "macOS"],
                  ["windows", "Windows"],
                  ["linux", "Linux"],
                ] as const
              ).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  role="radio"
                  aria-checked={osName === val}
                  className={`os-seg-btn ${osName === val ? "active" : ""}`}
                  onClick={() => setOsName(val)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {error && <div className="alert-error">{error}</div>}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Hủy
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={saving || !name.trim() || !proxyCheck.valid}
          >
            {saving ? (
              <Loader2 size={15} className="spin" />
            ) : isEdit ? (
              <Check size={15} />
            ) : (
              <Plus size={15} />
            )}
            {saving
              ? isEdit
                ? "Đang lưu..."
                : "Đang tạo..."
              : isEdit
                ? "Lưu thay đổi"
                : "Tạo Profile"}
          </button>
        </div>
      </form>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 2. Manual Social Channel Modal
// ---------------------------------------------------------------------------

interface ManualChannelModalProps {
  open: boolean;
  profiles: BrowserProfileDTO[];
  providerId: string;
  platformLabels: Record<string, string>;
  onClose: () => void;
  onSave: (payload: ManualChannelPayload) => Promise<void>;
}

export function ManualChannelModal({
  open,
  profiles,
  providerId,
  platformLabels,
  onClose,
  onSave,
}: ManualChannelModalProps) {
  const [platform, setPlatform] = useState("youtube");
  const [profileId, setProfileId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [handle, setHandle] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      setPlatform("youtube");
      setProfileId(profiles[0]?.id || "");
      setAccountId("");
      setDisplayName("");
      setHandle("");
      setError("");
    }
  }, [open, profiles]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profileId || !accountId.trim() || !displayName.trim()) {
      setError("Vui lòng chọn Profile chủ quản và nhập đầy đủ Account ID, Tên kênh.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave({
        platform,
        provider_id: providerId,
        profile_id: profileId,
        account_id: accountId.trim(),
        display_name: displayName.trim(),
        handle: handle.trim(),
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể lưu kênh.");
    } finally {
      setSaving(false);
    }
  };

  const platformsList = Object.entries(platformLabels).length
    ? Object.entries(platformLabels)
    : [
        ["youtube", "YouTube"],
        ["tiktok", "TikTok"],
        ["facebook", "Facebook"],
        ["instagram", "Instagram"],
        ["threads", "Threads"],
      ];

  return (
    <NativeModal open={open} title="Thêm Kênh Mạng Xã Hội Thủ Công" onClose={onClose} maxWidth={490}>
      <form onSubmit={(e) => void handleSubmit(e)}>
        <div className="modal-body">
          <div className="two-col">
            <div>
              <label className="field-label" htmlFor="man-platform">
                <span>Nền tảng</span>
              </label>
              <select
                id="man-platform"
                className="select"
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}
              >
                {platformsList.map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="field-label" htmlFor="man-profile">
                <span>Profile chủ quản ({providerId}) *</span>
              </label>
              <select
                id="man-profile"
                className="select"
                value={profileId}
                onChange={(e) => setProfileId(e.target.value)}
              >
                {profiles.length === 0 ? (
                  <option value="">Chưa có profile nào</option>
                ) : (
                  profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.is_running ? "Đang chạy" : "Đã tắt"})
                    </option>
                  ))
                )}
              </select>
            </div>
          </div>

          <div>
            <label className="field-label" htmlFor="man-acc-id">
              <span>Account / Channel ID *</span>
            </label>
            <input
              id="man-acc-id"
              className="input"
              autoFocus
              placeholder={
                platform === "youtube"
                  ? "VD: UCxxxxxxxxxxxxxx (Mã kênh YouTube)"
                  : "VD: username_tiktok (không kèm @)"
              }
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
            />
          </div>

          <div className="two-col">
            <div>
              <label className="field-label" htmlFor="man-disp-name">
                <span>Tên hiển thị của kênh *</span>
              </label>
              <input
                id="man-disp-name"
                className="input"
                placeholder="VD: Góc Tâm Sự Đêm"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="man-handle">
                <span>Handle (Tuỳ chọn)</span>
              </label>
              <input
                id="man-handle"
                className="input"
                placeholder="@handle"
                value={handle}
                onChange={(e) => setHandle(e.target.value)}
              />
            </div>
          </div>

          {error && <div className="alert-error">{error}</div>}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Hủy
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={saving || !profileId || !accountId.trim() || !displayName.trim()}
          >
            {saving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
            {saving ? "Đang lưu..." : "Lưu Kênh"}
          </button>
        </div>
      </form>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 3. Multi-Threaded Scan Channels Modal
// ---------------------------------------------------------------------------

interface ScanChannelsModalProps {
  open: boolean;
  profiles: BrowserProfileDTO[];
  providerId: string;
  scanners: string[];
  platformLabels: Record<string, string>;
  browserHeadless: boolean;
  onClose: () => void;
  onStartScan: (payload: StartScanPayload) => Promise<void>;
}

export function ScanChannelsModal({
  open,
  profiles,
  providerId,
  scanners,
  platformLabels,
  browserHeadless,
  onClose,
  onStartScan,
}: ScanChannelsModalProps) {
  const runningProfiles = useMemo(() => profiles.filter((p) => p.is_running), [profiles]);
  const [scope, setScope] = useState<"running" | "all" | "custom">("all");
  const [pickedIds, setPickedIds] = useState<string[]>([]);
  const [selectedPlats, setSelectedPlats] = useState<string[]>(["youtube", "tiktok"]);
  const [concurrency, setConcurrency] = useState(2);
  const [profQuery, setProfQuery] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      const availScanners = scanners.length > 0 ? scanners : ["youtube", "tiktok"];
      setSelectedPlats(availScanners);
      setScope(runningProfiles.length > 0 ? "running" : "all");
      setPickedIds(profiles.slice(0, 1).map((p) => p.id));
      setConcurrency(2);
      setProfQuery("");
      setError("");
    }
  }, [open, profiles, runningProfiles.length, scanners]);

  const filteredCustomProfiles = useMemo(() => {
    const q = profQuery.trim().toLowerCase();
    if (!q) return profiles;
    return profiles.filter((p) => p.name.toLowerCase().includes(q));
  }, [profiles, profQuery]);

  const togglePlat = (plat: string) => {
    setSelectedPlats((prev) =>
      prev.includes(plat) ? prev.filter((p) => p !== plat) : [...prev, plat]
    );
  };

  const toggleProfileId = (id: string) => {
    setPickedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedPlats.length === 0) {
      setError("Vui lòng chọn ít nhất 1 nền tảng cần quét.");
      return;
    }
    let profileIds: string[];
    if (scope === "running") {
      profileIds = ["__all_running__"];
    } else if (scope === "all") {
      profileIds = ["__all_profiles__"];
    } else {
      if (pickedIds.length === 0) {
        setError("Vui lòng tích chọn ít nhất 1 profile cần quét.");
        return;
      }
      profileIds = pickedIds;
    }

    setError("");
    setSubmitting(true);
    try {
      await onStartScan({
        provider_id: providerId,
        profile_ids: profileIds,
        platforms: selectedPlats,
        concurrency,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể bắt đầu quét kênh.");
    } finally {
      setSubmitting(false);
    }
  };

  const scannerList = scanners.length > 0 ? scanners : ["youtube", "tiktok"];

  return (
    <NativeModal open={open} title="Quét Kênh Từ Browser Profiles" onClose={onClose} maxWidth={540}>
      <form onSubmit={(e) => void handleSubmit(e)}>
        <div className="modal-body">
          <div>
            <span className="field-label">Phạm vi Profile cần quét ({providerId.toUpperCase()})</span>
            <div className="scope-radio-grid">
              {runningProfiles.length > 0 && (
                <label className={`scope-radio-card ${scope === "running" ? "active" : ""}`}>
                  <input
                    type="radio"
                    name="scan_scope"
                    checked={scope === "running"}
                    onChange={() => setScope("running")}
                  />
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 13 }}>
                      Đang chạy ({runningProfiles.length} profile)
                    </div>
                    <div className="dim">Quét cực nhanh trên các phiên đang mở sẵn</div>
                  </div>
                </label>
              )}

              <label className={`scope-radio-card ${scope === "all" ? "active" : ""}`}>
                <input
                  type="radio"
                  name="scan_scope"
                  checked={scope === "all"}
                  onChange={() => setScope("all")}
                />
                <div>
                  <div style={{ fontWeight: 700, fontSize: 13 }}>
                    Tất cả hiện có ({profiles.length} profile)
                  </div>
                  <div className="dim">Tự động mở session và quét toàn bộ danh sách</div>
                </div>
              </label>

              <label className={`scope-radio-card ${scope === "custom" ? "active" : ""}`}>
                <input
                  type="radio"
                  name="scan_scope"
                  checked={scope === "custom"}
                  onChange={() => setScope("custom")}
                />
                <div>
                  <div style={{ fontWeight: 700, fontSize: 13 }}>
                    Chọn từng profile ({pickedIds.length} đã chọn)
                  </div>
                  <div className="dim">Tự tích chọn đúng các profile vừa đăng nhập</div>
                </div>
              </label>
            </div>
          </div>

          {scope === "custom" && (
            <div className="scan-custom-picker">
              <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
                <input
                  className="input"
                  style={{ padding: "6px 10px", fontSize: 12.5 }}
                  placeholder="Tìm nhanh tên profile..."
                  value={profQuery}
                  onChange={(e) => setProfQuery(e.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    setPickedIds(
                      pickedIds.length === filteredCustomProfiles.length
                        ? []
                        : filteredCustomProfiles.map((p) => p.id)
                    )
                  }
                >
                  {pickedIds.length === filteredCustomProfiles.length ? "Bỏ chọn hết" : "Chọn hết"}
                </button>
              </div>
              <div className="scan-custom-list">
                {filteredCustomProfiles.map((p) => (
                  <label key={p.id} className="scan-prof-item">
                    <input
                      type="checkbox"
                      checked={pickedIds.includes(p.id)}
                      onChange={() => toggleProfileId(p.id)}
                    />
                    <span style={{ fontWeight: 600, flex: 1 }}>{p.name}</span>
                    <span className={`status-badge ${p.is_running ? "status-completed" : ""}`}>
                      {p.is_running ? "Đang chạy" : "Đã tắt"}
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="two-col">
            <div>
              <span className="field-label">Nền tảng cần quét</span>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {scannerList.map((plat) => {
                  const checked = selectedPlats.includes(plat);
                  return (
                    <label
                      key={plat}
                      className={`plat-check-pill ${checked ? "active" : ""}`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePlat(plat)}
                      />
                      <span>{platformLabels[plat] || plat.toUpperCase()}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="field-label" htmlFor="scan-concurrency">
                <span>Số luồng song song (1–8)</span>
              </label>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                {[1, 2, 4, 6].map((n) => (
                  <button
                    key={n}
                    type="button"
                    className={`btn btn-sm ${concurrency === n ? "btn-primary" : ""}`}
                    onClick={() => setConcurrency(n)}
                  >
                    {n}
                  </button>
                ))}
                <input
                  id="scan-concurrency"
                  type="number"
                  min={1}
                  max={8}
                  className="input"
                  style={{ width: 68, padding: "5px 8px", textAlign: "center" }}
                  value={concurrency}
                  onChange={(e) =>
                    setConcurrency(Math.min(8, Math.max(1, Number(e.target.value) || 2)))
                  }
                />
              </div>
            </div>
          </div>

          <div className="env-hint-banner">
            <Globe size={14} style={{ flexShrink: 0, color: "var(--accent)" }} />
            <span>
              Chế độ trình duyệt theo <code>.env</code>:{" "}
              <strong>
                {browserHeadless
                  ? "BROWSER_HEADLESS=true (Tự quét ngầm không hiện cửa sổ)"
                  : "BROWSER_HEADLESS=false (Hiển thị cửa sổ trình duyệt)"}
              </strong>
            </span>
          </div>

          {error && <div className="alert-error">{error}</div>}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose} disabled={submitting}>
            Hủy
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={submitting || profiles.length === 0 || selectedPlats.length === 0}
          >
            {submitting ? <Loader2 size={15} className="spin" /> : <Search size={15} />}
            {submitting ? "Đang khởi chạy..." : "Bắt Đầu Quét Đa Luồng"}
          </button>
        </div>
      </form>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 4. Donut Browser Local API Configuration Modal
// ---------------------------------------------------------------------------

interface DonutSettingsModalProps {
  open: boolean;
  settings: AccountSettingsDTO | null;
  onClose: () => void;
  onSave: (payload: {
    donut_api_host: string;
    donut_api_key?: string;
    clear_donut_api_key?: boolean;
  }) => Promise<{ online: boolean; error: string; count: number }>;
}

export function DonutSettingsModal({
  open,
  settings,
  onClose,
  onSave,
}: DonutSettingsModalProps) {
  const [host, setHost] = useState("http://127.0.0.1:10108");
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (open && settings) {
      setHost(settings.donut_api_host || "http://127.0.0.1:10108");
      setApiKey("");
      setClearKey(false);
      setFeedback(null);
    }
  }, [open, settings]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      const res = await onSave({
        donut_api_host: host.trim() || "http://127.0.0.1:10108",
        donut_api_key: apiKey.trim() || undefined,
        clear_donut_api_key: clearKey,
      });
      if (res.online) {
        setFeedback({
          ok: true,
          text: `Kết nối thành công! Đã đọc được ${res.count} Donut profile.`,
        });
      } else {
        setFeedback({
          ok: false,
          text: `Đã lưu cấu hình nhưng chưa kết nối được Donut: ${res.error}`,
        });
      }
      setApiKey("");
      setClearKey(false);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Lỗi khi lưu cấu hình Donut API.",
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <NativeModal open={open} title="Cấu Hình Donut Browser Local API" onClose={onClose} maxWidth={490}>
      <form onSubmit={(e) => void handleSubmit(e)}>
        <div className="modal-body">
          <div className="muted">
            Mở ứng dụng <strong>Donut Browser → Integrations → Local API</strong> để lấy cổng kết nối và Bearer Token.
          </div>

          <div>
            <label className="field-label" htmlFor="donut-host-input">
              <span>Donut API Host</span>
            </label>
            <input
              id="donut-host-input"
              className="input"
              autoFocus
              placeholder="http://127.0.0.1:10108"
              value={host}
              onChange={(e) => setHost(e.target.value)}
            />
          </div>

          <div>
            <label className="field-label" htmlFor="donut-key-input">
              <span>Donut API Key (Bearer Token)</span>
              {settings?.has_donut_api_key && !clearKey && (
                <span style={{ color: "var(--success)", fontSize: 11.5 }}>
                  Đang lưu: {settings.donut_api_key_masked}
                </span>
              )}
            </label>
            <input
              id="donut-key-input"
              type="password"
              className="input"
              disabled={clearKey}
              placeholder={
                settings?.has_donut_api_key
                  ? "Để trống nếu giữ nguyên token hiện tại, hoặc dán token mới..."
                  : "Dán Bearer Token từ Donut Browser..."
              }
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
            />
            {settings?.has_donut_api_key && (
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  marginTop: 6,
                  fontSize: 12,
                  cursor: "pointer",
                  color: "var(--text-muted)",
                }}
              >
                <input
                  type="checkbox"
                  checked={clearKey}
                  onChange={(e) => setClearKey(e.target.checked)}
                />
                Xóa API Key đã lưu
              </label>
            )}
          </div>

          {feedback && (
            <div className={feedback.ok ? "alert-success" : "alert-error"}>{feedback.text}</div>
          )}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Đóng
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Loader2 size={15} className="spin" /> : <KeyRound size={15} />}
            {saving ? "Đang kiểm tra..." : "Lưu & Kiểm Tra Kết Nối"}
          </button>
        </div>
      </form>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 5. Safe Delete Profile Confirmation Modal
// ---------------------------------------------------------------------------

interface ConfirmDeleteProfileModalProps {
  profile: BrowserProfileDTO | null;
  linkedChannelCount: number;
  onClose: () => void;
  onConfirm: (profile: BrowserProfileDTO, deleteLinkedChannels: boolean) => Promise<void>;
}

export function ConfirmDeleteProfileModal({
  profile,
  linkedChannelCount,
  onClose,
  onConfirm,
}: ConfirmDeleteProfileModalProps) {
  const [deleteLinked, setDeleteLinked] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (profile) {
      setDeleteLinked(linkedChannelCount > 0);
      setError("");
    }
  }, [profile, linkedChannelCount]);

  if (!profile) return null;

  const handleConfirm = async () => {
    setDeleting(true);
    setError("");
    try {
      await onConfirm(profile, deleteLinked && linkedChannelCount > 0);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể xóa profile.");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <NativeModal
      open={Boolean(profile)}
      title="Xác Nhận Xóa Browser Profile"
      onClose={onClose}
      maxWidth={460}
      lightDismiss={false}
    >
      <div className="modal-body">
        <div
          style={{
            display: "flex",
            gap: 12,
            padding: 12,
            borderRadius: 10,
            background: "var(--danger-soft)",
            border: "1px solid var(--danger)",
            color: "var(--text)",
          }}
        >
          <ShieldAlert size={20} style={{ color: "var(--danger)", flexShrink: 0, marginTop: 2 }} />
          <div style={{ fontSize: 13 }}>
            Bạn sắp xóa vĩnh viễn profile <strong>{profile.name}</strong>. Toàn bộ dữ liệu trình duyệt cục bộ và phiên cookie đăng nhập bên trong profile này sẽ bị xóa không thể khôi phục.
          </div>
        </div>

        {linkedChannelCount > 0 && (
          <label
            style={{
              display: "flex",
              alignItems: "center",
              gap: 9,
              padding: "10px 12px",
              borderRadius: 9,
              background: "var(--bg-input)",
              border: "1px solid var(--border)",
              fontSize: 13,
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={deleteLinked}
              onChange={(e) => setDeleteLinked(e.target.checked)}
            />
            <span>
              Gỡ luôn <strong>{linkedChannelCount} kênh MXH</strong> đang gắn với profile này khỏi danh sách Kênh
            </span>
          </label>
        )}

        {error && <div className="alert-error">{error}</div>}
      </div>

      <div className="modal-footer">
        <button type="button" className="btn" autoFocus onClick={onClose} disabled={deleting}>
          Hủy (Giữ lại)
        </button>
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => void handleConfirm()}
          disabled={deleting}
        >
          {deleting ? <Loader2 size={15} className="spin" /> : <Trash2 size={15} />}
          {deleting ? "Đang xóa..." : "Xóa Vĩnh Viễn"}
        </button>
      </div>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 6. Donut HTTP 402 Free Plan Guidance Modal
// ---------------------------------------------------------------------------

interface DonutPlanNoticeModalProps {
  profileName: string;
  detail: string;
  onClose: () => void;
  onRefresh: () => void;
}

export function DonutPlanNoticeModal({
  profileName,
  detail,
  onClose,
  onRefresh,
}: DonutPlanNoticeModalProps) {
  return (
    <NativeModal
      open={Boolean(profileName)}
      title="Cần Bật Thủ Công Trên Donut Browser (HTTP 402)"
      onClose={onClose}
      maxWidth={480}
    >
      <div className="modal-body">
        <div
          style={{
            display: "flex",
            gap: 10,
            padding: 12,
            borderRadius: 10,
            background: "var(--warning-soft)",
            border: "1px solid var(--warning)",
            fontSize: 13,
          }}
        >
          <AlertTriangle size={18} style={{ color: "var(--warning)", flexShrink: 0, marginTop: 2 }} />
          <div>
            Không thể tự động bật/tắt profile <strong>{profileName}</strong> qua Local API.
            <div className="muted" style={{ marginTop: 4 }}>
              {detail}
            </div>
          </div>
        </div>

        <div style={{ fontSize: 13, lineHeight: 1.6 }}>
          <strong>Cách dùng bình thường trên gói Donut Free:</strong>
          <ol style={{ margin: "6px 0 0", paddingLeft: 20 }}>
            <li>Mở ứng dụng <strong>Donut Browser</strong> trên máy và bấm <strong>Start</strong> vào profile <strong>{profileName}</strong>.</li>
            <li>Quay lại trang Web này bấm <strong>Làm mới</strong> — hệ thống sẽ tự bắt cổng CDP của profile đang chạy để Quét Kênh &amp; Đăng Bài bình thường!</li>
          </ol>
        </div>
      </div>

      <div className="modal-footer">
        <button type="button" className="btn" onClick={onClose}>
          Đóng
        </button>
        <button
          type="button"
          className="btn btn-primary"
          autoFocus
          onClick={() => {
            onRefresh();
            onClose();
          }}
        >
          Đã bật trên Donut · Làm mới ngay
        </button>
      </div>
    </NativeModal>
  );
}

// ---------------------------------------------------------------------------
// 7. Channel Settings Modal (Reuses NativeModal shell & shared HashtagInput)
// ---------------------------------------------------------------------------

interface ChannelSettingsModalProps {
  channel: SocialChannel | null;
  profileName?: string;
  onClose: () => void;
  onSave: (uid: string, payload: UpdateChannelPayload) => Promise<void>;
}

export function ChannelSettingsModal({
  channel,
  profileName,
  onClose,
  onSave,
}: ChannelSettingsModalProps) {
  const [displayName, setDisplayName] = useState("");
  const [handle, setHandle] = useState("");
  const [customHashtags, setCustomHashtags] = useState<string[]>([]);
  const [postingSchedule, setPostingSchedule] = useState<string[]>([]);
  const [topicDescription, setTopicDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (channel) {
      setDisplayName(channel.display_name || "");
      setHandle(channel.handle || "");
      const extraTags = Array.isArray(channel.custom_hashtags)
        ? channel.custom_hashtags
        : Array.isArray(channel.extra?.custom_hashtags)
          ? (channel.extra?.custom_hashtags as string[])
          : [];
      const extraSched = Array.isArray(channel.posting_schedule)
        ? channel.posting_schedule
        : Array.isArray(channel.extra?.posting_schedule)
          ? (channel.extra?.posting_schedule as string[])
          : [];
      const extraTopic =
        typeof channel.topic_description === "string"
          ? channel.topic_description
          : typeof channel.extra?.topic_description === "string"
            ? (channel.extra?.topic_description as string)
            : "";
      setCustomHashtags(extraTags);
      setPostingSchedule(extraSched);
      setTopicDescription(extraTopic);
      setError("");
    }
  }, [channel]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!channel) return;
    if (!displayName.trim()) {
      setError("Tên kênh không được để trống.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave(channel.uid, {
        display_name: displayName.trim(),
        handle: handle.trim(),
        custom_hashtags: customHashtags,
        posting_schedule: postingSchedule,
        topic_description: topicDescription.trim(),
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể lưu cài đặt kênh.");
    } finally {
      setSaving(false);
    }
  };

  const followersText =
    typeof channel?.extra?.followers === "string" && channel.extra.followers
      ? channel.extra.followers
      : typeof channel?.extra?.subscribers === "string" && channel.extra.subscribers
        ? channel.extra.subscribers
        : "";

  return (
    <NativeModal
      open={Boolean(channel)}
      title="Cài đặt Kênh Mạng Xã Hội"
      onClose={onClose}
      maxWidth={540}
    >
      {channel && (
        <form onSubmit={(e) => void handleSubmit(e)}>
          <div className="modal-body">
            {/* Read-only channel summary card */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "10px 12px",
                borderRadius: 10,
                background: "var(--bg-soft, rgba(148, 163, 184, 0.08))",
                border: "1px solid var(--border)",
              }}
            >
              <ChannelAvatar
                name={channel.display_name}
                avatarUrl={channel.avatar_url}
                size={40}
              />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <span className={`platform-tag platform-${channel.platform}`}>
                    {channel.platform_label}
                  </span>
                  <span style={{ fontWeight: 700, fontSize: 13.5 }}>{channel.display_name}</span>
                  {followersText && <span className="stat-pill">{followersText}</span>}
                </div>
                <div
                  className="dim"
                  style={{
                    marginTop: 4,
                    fontSize: 11.5,
                    fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                    display: "flex",
                    flexWrap: "wrap",
                    gap: "4px 12px",
                  }}
                >
                  <span>ID: {channel.account_id}</span>
                  <span>
                    Profile: {profileName || channel.profile_id} [{channel.provider_id}]
                  </span>
                  <span>Trạng thái: {channel.status || "active"}</span>
                </div>
              </div>
            </div>

            <div className="two-col">
              <div>
                <label className="field-label" htmlFor="ch-setting-name">
                  <span>Tên hiển thị *</span>
                </label>
                <input
                  id="ch-setting-name"
                  className="input"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="ch-setting-handle">
                  <span>Handle</span>
                </label>
                <input
                  id="ch-setting-handle"
                  className="input"
                  placeholder="@handle"
                  value={handle}
                  onChange={(e) => setHandle(e.target.value)}
                />
              </div>
            </div>

            <div>
              <label className="field-label" htmlFor="ch-setting-hashtags">
                <span>Hashtag tùy chỉnh của kênh</span>
                <span className="dim">Chip xanh lá · Enter hoặc dấu phẩy để thêm</span>
              </label>
              <HashtagInput
                id="ch-setting-hashtags"
                tags={customHashtags}
                onChange={setCustomHashtags}
                variant="green"
                placeholder="tamsu, podcast, kenh_rieng..."
              />
            </div>

            <div>
              <label className="field-label" htmlFor="ch-setting-schedule">
                <span>Danh sách lịch đăng (giờ trong ngày)</span>
                <span className="dim">VD: 2, 3, 18:30</span>
              </label>
              <ScheduleTimesInput
                id="ch-setting-schedule"
                times={postingSchedule}
                onChange={setPostingSchedule}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="ch-setting-topic">
                <span>Chủ đề nội dung của kênh</span>
              </label>
              <textarea
                id="ch-setting-topic"
                className="textarea"
                rows={3}
                placeholder="Mô tả kênh này chuyên đăng nội dung về những chủ đề nào (VD: tâm sự tình cảm, góc nhìn công sở, chia sẻ tài chính cá nhân...)"
                value={topicDescription}
                onChange={(e) => setTopicDescription(e.target.value)}
              />
            </div>

            {error && <div className="alert-error">{error}</div>}
          </div>

          <div className="modal-footer">
            <button type="button" className="btn" onClick={onClose} disabled={saving}>
              Hủy
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={saving || !displayName.trim()}
            >
              {saving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
              {saving ? "Đang lưu..." : "Lưu cài đặt"}
            </button>
          </div>
        </form>
      )}
    </NativeModal>
  );
}
