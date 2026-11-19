import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Copy,
  ExternalLink,
  FilterX,
  Globe,
  KeyRound,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Square,
  Terminal,
  Trash2,
  Users,
  X,
} from "lucide-react";
import {
  ApiRequestError,
  bulkDeleteChannels,
  clearChannelQuota,
  clearChannelWarning,
  createBrowserProfile,
  createManualChannel,
  deleteBrowserProfile,
  deleteChannel,
  fetchAccountSettings,
  fetchProfiles,
  fetchScanState,
  killBrowserProfile,
  openThreadsLoginSession,
  startBrowserProfile,
  startChannelScan,
  updateAccountSettings,
  updateBrowserProfile,
  updateChannelSettings,
} from "../api/client";
import type {
  AccountSettingsDTO,
  BrowserProfileDTO,
  CreateProfilePayload,
  ManualChannelPayload,
  ProfileNameRef,
  ProfilesSnapshotDTO,
  ScanStateDTO,
  SocialChannel,
  StartScanPayload,
  UpdateChannelPayload,
  UpdateProfilePayload,
} from "../types/api";
import {
  ChannelSettingsModal,
  ConfirmDeleteProfileModal,
  CreateProfileModal,
  DonutPlanNoticeModal,
  DonutSettingsModal,
  ManualChannelModal,
  ScanChannelsModal,
} from "./AccountModals";
import { ChannelAvatar } from "./ChannelAvatar";

interface AccountsPageProps {
  channels: SocialChannel[];
  loadingChannels: boolean;
  externalScanState: ScanStateDTO | null;
  externalProfilesSnapshot: ProfilesSnapshotDTO | null;
  onRefreshChannels: () => void;
  onChannelsMutated: () => void;
  onJumpToPublish: (channelUids: string[]) => void;
}

type ChannelSortKey = "platform" | "name" | "profile" | "scanned_at";
type ProfileSortKey = "name" | "status" | "channels" | "last_launch";
type SortDir = "ascending" | "descending";

const PROFILES_EXPANDED_KEY = "ts_web_profiles_panel_expanded_v1";
const viCollator = new Intl.Collator("vi", { numeric: true, sensitivity: "base" });

const QUICK_OPEN_TARGETS = [
  { label: "Mở YouTube Studio", url: "https://studio.youtube.com" },
  { label: "Mở TikTok Studio", url: "https://www.tiktok.com/tiktokstudio/upload" },
  { label: "Mở Đăng nhập Threads", url: "https://www.threads.com/login" },
];

function formatEpoch(epoch: number | null): string {
  if (!epoch) return "Chưa mở";
  try {
    const dt = new Date(epoch * 1000);
    const dd = String(dt.getDate()).padStart(2, "0");
    const mm = String(dt.getMonth() + 1).padStart(2, "0");
    const hh = String(dt.getHours()).padStart(2, "0");
    const min = String(dt.getMinutes()).padStart(2, "0");
    return `${dd}/${mm} ${hh}:${min}`;
  } catch {
    return "—";
  }
}

function formatIsoShort(iso: string): string {
  if (!iso) return "—";
  return iso.replace("T", " ").slice(0, 16);
}

function getChannelSubtext(ch: SocialChannel): { metrics: string; url: string } {
  const extra = ch.extra || {};
  if (ch.platform === "youtube") {
    const subs = typeof extra.subscribers === "string" ? extra.subscribers.trim() : "";
    const url = typeof extra.channel_url === "string" ? extra.channel_url.trim() : "";
    return { metrics: subs, url };
  }
  if (ch.platform === "tiktok") {
    const flw = typeof extra.followers_count === "string" ? extra.followers_count.trim() : "";
    const likes = typeof extra.likes_count === "string" ? extra.likes_count.trim() : "";
    const parts: string[] = [];
    if (flw) parts.push(`${flw} followers`);
    if (likes) parts.push(`${likes} likes`);
    const url = typeof extra.profile_url === "string" ? extra.profile_url.trim() : "";
    return { metrics: parts.join(" · "), url };
  }
  return { metrics: "", url: "" };
}

function platformTagClass(platform: string): string {
  if (platform === "youtube") return "platform-youtube";
  if (platform === "tiktok") return "platform-tiktok";
  if (platform === "facebook") return "platform-facebook";
  if (platform === "instagram") return "platform-instagram";
  return "platform-other";
}

export function AccountsPage({
  channels,
  loadingChannels,
  externalScanState,
  externalProfilesSnapshot,
  onRefreshChannels,
  onChannelsMutated,
  onJumpToPublish,
}: AccountsPageProps) {
  const chCaptionId = useId();
  const prCaptionId = useId();
  const channelsSectionRef = useRef<HTMLElement | null>(null);

  const [settings, setSettings] = useState<AccountSettingsDTO | null>(null);
  const [profilesSnap, setProfilesSnap] = useState<ProfilesSnapshotDTO | null>(null);
  const [loadingProfiles, setLoadingProfiles] = useState(false);

  const [scanState, setScanState] = useState<ScanStateDTO | null>(null);
  const [scanDismissedAt, setScanDismissedAt] = useState<string>("");
  const [showScanLogs, setShowScanLogs] = useState(false);

  // Filters, sorting, bulk selection
  const [platformFilter, setPlatformFilter] = useState<string>("all");
  const [profileFilter, setProfileFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedChannelUids, setSelectedChannelUids] = useState<string[]>([]);

  const [chSort, setChSort] = useState<{ key: ChannelSortKey; dir: SortDir }>({
    key: "platform",
    dir: "ascending",
  });
  const [prSort, setPrSort] = useState<{ key: ProfileSortKey; dir: SortDir }>({
    key: "name",
    dir: "ascending",
  });
  const [sortStatusText, setSortStatusText] = useState("");

  // Collapsible bottom panel
  const [profilesExpanded, setProfilesExpanded] = useState<boolean>(() => {
    const saved = localStorage.getItem(PROFILES_EXPANDED_KEY);
    return saved === null ? true : saved === "1";
  });

  // Per-row / action states
  const [rowBusy, setRowBusy] = useState<Record<string, "starting" | "killing">>({});
  const [threadsBusy, setThreadsBusy] = useState(false);
  const [copiedToken, setCopiedToken] = useState<string>("");
  const [toastMsg, setToastMsg] = useState<{ kind: "success" | "info" | "error"; text: string } | null>(
    null
  );

  // Quick-launch split menu (fixed-positioned so table overflow never clips it)
  const [openQuickMenu, setOpenQuickMenu] = useState<{
    profile: BrowserProfileDTO;
    top: number;
    left: number;
  } | null>(null);

  // Modals
  const [showCreateProfile, setShowCreateProfile] = useState(false);
  const [showManualChannel, setShowManualChannel] = useState(false);
  const [showScanModal, setShowScanModal] = useState(false);
  const [showDonutConfig, setShowDonutConfig] = useState(false);
  const [deletingProfile, setDeletingProfile] = useState<BrowserProfileDTO | null>(null);
  const [editingProfile, setEditingProfile] = useState<BrowserProfileDTO | null>(null);
  const [editingChannel, setEditingChannel] = useState<SocialChannel | null>(null);
  const [donut402Notice, setDonut402Notice] = useState<{ name: string; detail: string } | null>(
    null
  );

  const showToast = useCallback((kind: "success" | "info" | "error", text: string) => {
    setToastMsg({ kind, text });
    setTimeout(() => {
      setToastMsg((prev) => (prev?.text === text ? null : prev));
    }, 5500);
  }, []);

  const loadAccountData = useCallback(async (providerOverride?: string) => {
    setLoadingProfiles(true);
    try {
      const cfg = await fetchAccountSettings();
      setSettings(cfg);
      const snap = await fetchProfiles(providerOverride || cfg.browser_provider);
      setProfilesSnap(snap);
      const sState = await fetchScanState();
      setScanState(sState);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể tải dữ liệu Profile.");
    } finally {
      setLoadingProfiles(false);
    }
  }, [showToast]);

  useEffect(() => {
    void loadAccountData();
  }, [loadAccountData]);

  // Sync live SSE snapshots pushed from App.tsx
  useEffect(() => {
    if (externalScanState) {
      setScanState(externalScanState);
    }
  }, [externalScanState]);

  useEffect(() => {
    if (
      externalProfilesSnapshot &&
      (!settings || externalProfilesSnapshot.provider_id === settings.browser_provider)
    ) {
      setProfilesSnap(externalProfilesSnapshot);
    }
  }, [externalProfilesSnapshot, settings]);

  // Auto-expand profiles panel when user has 0 channels so onboarding is effortless
  useEffect(() => {
    if (channels.length === 0 && !profilesExpanded) {
      setProfilesExpanded(true);
    }
  }, [channels.length, profilesExpanded]);

  // Close quick-open split menu on outside click, scroll, or Esc
  useEffect(() => {
    if (!openQuickMenu) return;
    const close = () => setOpenQuickMenu(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("click", close);
    window.addEventListener("scroll", close, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("keydown", onKey);
    };
  }, [openQuickMenu]);

  // Clean up selected UIDs if channels are removed
  useEffect(() => {
    const existing = new Set(channels.map((c) => c.uid));
    setSelectedChannelUids((prev) => prev.filter((u) => existing.has(u)));
  }, [channels]);

  const toggleProfilesPanel = () => {
    setProfilesExpanded((prev) => {
      const next = !prev;
      localStorage.setItem(PROFILES_EXPANDED_KEY, next ? "1" : "0");
      return next;
    });
  };

  const copyText = async (key: string, value: string) => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopiedToken(key);
      setTimeout(() => setCopiedToken((c) => (c === key ? "" : c)), 1600);
    } catch {
      // Ignore clipboard permission restrictions
    }
  };

  // Build cross-provider profile lookup map
  const profileLookup = useMemo(() => {
    const map = new Map<string, ProfileNameRef>();
    if (profilesSnap?.all_profile_names) {
      for (const [key, ref] of Object.entries(profilesSnap.all_profile_names)) {
        map.set(key, ref);
        map.set(ref.id, ref);
      }
    }
    for (const p of profilesSnap?.profiles || []) {
      const ref: ProfileNameRef = {
        id: p.id,
        name: p.name,
        provider_id: p.provider_id,
        is_running: p.is_running,
      };
      map.set(`${p.provider_id}:${p.id}`, ref);
      map.set(p.id, ref);
    }
    return map;
  }, [profilesSnap]);

  const resolveChannelProfileLabel = useCallback(
    (ch: SocialChannel): { name: string; provider: string; isRunning: boolean | null } => {
      const ref =
        profileLookup.get(`${ch.provider_id}:${ch.profile_id}`) ||
        profileLookup.get(ch.profile_id);
      if (ref) {
        return { name: ref.name, provider: ref.provider_id, isRunning: ref.is_running };
      }
      return {
        name: ch.profile_id || "—",
        provider: ch.provider_id || "camoufox",
        isRunning: null,
      };
    },
    [profileLookup]
  );

  // Map profile_id -> linked channels count by platform
  const channelsByProfile = useMemo(() => {
    const grouped = new Map<string, SocialChannel[]>();
    for (const ch of channels) {
      const key = `${ch.provider_id || "camoufox"}:${ch.profile_id}`;
      const arr = grouped.get(key) || [];
      arr.push(ch);
      grouped.set(key, arr);
    }
    return grouped;
  }, [channels]);

  // Platform counts & Profile filter options
  const platformCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const ch of channels) {
      counts.set(ch.platform, (counts.get(ch.platform) || 0) + 1);
    }
    return Array.from(counts.entries());
  }, [channels]);

  const distinctChannelProfiles = useMemo(() => {
    const seen = new Map<string, { key: string; label: string; count: number }>();
    for (const ch of channels) {
      const key = `${ch.provider_id || "camoufox"}:${ch.profile_id}`;
      const info = resolveChannelProfileLabel(ch);
      const cur = seen.get(key);
      if (cur) {
        cur.count += 1;
      } else {
        seen.set(key, {
          key,
          label: `${info.name} [${info.provider}]`,
          count: 1,
        });
      }
    }
    return Array.from(seen.values()).sort((a, b) => viCollator.compare(a.label, b.label));
  }, [channels, resolveChannelProfileLabel]);

  // Filtered & sorted channels
  const filteredAndSortedChannels = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = channels.filter((ch) => {
      if (platformFilter !== "all" && ch.platform !== platformFilter) return false;
      if (profileFilter !== "all") {
        const key = `${ch.provider_id || "camoufox"}:${ch.profile_id}`;
        if (key !== profileFilter) return false;
      }
      if (q) {
        const matchName = ch.display_name.toLowerCase().includes(q);
        const matchHandle = (ch.handle || "").toLowerCase().includes(q);
        const matchId = ch.account_id.toLowerCase().includes(q);
        if (!matchName && !matchHandle && !matchId) return false;
      }
      return true;
    });

    const factor = chSort.dir === "ascending" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      if (chSort.key === "platform") {
        const cmp = viCollator.compare(a.platform_label, b.platform_label);
        return cmp !== 0 ? factor * cmp : viCollator.compare(a.display_name, b.display_name);
      }
      if (chSort.key === "name") {
        return factor * viCollator.compare(a.display_name, b.display_name);
      }
      if (chSort.key === "profile") {
        const pa = resolveChannelProfileLabel(a).name;
        const pb = resolveChannelProfileLabel(b).name;
        return factor * viCollator.compare(pa, pb);
      }
      return factor * viCollator.compare(a.last_scanned_at || "", b.last_scanned_at || "");
    });
  }, [channels, platformFilter, profileFilter, searchQuery, chSort, resolveChannelProfileLabel]);

  // Sorted profiles
  const sortedProfiles = useMemo(() => {
    const list = profilesSnap?.profiles || [];
    const factor = prSort.dir === "ascending" ? 1 : -1;
    return [...list].sort((a, b) => {
      if (prSort.key === "name") {
        return factor * viCollator.compare(a.name, b.name);
      }
      if (prSort.key === "status") {
        const sa = a.is_running ? 1 : 0;
        const sb = b.is_running ? 1 : 0;
        return sa !== sb ? factor * (sb - sa) : viCollator.compare(a.name, b.name);
      }
      if (prSort.key === "channels") {
        const ca = (channelsByProfile.get(`${a.provider_id}:${a.id}`) || []).length;
        const cb = (channelsByProfile.get(`${b.provider_id}:${b.id}`) || []).length;
        return ca !== cb ? factor * (ca - cb) : viCollator.compare(a.name, b.name);
      }
      return factor * ((a.last_launch || 0) - (b.last_launch || 0));
    });
  }, [profilesSnap?.profiles, prSort, channelsByProfile]);

  const toggleChannelSort = (key: ChannelSortKey, label: string) => {
    setChSort((prev) => {
      const nextDir: SortDir =
        prev.key === key && prev.dir === "ascending" ? "descending" : "ascending";
      setSortStatusText(
        `Đã sắp xếp bảng Kênh theo ${label}, ${nextDir === "ascending" ? "tăng dần" : "giảm dần"}`
      );
      return { key, dir: nextDir };
    });
  };

  const toggleProfileSort = (key: ProfileSortKey, label: string) => {
    setPrSort((prev) => {
      const nextDir: SortDir =
        prev.key === key && prev.dir === "ascending" ? "descending" : "ascending";
      setSortStatusText(
        `Đã sắp xếp bảng Profile theo ${label}, ${nextDir === "ascending" ? "tăng dần" : "giảm dần"}`
      );
      return { key, dir: nextDir };
    });
  };

  // Handlers
  const handleSwitchProvider = async (nextProviderId: string) => {
    if (!settings || nextProviderId === settings.browser_provider) return;
    setLoadingProfiles(true);
    try {
      const res = await updateAccountSettings({ browser_provider: nextProviderId });
      setSettings(res.settings);
      setProfilesSnap(res.profiles_snapshot);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể chuyển Browser Engine.");
    } finally {
      setLoadingProfiles(false);
    }
  };

  const handleSaveDonutConfig = async (payload: {
    donut_api_host: string;
    donut_api_key?: string;
    clear_donut_api_key?: boolean;
  }) => {
    const res = await updateAccountSettings({
      browser_provider: "donut",
      ...payload,
    });
    setSettings(res.settings);
    setProfilesSnap(res.profiles_snapshot);
    return {
      online: res.profiles_snapshot.online,
      error: res.profiles_snapshot.error,
      count: res.profiles_snapshot.profiles.length,
    };
  };

  const handleCreateProfile = async (payload: CreateProfilePayload) => {
    const created = await createBrowserProfile({
      ...payload,
      provider_id: activeProviderId,
    });
    showToast("success", `Đã tạo profile Camoufox '${created.name}'.`);
    const snap = await fetchProfiles(activeProviderId);
    setProfilesSnap(snap);
  };

  const handleUpdateProfile = async (profileId: string, payload: UpdateProfilePayload) => {
    const updated = await updateBrowserProfile(profileId, {
      ...payload,
      provider_id: activeProviderId,
    });
    showToast("success", `Đã cập nhật profile Camoufox '${updated.name}'.`);
    const snap = await fetchProfiles(activeProviderId);
    setProfilesSnap(snap);
  };

  const handleUpdateChannelSettings = async (uid: string, payload: UpdateChannelPayload) => {
    const updated = await updateChannelSettings(uid, payload);
    showToast("success", `Đã lưu cài đặt kênh '${updated.display_name}'.`);
    onRefreshChannels();
  };

  const handleStartProfile = async (
    profile: BrowserProfileDTO,
    openUrl?: string,
    options?: { headless?: boolean }
  ) => {
    setRowBusy((prev) => ({ ...prev, [profile.id]: "starting" }));
    try {
      const res = await startBrowserProfile(profile.id, {
        provider_id: profile.provider_id,
        open_url: openUrl,
        ...(typeof options?.headless === "boolean" ? { headless: options.headless } : {}),
      });
      const modeNote = res.browser_headless ? "chế độ ẩn (.env)" : "cửa sổ hiển thị";
      showToast(
        "success",
        res.restarted_headed
          ? openUrl
            ? `Đã khởi động lại '${profile.name}' sang chế độ hiển thị tại ${new URL(openUrl).hostname}.`
            : `Đã khởi động lại '${profile.name}' sang chế độ hiển thị.`
          : openUrl
            ? `Đã mở '${profile.name}' (${modeNote}) tại ${new URL(openUrl).hostname}.`
            : `Đã bật profile '${profile.name}' (${modeNote}).`
      );
      const snap = await fetchProfiles(activeProviderId);
      setProfilesSnap(snap);
    } catch (err) {
      if (err instanceof ApiRequestError && err.errorCode === "donut_plan_required") {
        setDonut402Notice({ name: profile.name, detail: err.message });
      } else {
        showToast("error", err instanceof Error ? err.message : "Không thể bật profile.");
      }
    } finally {
      setRowBusy((prev) => {
        const next = { ...prev };
        delete next[profile.id];
        return next;
      });
    }
  };

  const handleKillProfile = async (profile: BrowserProfileDTO) => {
    setRowBusy((prev) => ({ ...prev, [profile.id]: "killing" }));
    try {
      await killBrowserProfile(profile.id, profile.provider_id);
      showToast("info", `Đã tắt profile '${profile.name}'.`);
      const snap = await fetchProfiles(activeProviderId);
      setProfilesSnap(snap);
    } catch (err) {
      if (err instanceof ApiRequestError && err.errorCode === "donut_plan_required") {
        setDonut402Notice({ name: profile.name, detail: err.message });
      } else {
        showToast("error", err instanceof Error ? err.message : "Không thể tắt profile.");
      }
    } finally {
      setRowBusy((prev) => {
        const next = { ...prev };
        delete next[profile.id];
        return next;
      });
    }
  };

  const handleConfirmDeleteProfile = async (
    profile: BrowserProfileDTO,
    deleteLinkedChannels: boolean
  ) => {
    const res = await deleteBrowserProfile(profile.id, {
      provider_id: profile.provider_id,
      delete_channels: deleteLinkedChannels,
    });
    showToast(
      "info",
      res.removed_channels > 0
        ? `Đã xóa profile '${profile.name}' và gỡ ${res.removed_channels} kênh liên kết.`
        : `Đã xóa profile '${profile.name}'.`
    );
    const snap = await fetchProfiles(activeProviderId);
    setProfilesSnap(snap);
    if (res.removed_channels > 0) {
      onChannelsMutated();
    }
  };

  const handleThreadsLogin = async () => {
    setThreadsBusy(true);
    try {
      const res = await openThreadsLoginSession();
      showToast("success", res.message);
      if (activeProviderId === "camoufox") {
        const snap = await fetchProfiles("camoufox");
        setProfilesSnap(snap);
      }
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể mở phiên Threads.");
    } finally {
      setThreadsBusy(false);
    }
  };

  const handleSaveManualChannel = async (payload: ManualChannelPayload) => {
    const created = await createManualChannel(payload);
    showToast("success", `Đã lưu kênh '${created.display_name}' (${created.platform_label}).`);
    onChannelsMutated();
  };

  const handleDeleteOneChannel = async (ch: SocialChannel) => {
    try {
      await deleteChannel(ch.uid);
      showToast("info", `Đã xóa kênh '${ch.display_name}'.`);
      onChannelsMutated();
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể xóa kênh.");
    }
  };

  const handleBulkDeleteSelected = async () => {
    if (selectedChannelUids.length === 0) return;
    try {
      const count = await bulkDeleteChannels(selectedChannelUids);
      setSelectedChannelUids([]);
      showToast("info", `Đã xóa ${count} kênh khỏi danh sách.`);
      onChannelsMutated();
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể xóa hàng loạt.");
    }
  };

  const handleClearQuota = async (ch: SocialChannel) => {
    try {
      await clearChannelQuota(ch.uid);
      showToast("success", `Đã gỡ giới hạn upload 24h cho '${ch.display_name}'.`);
      onChannelsMutated();
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể gỡ giới hạn.");
    }
  };

  const handleClearWarning = async (ch: SocialChannel, code: string, badge: string) => {
    try {
      await clearChannelWarning(ch.uid, code);
      showToast("success", `Đã gỡ cảnh báo '${badge}' cho '${ch.display_name}'.`);
      onChannelsMutated();
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể gỡ cảnh báo.");
    }
  };

  const handleStartScan = async (payload: StartScanPayload) => {
    setScanDismissedAt("");
    const state = await startChannelScan(payload);
    setScanState(state);
    showToast("info", `Đang quét ${state.total_profiles} profile...`);
  };

  const handleQuickScanOneProfile = async (prof: BrowserProfileDTO) => {
    const availScanners = settings?.scanners.length ? settings.scanners : ["youtube", "tiktok"];
    try {
      setScanDismissedAt("");
      const state = await startChannelScan({
        provider_id: prof.provider_id,
        profile_ids: [prof.id],
        platforms: availScanners,
        concurrency: 1,
      });
      setScanState(state);
      showToast("info", `Đang quét nhanh profile '${prof.name}'...`);
    } catch (err) {
      showToast("error", err instanceof Error ? err.message : "Không thể quét profile này.");
    }
  };

  const filterByProfileAndScroll = (providerId: string, profileId: string) => {
    setProfileFilter(`${providerId}:${profileId}`);
    setPlatformFilter("all");
    channelsSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // Derived metrics
  const activeProviderId = settings?.browser_provider || profilesSnap?.provider_id || "camoufox";
  const profiles = profilesSnap?.profiles || [];
  const runningProfilesCount = profiles.filter((p) => p.is_running).length;
  const supportedChannels = channels.filter((c) => c.supported);
  const quotaExhaustedCount = supportedChannels.filter((c) => c.quota_exhausted).length;
  const readyPublishCount = supportedChannels.length - quotaExhaustedCount;
  const ytCount = channels.filter((c) => c.platform === "youtube").length;
  const ttCount = channels.filter((c) => c.platform === "tiktok").length;

  const visibleUids = filteredAndSortedChannels.map((c) => c.uid);
  const allVisibleSelected =
    visibleUids.length > 0 && visibleUids.every((u) => selectedChannelUids.includes(u));
  const selectedPublishableUids = selectedChannelUids.filter((u) =>
    channels.some((c) => c.uid === u && c.supported)
  );

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedChannelUids((prev) => prev.filter((u) => !visibleUids.includes(u)));
    } else {
      setSelectedChannelUids((prev) => Array.from(new Set([...prev, ...visibleUids])));
    }
  };

  const toggleSelectOneChannel = (uid: string) => {
    setSelectedChannelUids((prev) =>
      prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]
    );
  };

  const showScanBanner =
    scanState &&
    (scanState.scanning ||
      (Boolean(scanState.finished_at) && scanState.finished_at !== scanDismissedAt));

  const renderSortIcon = (active: boolean, dir: SortDir) => {
    if (!active) return <ArrowUpDown size={12} className="th-sort-icon" aria-hidden="true" />;
    return dir === "ascending" ? (
      <ArrowUp size={12} className="th-sort-icon" aria-hidden="true" />
    ) : (
      <ArrowDown size={12} className="th-sort-icon" aria-hidden="true" />
    );
  };

  return (
    <div className="accounts-page">
      {/* Visually-hidden single polite region for sort announcements */}
      <div role="status" className="sr-only">
        {sortStatusText}
      </div>

      {/* Top KPI Summary Strip */}
      <div className="acct-kpi-grid">
        <div className="acct-kpi-card">
          <div className="acct-kpi-label">
            <Users size={14} style={{ color: "var(--accent)" }} />
            <span>Tổng Kênh MXH</span>
          </div>
          <div className="acct-kpi-value">{channels.length}</div>
          <div className="dim">
            {ytCount} YouTube · {ttCount} TikTok
            {channels.length - ytCount - ttCount > 0
              ? ` · ${channels.length - ytCount - ttCount} khác`
              : ""}
          </div>
        </div>

        <div className="acct-kpi-card">
          <div className="acct-kpi-label">
            <ShieldCheck size={14} style={{ color: "var(--success)" }} />
            <span>Sẵn Sàng Đăng Bài</span>
          </div>
          <div className="acct-kpi-value" style={{ color: "var(--success)" }}>
            {readyPublishCount}
            <span className="acct-kpi-sub">/{supportedChannels.length}</span>
          </div>
          <div className="dim">
            {quotaExhaustedCount > 0 ? (
              <span style={{ color: "var(--warning)", fontWeight: 600 }}>
                {quotaExhaustedCount} kênh đang hết lượt 24h
              </span>
            ) : (
              "100% kênh hỗ trợ đang thông suốt"
            )}
          </div>
        </div>

        <div className="acct-kpi-card">
          <div className="acct-kpi-label">
            <Layers size={14} style={{ color: "var(--accent)" }} />
            <span>Browser Profiles ({activeProviderId})</span>
          </div>
          <div className="acct-kpi-value">
            {runningProfilesCount}
            <span className="acct-kpi-sub">/{profiles.length} chạy</span>
          </div>
          <div className="dim">
            {profilesSnap?.online === false
              ? "Đang mất kết nối Engine"
              : `${profiles.length} profile khả dụng`}
          </div>
        </div>

        <div className="acct-kpi-card">
          <div className="acct-kpi-label">
            <Globe size={14} style={{ color: "var(--accent)" }} />
            <span>Chế Độ Môi Trường (.env)</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
            <span
              className={`status-badge ${
                settings?.browser_headless ? "status-queued" : "status-completed"
              }`}
            >
              {settings?.browser_headless ? "Headless ON (Chạy ẩn)" : "Headless OFF (Hiện cửa sổ)"}
            </span>
          </div>
          <div className="dim" style={{ marginTop: 4 }}>
            Áp dụng từ biến <code>BROWSER_HEADLESS</code> trong <code>.env</code>
          </div>
        </div>
      </div>

      {/* SECTION 1: SOCIAL CHANNELS TABLE */}
      <section ref={channelsSectionRef} className="card">
        <div className="card-header" style={{ flexWrap: "wrap" }}>
          <div className="card-title">
            <span className="step-badge">1</span>
            <span>Kênh Mạng Xã Hội (Tài Khoản Đăng Bài)</span>
            <span className="stat-pill running">{filteredAndSortedChannels.length} kênh</span>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={Boolean(scanState?.scanning)}
              onClick={() => {
                if (profiles.length === 0) {
                  setProfilesExpanded(true);
                  showToast(
                    "info",
                    "Chưa có Profile nào. Hãy tạo Profile Camoufox mới (hoặc kiểm tra Donut) ở bên dưới trước khi quét."
                  );
                  return;
                }
                setShowScanModal(true);
              }}
            >
              {scanState?.scanning ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Search size={14} />
              )}
              {scanState?.scanning ? "Đang quét kênh..." : "Quét Kênh"}
            </button>

            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                if (profiles.length === 0) {
                  setProfilesExpanded(true);
                  showToast("info", "Hãy tạo ít nhất 1 Browser Profile trước khi gắn kênh thủ công.");
                  return;
                }
                setShowManualChannel(true);
              }}
            >
              <Plus size={14} />
              Thêm Thủ Công
            </button>

            <button
              type="button"
              className="btn btn-sm"
              disabled={threadsBusy}
              title="Tạo/mở profile Camoufox 'threads' tại trang đăng nhập Threads để lưu cookie cào bài"
              onClick={() => void handleThreadsLogin()}
            >
              {threadsBusy ? <Loader2 size={14} className="spin" /> : <Globe size={14} />}
              Đăng nhập Threads
            </button>

            <button
              type="button"
              className="btn btn-sm"
              disabled={loadingChannels || loadingProfiles}
              onClick={() => {
                onRefreshChannels();
                void loadAccountData();
              }}
            >
              <RefreshCw
                size={13}
                className={loadingChannels || loadingProfiles ? "spin" : ""}
              />
              Làm mới
            </button>
          </div>
        </div>

        {/* Live Multi-Threaded Scan Progress Console */}
        {showScanBanner && scanState && (
          <div className={`scan-banner ${scanState.scanning ? "running" : "done"}`}>
            <div className="scan-banner-top">
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                {scanState.scanning ? (
                  <Loader2 size={16} className="spin" style={{ color: "var(--accent)", flexShrink: 0 }} />
                ) : scanState.errors.length > 0 ? (
                  <AlertTriangle size={16} style={{ color: "var(--warning)", flexShrink: 0 }} />
                ) : (
                  <CheckCircle2 size={16} style={{ color: "var(--success)", flexShrink: 0 }} />
                )}
                <span style={{ fontWeight: 700, fontSize: 13 }}>{scanState.status_text}</span>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="dim" style={{ fontWeight: 700 }}>
                  {Math.round(scanState.progress_pct)}%
                </span>
                {scanState.logs.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={() => setShowScanLogs((s) => !s)}
                  >
                    <Terminal size={13} />
                    {showScanLogs ? "Ẩn log" : `Log (${scanState.logs.length})`}
                  </button>
                )}
                {!scanState.scanning && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    aria-label="Ẩn thông báo quét"
                    onClick={() => setScanDismissedAt(scanState.finished_at)}
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
            </div>

            <div className="progress-bar-wrap" style={{ marginTop: 8, height: 7 }}>
              <div
                className="progress-bar-fill"
                style={{ width: `${Math.min(100, Math.max(0, scanState.progress_pct))}%` }}
              />
            </div>

            {scanState.errors.length > 0 && !scanState.scanning && (
              <div className="scan-errors-box">
                <div style={{ fontWeight: 700, marginBottom: 4 }}>
                  Chi tiết cảnh báo / chưa đăng nhập ({scanState.errors.length}):
                </div>
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {scanState.errors.map((err, idx) => (
                    <li key={idx}>{err}</li>
                  ))}
                </ul>
              </div>
            )}

            {showScanLogs && scanState.logs.length > 0 && (
              <div className="log-box" style={{ marginTop: 10 }}>
                {scanState.logs.join("\n")}
              </div>
            )}
          </div>
        )}

        {/* Filter & Search Toolbar */}
        <div className="acct-toolbar">
          <div className="chip-row" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className={`filter-chip ${platformFilter === "all" ? "active" : ""}`}
              onClick={() => setPlatformFilter("all")}
            >
              Tất cả ({channels.length})
            </button>
            {platformCounts.map(([plat, cnt]) => (
              <button
                key={plat}
                type="button"
                className={`filter-chip ${platformFilter === plat ? "active" : ""}`}
                onClick={() => setPlatformFilter(plat)}
              >
                {(settings?.platform_labels?.[plat] || plat).toUpperCase()} ({cnt})
              </button>
            ))}
          </div>

          <div className="acct-toolbar-right">
            {distinctChannelProfiles.length > 0 && (
              <select
                className="select"
                aria-label="Lọc theo Profile chủ quản"
                style={{ width: "auto", minWidth: 190, padding: "6px 10px", fontSize: 12.5 }}
                value={profileFilter}
                onChange={(e) => setProfileFilter(e.target.value)}
              >
                <option value="all">Tất cả Profile ({distinctChannelProfiles.length})</option>
                {distinctChannelProfiles.map((item) => (
                  <option key={item.key} value={item.key}>
                    Profile: {item.label} ({item.count})
                  </option>
                ))}
              </select>
            )}

            {profileFilter !== "all" && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setProfileFilter("all")}
                title="Bỏ lọc theo Profile"
              >
                <FilterX size={13} />
                Bỏ lọc Profile
              </button>
            )}

            <div className="acct-search-wrap">
              <Search size={14} className="acct-search-icon" aria-hidden="true" />
              <input
                type="search"
                className="input acct-search-input"
                placeholder="Tìm tên kênh, @handle, ID..."
                aria-label="Tìm tên kênh, handle hoặc Account ID"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>
        </div>

        {/* Bulk Action Bar */}
        {selectedChannelUids.length > 0 && (
          <div className="bulk-action-bar">
            <span style={{ fontWeight: 700, fontSize: 13 }}>
              Đã chọn {selectedChannelUids.length} kênh
            </span>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {selectedPublishableUids.length > 0 && (
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => onJumpToPublish(selectedPublishableUids)}
                >
                  <Send size={13} />
                  Đăng video với {selectedPublishableUids.length} kênh này
                </button>
              )}
              <button
                type="button"
                className="btn btn-sm btn-danger"
                onClick={() => void handleBulkDeleteSelected()}
              >
                <Trash2 size={13} />
                Xóa {selectedChannelUids.length} kênh
              </button>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => setSelectedChannelUids([])}
              >
                Bỏ chọn
              </button>
            </div>
          </div>
        )}

        {/* Guided Empty State vs Data Table */}
        {channels.length === 0 ? (
          <div className="acct-onboarding">
            <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 4 }}>
              Bắt đầu thiết lập dàn kênh đăng bài trong 3 bước
            </div>
            <div className="muted" style={{ marginBottom: 14 }}>
              Quản lý toàn bộ tài khoản YouTube &amp; TikTok ngay trên trình duyệt mà không cần mở phần mềm Desktop.
            </div>
            <div className="acct-steps-grid">
              <div className="acct-step-box">
                <span className="step-badge">1</span>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>Tạo hoặc chọn Browser Profile</div>
                <div className="dim">
                  Mỗi Profile là một môi trường trình duyệt cô lập (cookie, fingerprint &amp; proxy riêng).
                </div>
                {profilesSnap?.supports_profile_crud !== false && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ marginTop: "auto" }}
                    onClick={() => setShowCreateProfile(true)}
                  >
                    <Plus size={13} />
                    Tạo Profile Camoufox
                  </button>
                )}
              </div>

              <div className="acct-step-box">
                <span className="step-badge">2</span>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>Bấm Start &amp; Đăng nhập MXH</div>
                <div className="dim">
                  Bấm <strong>Start ▾</strong> ở bảng dưới để mở thẳng YouTube Studio hoặc TikTok Studio đăng nhập lần đầu.
                </div>
              </div>

              <div className="acct-step-box">
                <span className="step-badge">3</span>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>Quét Kênh Đa Luồng</div>
                <div className="dim">
                  Tự động nhận diện toàn bộ kênh YouTube &amp; TikTok, tải Avatar, Handle và lượng Subscribers/Followers.
                </div>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  style={{ marginTop: "auto" }}
                  disabled={profiles.length === 0}
                  onClick={() => setShowScanModal(true)}
                >
                  <Search size={13} />
                  Quét Kênh Ngay
                </button>
              </div>
            </div>
          </div>
        ) : filteredAndSortedChannels.length === 0 ? (
          <div className="muted" style={{ padding: "24px 12px", textAlign: "center" }}>
            Không tìm thấy kênh nào khớp với bộ lọc hiện tại.
          </div>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-labelledby={chCaptionId}
            className="acct-table-region"
          >
            <table className="acct-table">
              <caption id={chCaptionId} className="sr-only">
                Danh sách kênh mạng xã hội đã kết nối
              </caption>
              <thead>
                <tr>
                  <th scope="col" style={{ width: 42 }}>
                    <input
                      type="checkbox"
                      aria-label="Chọn tất cả kênh đang hiển thị"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAllVisible}
                    />
                  </th>
                  <th
                    scope="col"
                    style={{ width: 118 }}
                    aria-sort={chSort.key === "platform" ? chSort.dir : undefined}
                  >
                    <button
                      type="button"
                      className="th-sort-btn"
                      onClick={() => toggleChannelSort("platform", "Nền tảng")}
                    >
                      <span>Nền tảng</span>
                      {renderSortIcon(chSort.key === "platform", chSort.dir)}
                    </button>
                  </th>
                  <th
                    scope="col"
                    style={{ minWidth: 230 }}
                    aria-sort={chSort.key === "name" ? chSort.dir : undefined}
                  >
                    <button
                      type="button"
                      className="th-sort-btn"
                      onClick={() => toggleChannelSort("name", "Tên kênh")}
                    >
                      <span>Kênh</span>
                      {renderSortIcon(chSort.key === "name", chSort.dir)}
                    </button>
                  </th>
                  <th scope="col" style={{ width: 155 }}>
                    Handle
                  </th>
                  <th scope="col" style={{ width: 185 }}>
                    Account ID
                  </th>
                  <th
                    scope="col"
                    style={{ width: 220 }}
                    aria-sort={chSort.key === "profile" ? chSort.dir : undefined}
                  >
                    <button
                      type="button"
                      className="th-sort-btn"
                      onClick={() => toggleChannelSort("profile", "Profile chủ quản")}
                    >
                      <span>Profile Chủ Quản</span>
                      {renderSortIcon(chSort.key === "profile", chSort.dir)}
                    </button>
                  </th>
                  <th
                    scope="col"
                    style={{ width: 145 }}
                    aria-sort={chSort.key === "scanned_at" ? chSort.dir : undefined}
                  >
                    <button
                      type="button"
                      className="th-sort-btn"
                      onClick={() => toggleChannelSort("scanned_at", "Lần quét cuối")}
                    >
                      <span>Quét Lần Cuối</span>
                      {renderSortIcon(chSort.key === "scanned_at", chSort.dir)}
                    </button>
                  </th>
                  <th scope="col" style={{ width: 156 }}>
                    Thao tác
                  </th>
                </tr>
              </thead>
              <tbody>
                {filteredAndSortedChannels.map((ch) => {
                  const isChecked = selectedChannelUids.includes(ch.uid);
                  const profInfo = resolveChannelProfileLabel(ch);
                  const { metrics, url } = getChannelSubtext(ch);
                  const handleKey = `h:${ch.uid}`;
                  const idKey = `id:${ch.uid}`;

                  return (
                    <tr key={ch.uid} className={isChecked ? "row-selected" : ""}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Chọn kênh ${ch.display_name}`}
                          checked={isChecked}
                          onChange={() => toggleSelectOneChannel(ch.uid)}
                        />
                      </td>

                      <td>
                        <span className={`platform-tag ${platformTagClass(ch.platform)}`}>
                          {ch.platform_label}
                        </span>
                      </td>

                      <td>
                        <div className="channel-cell">
                          <ChannelAvatar
                            name={ch.display_name}
                            avatarUrl={ch.avatar_url}
                            platform={ch.platform}
                            size={36}
                          />
                          <div className="channel-cell-info">
                            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                              <span className="cell-truncate" style={{ fontWeight: 700 }}>
                                {ch.display_name}
                              </span>
                              {url && (
                                <a
                                  href={url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-icon-link"
                                  aria-label={`Mở trang ${ch.display_name} trên tab mới`}
                                >
                                  <ExternalLink size={12} />
                                </a>
                              )}
                            </div>

                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              {metrics && <span className="dim">{metrics}</span>}
                              {ch.quota_exhausted && (
                                <span className="quota-inline-group">
                                  <span className="quota-pill">
                                    <AlertTriangle size={11} aria-hidden="true" />
                                    Hết lượt 24h
                                  </span>
                                  <button
                                    type="button"
                                    className="quota-reset-btn"
                                    onClick={() => void handleClearQuota(ch)}
                                  >
                                    <RotateCcw size={10} aria-hidden="true" />
                                    Gỡ giới hạn
                                  </button>
                                </span>
                              )}
                              {(ch.warnings ?? []).map((w) => (
                                <span key={w.code} className="quota-inline-group" title={w.message}>
                                  <span className="quota-pill">
                                    <AlertTriangle size={11} aria-hidden="true" />
                                    {w.badge}
                                  </span>
                                  <button
                                    type="button"
                                    className="quota-reset-btn"
                                    aria-label={`Gỡ cảnh báo ${w.badge} cho ${ch.display_name}`}
                                    onClick={() => void handleClearWarning(ch, w.code, w.badge)}
                                  >
                                    <RotateCcw size={10} aria-hidden="true" />
                                    Đã xử lý
                                  </button>
                                </span>
                              ))}
                              {!ch.supported && (
                                <span className="dim">Chưa có auto-uploader</span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td>
                        {ch.handle ? (
                          <button
                            type="button"
                            className="mono-copy-pill"
                            onClick={() => void copyText(handleKey, ch.handle)}
                            aria-label={`Sao chép handle ${ch.handle}`}
                          >
                            <span className="cell-truncate">{ch.handle}</span>
                            {copiedToken === handleKey ? (
                              <Check size={11} style={{ color: "var(--success)", flexShrink: 0 }} />
                            ) : (
                              <Copy size={11} className="copy-hover-icon" />
                            )}
                          </button>
                        ) : (
                          <span className="dim">—</span>
                        )}
                      </td>

                      <td>
                        <button
                          type="button"
                          className="mono-copy-pill"
                          onClick={() => void copyText(idKey, ch.account_id)}
                          aria-label={`Sao chép ID ${ch.account_id}`}
                        >
                          <span className="cell-truncate">{ch.account_id}</span>
                          {copiedToken === idKey ? (
                            <Check size={11} style={{ color: "var(--success)", flexShrink: 0 }} />
                          ) : (
                            <Copy size={11} className="copy-hover-icon" />
                          )}
                        </button>
                      </td>

                      <td>
                        <button
                          type="button"
                          className="profile-ref-chip"
                          onClick={() =>
                            setProfileFilter(`${ch.provider_id || "camoufox"}:${ch.profile_id}`)
                          }
                        >
                          {profInfo.isRunning !== null && (
                            <span
                              className={`prof-dot ${profInfo.isRunning ? "on" : "off"}`}
                              aria-hidden="true"
                            />
                          )}
                          <span className="cell-truncate" style={{ fontWeight: 600 }}>
                            {profInfo.name}
                          </span>
                          <span className="dim" style={{ flexShrink: 0 }}>
                            [{profInfo.provider}]
                          </span>
                        </button>
                      </td>

                      <td>
                        <span className="dim" style={{ fontFamily: "ui-monospace, monospace" }}>
                          {formatIsoShort(ch.last_scanned_at)}
                        </span>
                      </td>

                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          {ch.supported && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => onJumpToPublish([ch.uid])}
                            >
                              <Send size={12} />
                              Đăng
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn btn-sm"
                            aria-label={`Cài đặt kênh ${ch.display_name}`}
                            title="Cài đặt kênh, hashtag tùy chỉnh, lịch đăng & chủ đề"
                            onClick={() => setEditingChannel(ch)}
                          >
                            <Settings size={12} />
                            Setting
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            style={{ color: "var(--danger)" }}
                            aria-label={`Xóa kênh ${ch.display_name}`}
                            onClick={() => void handleDeleteOneChannel(ch)}
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* SECTION 2: COLLAPSIBLE BROWSER PROFILES PANEL */}
      <section className="card">
        <div className="collapsible-card-hdr">
          <button
            type="button"
            className="collapsible-toggle-btn"
            aria-expanded={profilesExpanded}
            onClick={toggleProfilesPanel}
          >
            {profilesExpanded ? <ChevronDown size={17} /> : <ChevronRight size={17} />}
            <span className="step-badge">2</span>
            <span>Quản Lý Browser Profiles (Camoufox / Donut)</span>
            <span className="stat-pill">
              {profiles.length} profile · {runningProfilesCount} đang chạy
            </span>
          </button>

          <button
            type="button"
            className="btn btn-sm"
            disabled={loadingProfiles}
            onClick={() => void loadAccountData(activeProviderId)}
            aria-label="Làm mới danh sách Browser Profile"
          >
            <RefreshCw size={13} className={loadingProfiles ? "spin" : ""} />
            Làm mới
          </button>
        </div>

        {profilesExpanded && (
          <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 12 }}>
            {/* Provider Switcher + Status + Actions */}
            <div className="acct-toolbar">
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div className="tabs" role="tablist" aria-label="Chọn Browser Engine">
                  {(
                    settings?.providers || [
                      { id: "camoufox", name: "Camoufox (Playwright Native)", supports_profile_crud: true },
                      { id: "donut", name: "Donut Browser (CDP)", supports_profile_crud: false },
                    ]
                  ).map((prov) => (
                    <button
                      key={prov.id}
                      type="button"
                      role="tab"
                      aria-selected={activeProviderId === prov.id}
                      className={`tab-btn ${activeProviderId === prov.id ? "active" : ""}`}
                      onClick={() => void handleSwitchProvider(prov.id)}
                    >
                      {prov.id === "camoufox" ? "Camoufox Native" : "Donut Browser (CDP)"}
                    </button>
                  ))}
                </div>

                {loadingProfiles ? (
                  <span className="status-badge status-running">
                    <Loader2 size={12} className="spin" />
                    Đang tải...
                  </span>
                ) : profilesSnap?.online === false ? (
                  <span className="status-badge status-failed">
                    <AlertCircle size={12} />
                    Lỗi kết nối
                  </span>
                ) : (
                  <span className="status-badge status-completed">
                    <CheckCircle2 size={12} />
                    {activeProviderId.toUpperCase()} Online
                  </span>
                )}
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                {activeProviderId === "donut" && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setShowDonutConfig(true)}
                  >
                    <KeyRound size={13} />
                    Cấu hình Donut API
                  </button>
                )}

                {profilesSnap?.supports_profile_crud !== false && activeProviderId === "camoufox" && (
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => setShowCreateProfile(true)}
                  >
                    <Plus size={14} />
                    Tạo Profile Mới
                  </button>
                )}
              </div>
            </div>

            {/* Provider Contextual Hint */}
            <div className="muted">
              {activeProviderId === "camoufox" ? (
                <>
                  <strong>Camoufox (Playwright Native):</strong> Tạo profile cục bộ kèm Proxy riêng, bấm{" "}
                  <strong>Start ▾</strong> để mở trình duyệt đăng nhập YouTube / TikTok lần đầu, sau đó bấm{" "}
                  <strong>Quét Kênh</strong>.
                </>
              ) : (
                <>
                  <strong>Donut Browser (CDP):</strong> Nếu Profile đang chạy sẵn trên app Donut thì có thể{" "}
                  <strong>Quét Kênh</strong> &amp; <strong>Đăng Bài</strong> ngay không cần bấm Start. Nếu gói Donut Free báo lỗi HTTP 402 khi bấm Start, hãy bật thủ công trên app Donut.
                </>
              )}
            </div>

            {/* Connection Error Banner for Donut */}
            {profilesSnap?.online === false && profilesSnap.error && (
              <div
                className="alert-error"
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  flexWrap: "wrap",
                }}
              >
                <span>{profilesSnap.error}</span>
                {activeProviderId === "donut" && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setShowDonutConfig(true)}
                  >
                    <KeyRound size={13} />
                    Cấu hình Host &amp; API Key
                  </button>
                )}
              </div>
            )}

            {/* Profiles Table */}
            {sortedProfiles.length === 0 ? (
              <div
                className="muted"
                style={{
                  padding: "22px 12px",
                  textAlign: "center",
                  borderRadius: 10,
                  border: "1px dashed var(--border)",
                  background: "var(--bg-input)",
                }}
              >
                {activeProviderId === "camoufox"
                  ? "Chưa có Camoufox profile nào. Bấm 'Tạo Profile Mới' ở góc phải để bắt đầu."
                  : "Chưa đọc được profile nào từ Donut Browser. Hãy kiểm tra ứng dụng Donut và cấu hình API."}
              </div>
            ) : (
              <div
                tabIndex={0}
                role="region"
                aria-labelledby={prCaptionId}
                className="acct-table-region"
              >
                <table className="acct-table">
                  <caption id={prCaptionId} className="sr-only">
                    Danh sách Browser Profiles thuộc engine {activeProviderId}
                  </caption>
                  <thead>
                    <tr>
                      <th
                        scope="col"
                        style={{ minWidth: 170 }}
                        aria-sort={prSort.key === "name" ? prSort.dir : undefined}
                      >
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => toggleProfileSort("name", "Tên Profile")}
                        >
                          <span>Tên Profile</span>
                          {renderSortIcon(prSort.key === "name", prSort.dir)}
                        </button>
                      </th>
                      <th
                        scope="col"
                        style={{ width: 135 }}
                        aria-sort={prSort.key === "status" ? prSort.dir : undefined}
                      >
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => toggleProfileSort("status", "Trạng thái")}
                        >
                          <span>Trạng thái</span>
                          {renderSortIcon(prSort.key === "status", prSort.dir)}
                        </button>
                      </th>
                      <th
                        scope="col"
                        style={{ width: 175 }}
                        aria-sort={prSort.key === "channels" ? prSort.dir : undefined}
                      >
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => toggleProfileSort("channels", "Số kênh liên kết")}
                        >
                          <span>Kênh liên kết</span>
                          {renderSortIcon(prSort.key === "channels", prSort.dir)}
                        </button>
                      </th>
                      <th scope="col" style={{ width: 100 }}>
                        Proxy
                      </th>
                      <th
                        scope="col"
                        style={{ width: 140 }}
                        aria-sort={prSort.key === "last_launch" ? prSort.dir : undefined}
                      >
                        <button
                          type="button"
                          className="th-sort-btn"
                          onClick={() => toggleProfileSort("last_launch", "Lần mở cuối")}
                        >
                          <span>Lần mở cuối</span>
                          {renderSortIcon(prSort.key === "last_launch", prSort.dir)}
                        </button>
                      </th>
                      <th scope="col" style={{ width: 400 }}>
                        Thao tác
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedProfiles.map((prof) => {
                      const busyState = rowBusy[prof.id];
                      const linked =
                        channelsByProfile.get(`${prof.provider_id}:${prof.id}`) || [];
                      const ytLinked = linked.filter((c) => c.platform === "youtube").length;
                      const ttLinked = linked.filter((c) => c.platform === "tiktok").length;
                      const otherLinked = linked.length - ytLinked - ttLinked;

                      return (
                        <tr key={prof.id}>
                          <td>
                            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                              <span style={{ fontWeight: 700 }}>{prof.name}</span>
                              {prof.os_name && (
                                <span className="os-mini-tag">{prof.os_name}</span>
                              )}
                              {prof.is_threads_profile && (
                                <span className="source-pill">Cào Threads</span>
                              )}
                            </div>
                          </td>

                          <td>
                            {prof.is_running ? (
                              <span className="status-badge status-completed">
                                <span className="sse-dot" />
                                Đang chạy
                              </span>
                            ) : (
                              <span className="stat-pill">Đã tắt</span>
                            )}
                          </td>

                          <td>
                            {linked.length === 0 ? (
                              <span className="dim">Chưa quét</span>
                            ) : (
                              <button
                                type="button"
                                className="linked-channels-btn"
                                onClick={() => filterByProfileAndScroll(prof.provider_id, prof.id)}
                              >
                                {ytLinked > 0 && (
                                  <span className="platform-tag platform-youtube">
                                    {ytLinked} YT
                                  </span>
                                )}
                                {ttLinked > 0 && (
                                  <span className="platform-tag platform-tiktok">
                                    {ttLinked} TT
                                  </span>
                                )}
                                {otherLinked > 0 && (
                                  <span className="platform-tag platform-other">
                                    +{otherLinked}
                                  </span>
                                )}
                              </button>
                            )}
                          </td>

                          <td>
                            <span
                              className={`proxy-pill ${prof.has_proxy ? "custom" : ""}`}
                            >
                              {prof.proxy_label || "Direct"}
                            </span>
                          </td>

                          <td>
                            <span className="dim" style={{ fontFamily: "ui-monospace, monospace" }}>
                              {formatEpoch(prof.last_launch)}
                            </span>
                          </td>

                          <td>
                            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                              {/* Split Start + Quick Open Target URL */}
                              <div className="split-btn-group">
                                <button
                                  type="button"
                                  className="btn btn-sm btn-primary split-main"
                                  disabled={prof.is_running || Boolean(busyState)}
                                  onClick={() => void handleStartProfile(prof)}
                                >
                                  {busyState === "starting" ? (
                                    <Loader2 size={12} className="spin" />
                                  ) : (
                                    <Play size={12} />
                                  )}
                                  {busyState === "starting" ? "Đang bật..." : "Start"}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-primary split-caret"
                                  disabled={Boolean(busyState)}
                                  aria-label={`Mở nhanh trang đích trong profile ${prof.name}`}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    const rect = e.currentTarget.getBoundingClientRect();
                                    setOpenQuickMenu((prev) =>
                                      prev?.profile.id === prof.id
                                        ? null
                                        : {
                                            profile: prof,
                                            top: rect.bottom + 6,
                                            left: Math.max(12, rect.right - 205),
                                          }
                                    );
                                  }}
                                >
                                  <ChevronDown size={12} />
                                </button>
                              </div>

                              <button
                                type="button"
                                className="btn btn-sm btn-danger"
                                disabled={!prof.is_running || Boolean(busyState)}
                                onClick={() => void handleKillProfile(prof)}
                              >
                                {busyState === "killing" ? (
                                  <Loader2 size={12} className="spin" />
                                ) : (
                                  <Square size={11} />
                                )}
                                {busyState === "killing" ? "Đang tắt..." : "Kill"}
                              </button>

                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={Boolean(scanState?.scanning) || Boolean(busyState)}
                                aria-label={`Quét nhanh kênh của profile ${prof.name}`}
                                onClick={() => void handleQuickScanOneProfile(prof)}
                              >
                                <Search size={12} />
                                Quét
                              </button>

                              {profilesSnap?.supports_profile_crud && (
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={prof.is_running || Boolean(busyState)}
                                  aria-label={
                                    prof.is_running
                                      ? "Hãy Kill profile trước khi cài đặt"
                                      : `Cài đặt profile ${prof.name}`
                                  }
                                  title={
                                    prof.is_running
                                      ? "Hãy Kill profile trước khi cài đặt"
                                      : "Cài đặt tên, proxy & OS"
                                  }
                                  onClick={() => setEditingProfile(prof)}
                                >
                                  <Settings size={12} />
                                  Setting
                                </button>
                              )}

                              {profilesSnap?.supports_profile_crud && (
                                <button
                                  type="button"
                                  className="btn btn-sm btn-ghost"
                                  style={{ color: "var(--danger)" }}
                                  disabled={prof.is_running || Boolean(busyState)}
                                  aria-label={
                                    prof.is_running
                                      ? "Hãy Kill profile trước khi xóa"
                                      : `Xóa profile ${prof.name}`
                                  }
                                  onClick={() => setDeletingProfile(prof)}
                                >
                                  <Trash2 size={14} />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Fixed Quick-Launch Dropdown Menu */}
      {openQuickMenu && (
        <div
          className="quick-open-menu"
          style={{ top: openQuickMenu.top, left: openQuickMenu.left }}
          role="menu"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="quick-open-hdr">
            {openQuickMenu.profile.is_running ? "Mở tab trong phiên đang chạy" : "Bật & mở thẳng trang"}
          </div>
          {QUICK_OPEN_TARGETS.map((item) => (
            <button
              key={item.url}
              type="button"
              role="menuitem"
              className="quick-open-item"
              onClick={() => {
                const targetProf = openQuickMenu.profile;
                setOpenQuickMenu(null);
                void handleStartProfile(targetProf, item.url, { headless: false });
              }}
            >
              <ExternalLink size={12} />
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      )}

      {/* Local Action Toast */}
      {toastMsg && (
        <div className="toast-stack" role="status" aria-live="polite">
          <div className={`acct-toast ${toastMsg.kind}`}>
            {toastMsg.kind === "success" ? (
              <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
            ) : toastMsg.kind === "error" ? (
              <AlertCircle size={16} style={{ flexShrink: 0 }} />
            ) : (
              <ChevronUp size={16} style={{ flexShrink: 0 }} />
            )}
            <span style={{ flex: 1 }}>{toastMsg.text}</span>
            <button
              type="button"
              className="toast-close"
              aria-label="Đóng thông báo"
              onClick={() => setToastMsg(null)}
            >
              <X size={14} />
            </button>
          </div>
        </div>
      )}

      {/* Modals */}
      <CreateProfileModal
        open={showCreateProfile || Boolean(editingProfile)}
        editingProfile={editingProfile}
        onClose={() => {
          setShowCreateProfile(false);
          setEditingProfile(null);
        }}
        onCreate={handleCreateProfile}
        onUpdate={handleUpdateProfile}
      />

      <ChannelSettingsModal
        channel={editingChannel}
        profileName={
          editingChannel ? resolveChannelProfileLabel(editingChannel).name : undefined
        }
        onClose={() => setEditingChannel(null)}
        onSave={handleUpdateChannelSettings}
      />

      <ManualChannelModal
        open={showManualChannel}
        profiles={profiles}
        providerId={activeProviderId}
        platformLabels={settings?.platform_labels || {}}
        onClose={() => setShowManualChannel(false)}
        onSave={handleSaveManualChannel}
      />

      <ScanChannelsModal
        open={showScanModal}
        profiles={profiles}
        providerId={activeProviderId}
        scanners={settings?.scanners || ["youtube", "tiktok"]}
        platformLabels={settings?.platform_labels || {}}
        browserHeadless={Boolean(settings?.browser_headless)}
        onClose={() => setShowScanModal(false)}
        onStartScan={handleStartScan}
      />

      <DonutSettingsModal
        open={showDonutConfig}
        settings={settings}
        onClose={() => setShowDonutConfig(false)}
        onSave={handleSaveDonutConfig}
      />

      <ConfirmDeleteProfileModal
        profile={deletingProfile}
        linkedChannelCount={
          deletingProfile
            ? (channelsByProfile.get(`${deletingProfile.provider_id}:${deletingProfile.id}`) || [])
                .length
            : 0
        }
        onClose={() => setDeletingProfile(null)}
        onConfirm={handleConfirmDeleteProfile}
      />

      <DonutPlanNoticeModal
        profileName={donut402Notice?.name || ""}
        detail={donut402Notice?.detail || ""}
        onClose={() => setDonut402Notice(null)}
        onRefresh={() => void loadAccountData(activeProviderId)}
      />
    </div>
  );
}
