import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  FolderOpen,
  Hash,
  KeyRound,
  Loader2,
  Mic,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Volume2,
} from "lucide-react";
import {
  fetchStudioSettings,
  fetchVoices,
  previewVoiceAudio,
  testGeminiConnection,
  updateStudioSettings,
  uploadCloneSample,
} from "../api/client";
import type {
  MediaFolderStatsDTO,
  StudioSettingsDTO,
  VoiceAssignMode,
  VoiceOptionDTO,
} from "../types/api";
import { HashtagInput } from "./HashtagInput";

interface SettingsPageProps {
  initialSettings?: StudioSettingsDTO | null;
  onSettingsSaved: (next: StudioSettingsDTO) => void;
}

const DEFAULT_VOICE_POOL = [
  "capcut:BV421_vivn_streaming",
  "capcut:BV074_streaming",
  "capcut:BV075_streaming",
  "edge:vi-VN-NamMinhNeural",
];

const DEFAULT_AUDITION_TEXT = "Xin chào, đây là giọng đọc thử nghiệm của Threads Studio.";

function isFemaleVoice(v: VoiceOptionDTO): boolean {
  const txt = `${v.full_id} ${v.display_name}`.toLowerCase();
  if (
    txt.includes("multi_male") ||
    txt.includes("namminh") ||
    txt.includes("bv075") ||
    txt.includes("bv560")
  ) {
    return false;
  }
  return (
    txt.includes("female") ||
    txt.includes("nữ") ||
    txt.includes("cô gái") ||
    txt.includes("nhỏ ngọt") ||
    txt.includes("mai") ||
    txt.includes("hoaimy") ||
    txt.includes("ngọc huyền") ||
    txt.includes("bv074") ||
    txt.includes("bv421") ||
    txt.includes("bv562")
  );
}

function FolderBadge({ stats }: { stats?: MediaFolderStatsDTO }) {
  if (!stats) return null;
  if (!stats.exists) {
    return (
      <span className="settings-stat-pill warn">
        <AlertCircle size={11} />
        Thư mục không tồn tại
      </span>
    );
  }
  if (stats.count === 0) {
    return (
      <span className="settings-stat-pill warn">
        <AlertCircle size={11} />0 file hợp lệ
      </span>
    );
  }
  return (
    <span className="settings-stat-pill ok">
      <CheckCircle2 size={11} />
      {stats.count} file
    </span>
  );
}

export function SettingsPage({ initialSettings, onSettingsSaved }: SettingsPageProps) {
  const [serverSettings, setServerSettings] = useState<StudioSettingsDTO | null>(
    initialSettings ?? null
  );
  const [voices, setVoices] = useState<VoiceOptionDTO[]>([]);
  const [vieneuInstalled, setVieneuInstalled] = useState<boolean>(
    Boolean(initialSettings?.voice.vieneu_installed)
  );
  const [loading, setLoading] = useState(!initialSettings);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // AI fields
  const [geminiApiKeyInput, setGeminiApiKeyInput] = useState("");
  const [geminiModel, setGeminiModel] = useState("gemini-3.8-flash");
  const [testingGemini, setTestingGemini] = useState(false);
  const [geminiTestMsg, setGeminiTestMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(
    null
  );

  // Voice fields
  const [selectedVoices, setSelectedVoices] = useState<string[]>(DEFAULT_VOICE_POOL);
  const [voiceAssignMode, setVoiceAssignMode] = useState<VoiceAssignMode>("random");
  const [voiceSpeed, setVoiceSpeed] = useState(1.2);
  const [voiceSearch, setVoiceSearch] = useState("");
  const [auditionText, setAuditionText] = useState(DEFAULT_AUDITION_TEXT);

  // Per-voice speaker preview playback & client cache
  const [loadingVoiceId, setLoadingVoiceId] = useState("");
  const [playingVoiceId, setPlayingVoiceId] = useState("");
  const previewCacheRef = useRef<Map<string, string>>(new Map());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const previewAbortRef = useRef<AbortController | null>(null);

  const [vieneuEndpoint, setVieneuEndpoint] = useState("");
  const [vieneuCloneAudio, setVieneuCloneAudio] = useState("");
  const [vieneuCloneText, setVieneuCloneText] = useState("");
  const [capcutDeviceJson, setCapcutDeviceJson] = useState("");
  const [uploadingSample, setUploadingSample] = useState(false);
  const sampleInputRef = useRef<HTMLInputElement | null>(null);

  // Media fields
  const [bgVideoDir, setBgVideoDir] = useState("");
  const [subVideoDir, setSubVideoDir] = useState("");
  const [bgmDir, setBgmDir] = useState("");
  const [sfxDir, setSfxDir] = useState("");
  const [bgmVolumePct, setBgmVolumePct] = useState(20);
  const [sfxVolumePct, setSfxVolumePct] = useState(0);

  // Performance fields
  const [maxScrapeWorkers, setMaxScrapeWorkers] = useState(2);
  const [maxAiWorkers, setMaxAiWorkers] = useState(4);
  const [maxTtsWorkers, setMaxTtsWorkers] = useState(4);
  const [maxRenderWorkers, setMaxRenderWorkers] = useState(2);
  const [preferNvenc, setPreferNvenc] = useState(true);
  const [outputRoot, setOutputRoot] = useState("");
  const [defaultHashtags, setDefaultHashtags] = useState<string[]>([]);

  const vieneuAvailable = Boolean(vieneuInstalled || vieneuEndpoint.trim());

  const stopPreviewPlayback = useCallback(() => {
    if (previewAbortRef.current) {
      previewAbortRef.current.abort();
      previewAbortRef.current = null;
    }
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }
    setLoadingVoiceId("");
    setPlayingVoiceId("");
  }, []);

  const hydrateFromDto = useCallback((dto: StudioSettingsDTO) => {
    setServerSettings(dto);
    setVieneuInstalled(Boolean(dto.voice.vieneu_installed));
    setGeminiModel(dto.ai.gemini_model || "gemini-3.8-flash");

    setSelectedVoices(
      dto.voice.selected_voices.length > 0 ? dto.voice.selected_voices : DEFAULT_VOICE_POOL
    );
    setVoiceAssignMode(dto.voice.voice_assign_mode === "single" ? "single" : "random");
    setVoiceSpeed(dto.voice.voice_speed || 1.2);
    setVieneuEndpoint(dto.voice.vieneu_endpoint || "");
    setVieneuCloneAudio(dto.voice.vieneu_clone_ref_audio || "");
    setVieneuCloneText(dto.voice.vieneu_clone_ref_text || "");
    setCapcutDeviceJson(dto.voice.capcut_device_json || "");

    setBgVideoDir(dto.media.bg_video_dir || "");
    setSubVideoDir(dto.media.sub_video_dir || "");
    setBgmDir(dto.media.bgm_dir || "");
    setSfxDir(dto.media.sfx_dir || "");
    setBgmVolumePct(dto.media.bgm_enabled ? dto.media.bgm_volume_pct : 0);
    setSfxVolumePct(dto.media.sfx_enabled ? dto.media.sfx_volume_pct : 0);

    setMaxScrapeWorkers(dto.performance.max_scrape_workers);
    setMaxAiWorkers(dto.performance.max_ai_workers);
    setMaxTtsWorkers(dto.performance.max_tts_workers);
    setMaxRenderWorkers(dto.performance.max_render_workers);
    setPreferNvenc(dto.performance.prefer_nvenc);
    setOutputRoot(dto.performance.output_root || dto.performance.resolved_output_root || "");
    setDefaultHashtags(dto.publishing?.default_hashtags ?? []);
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setStatusMsg(null);
    try {
      const [settingsDto, voiceCatalog] = await Promise.all([
        fetchStudioSettings(),
        fetchVoices(),
      ]);
      hydrateFromDto(settingsDto);
      setVoices(voiceCatalog.voices);
      setVieneuInstalled(Boolean(voiceCatalog.vieneu_installed));
    } catch (err) {
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Không thể tải cấu hình Studio.",
      });
    } finally {
      setLoading(false);
    }
  }, [hydrateFromDto]);

  useEffect(() => {
    if (initialSettings) {
      hydrateFromDto(initialSettings);
    }
    void loadAll();
  }, []);

  useEffect(() => {
    return () => {
      stopPreviewPlayback();
      for (const url of previewCacheRef.current.values()) {
        URL.revokeObjectURL(url);
      }
      previewCacheRef.current.clear();
    };
  }, [stopPreviewPlayback]);

  const groupedVoices = useMemo(() => {
    const q = voiceSearch.trim().toLowerCase();
    const filtered = q
      ? voices.filter(
          (v) =>
            v.display_name.toLowerCase().includes(q) ||
            v.full_id.toLowerCase().includes(q) ||
            v.badge.toLowerCase().includes(q)
        )
      : voices;
    return {
      capcut: filtered.filter((v) => v.provider === "capcut"),
      edge: filtered.filter((v) => v.provider === "edge"),
      vieneu: filtered.filter((v) => v.provider === "vieneu"),
    };
  }, [voices, voiceSearch]);

  const effectiveSelectedVoices = useMemo(
    () =>
      vieneuAvailable
        ? selectedVoices
        : selectedVoices.filter((vid) => !vid.startsWith("vieneu:")),
    [selectedVoices, vieneuAvailable]
  );

  const toggleVoice = (fullId: string) => {
    setSelectedVoices((prev) =>
      prev.includes(fullId) ? prev.filter((item) => item !== fullId) : [...prev, fullId]
    );
  };

  const playBlobUrl = (voiceId: string, blobUrl: string) => {
    if (!audioRef.current) {
      audioRef.current = new Audio();
    }
    const audio = audioRef.current;
    audio.pause();
    audio.src = blobUrl;
    audio.onended = () => {
      setPlayingVoiceId((cur) => (cur === voiceId ? "" : cur));
    };
    audio.onerror = () => {
      setPlayingVoiceId((cur) => (cur === voiceId ? "" : cur));
    };
    setPlayingVoiceId(voiceId);
    void audio.play().catch(() => {
      setPlayingVoiceId("");
    });
  };

  const handleToggleVoicePreview = async (voiceId: string) => {
    if (playingVoiceId === voiceId) {
      stopPreviewPlayback();
      return;
    }

    stopPreviewPlayback();
    setStatusMsg(null);

    const text = auditionText.trim() || DEFAULT_AUDITION_TEXT;
    const speedKey = Number(voiceSpeed || 1.2).toFixed(2);
    const cloneSuffix =
      voiceId === "vieneu:__clone__" ? `::${vieneuCloneAudio}::${vieneuCloneText}` : "";
    const endpointSuffix = voiceId.startsWith("vieneu:") ? `::${vieneuEndpoint}` : "";
    const cacheKey = `${voiceId}::${speedKey}::${text}${endpointSuffix}${cloneSuffix}`;

    const cachedUrl = previewCacheRef.current.get(cacheKey);
    if (cachedUrl) {
      playBlobUrl(voiceId, cachedUrl);
      return;
    }

    const controller = new AbortController();
    previewAbortRef.current = controller;
    setLoadingVoiceId(voiceId);

    try {
      const url = await previewVoiceAudio(
        {
          text,
          voice_id: voiceId,
          speed: voiceSpeed,
        },
        controller.signal
      );
      if (controller.signal.aborted) {
        URL.revokeObjectURL(url);
        return;
      }
      previewCacheRef.current.set(cacheKey, url);
      setLoadingVoiceId("");
      playBlobUrl(voiceId, url);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setLoadingVoiceId("");
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Không thể tạo giọng nghe thử.",
      });
    } finally {
      if (previewAbortRef.current === controller) {
        previewAbortRef.current = null;
      }
    }
  };

  const handleSave = async () => {
    if (effectiveSelectedVoices.length === 0) {
      setStatusMsg({
        kind: "err",
        text: "Vui lòng chọn ít nhất 1 giọng đọc AI khả dụng trong danh sách.",
      });
      return;
    }
    setSaving(true);
    setStatusMsg(null);
    try {
      const next = await updateStudioSettings({
        ai: {
          ...(geminiApiKeyInput.trim() ? { gemini_api_key: geminiApiKeyInput.trim() } : {}),
          gemini_model: geminiModel.trim() || "gemini-3.8-flash",
        },
        voice: {
          selected_voices: effectiveSelectedVoices,
          voice_assign_mode: voiceAssignMode,
          voice_speed: voiceSpeed,
          vieneu_endpoint: vieneuEndpoint,
          vieneu_clone_ref_audio: vieneuCloneAudio,
          vieneu_clone_ref_text: vieneuCloneText,
          capcut_device_json: capcutDeviceJson,
        },
        media: {
          bg_video_dir: bgVideoDir,
          sub_video_dir: subVideoDir,
          bgm_dir: bgmDir,
          sfx_dir: sfxDir,
          bgm_enabled: bgmVolumePct > 0,
          bgm_volume_pct: bgmVolumePct,
          sfx_enabled: sfxVolumePct > 0,
          sfx_volume_pct: sfxVolumePct,
        },
        performance: {
          max_scrape_workers: maxScrapeWorkers,
          max_ai_workers: maxAiWorkers,
          max_tts_workers: maxTtsWorkers,
          max_render_workers: maxRenderWorkers,
          prefer_nvenc: preferNvenc,
          output_root: outputRoot,
        },
        publishing: {
          default_hashtags: defaultHashtags,
        },
      });
      setGeminiApiKeyInput("");
      hydrateFromDto(next);
      onSettingsSaved(next);
      setStatusMsg({
        kind: "ok",
        text: "Đã lưu toàn bộ cài đặt Studio (áp dụng tức thì cho các lô video mới).",
      });
    } catch (err) {
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Không thể lưu cài đặt.",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleClearGeminiKey = async () => {
    setSaving(true);
    setStatusMsg(null);
    try {
      const next = await updateStudioSettings({
        ai: { clear_gemini_api_key: true },
      });
      setGeminiApiKeyInput("");
      hydrateFromDto(next);
      onSettingsSaved(next);
      setStatusMsg({ kind: "ok", text: "Đã xóa Gemini API Key khỏi user_data/settings.json." });
    } catch (err) {
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Không thể xóa Gemini API Key.",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTestGemini = async () => {
    setTestingGemini(true);
    setGeminiTestMsg(null);
    try {
      const res = await testGeminiConnection({
        api_key: geminiApiKeyInput.trim() || undefined,
        model: geminiModel.trim() || undefined,
      });
      setGeminiTestMsg({ kind: "ok", text: res.message });
    } catch (err) {
      setGeminiTestMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Kiểm tra Gemini thất bại.",
      });
    } finally {
      setTestingGemini(false);
    }
  };

  const handleCloneFilePicked = async (file: File | null) => {
    if (!file) return;
    setUploadingSample(true);
    setStatusMsg(null);
    try {
      const saved = await uploadCloneSample(file);
      setVieneuCloneAudio(saved.path);
      setStatusMsg({
        kind: "ok",
        text: `Đã tải lên file giọng mẫu '${saved.filename}' và lưu đường dẫn cho VieNeu Clone.`,
      });
    } catch (err) {
      setStatusMsg({
        kind: "err",
        text: err instanceof Error ? err.message : "Không thể tải file âm thanh mẫu.",
      });
    } finally {
      setUploadingSample(false);
      if (sampleInputRef.current) sampleInputRef.current.value = "";
    }
  };

  const availableModels = useMemo(() => {
    const base = serverSettings?.ai.available_models || [
      "gemini-3.8-flash",
      "gemini-3-flash-preview",
      "gemini-3.1-flash-lite",
    ];
    return geminiModel && !base.includes(geminiModel) ? [geminiModel, ...base] : base;
  }, [serverSettings, geminiModel]);

  const isMac = serverSettings?.performance.hw_platform === "darwin";
  const hwAvail = Boolean(
    serverSettings?.performance.hw_encoder_available ?? serverSettings?.performance.nvenc_available
  );
  const hwToggleLabel = isMac
    ? "Ưu tiên tăng tốc phần cứng Apple VideoToolbox (h264_videotoolbox)"
    : "Ưu tiên mã hóa phần cứng NVIDIA NVENC (h264_nvenc)";
  const hwBadgeText = hwAvail
    ? isMac
      ? "Apple VideoToolbox Sẵn sàng"
      : "GPU NVIDIA NVENC Sẵn sàng"
    : isMac
      ? "CPU libx264 (Chưa bật VideoToolbox)"
      : "CPU libx264 (Không có NVENC)";

  return (
    <div className="col-stack">
      <section className="card">
        <div className="card-header" style={{ marginBottom: statusMsg ? 12 : 0, flexWrap: "wrap" }}>
          <div>
            <div className="card-title" style={{ fontSize: 16 }}>
              Cài Đặt Studio · AI, Giọng Đọc &amp; Kho Media
            </div>
            <div className="dim">
              Mọi thay đổi được lưu vào <code>user_data/settings.json</code> và áp dụng ngay cho các lô video mới.
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn"
              disabled={loading || saving}
              onClick={() => void loadAll()}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} />
              Tải lại
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={loading || saving}
              onClick={() => void handleSave()}
            >
              {saving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
              {saving ? "Đang lưu..." : "Lưu Toàn Bộ Cài Đặt"}
            </button>
          </div>
        </div>

        {statusMsg && (
          <div className={statusMsg.kind === "ok" ? "settings-alert-ok" : "alert-error"}>
            {statusMsg.text}
          </div>
        )}
      </section>

      <div className="settings-grid">
        {/* Card 1: Gemini AI, Concurrency & Hardware Acceleration */}
        <section className="card">
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div className="card-title">
              <Sparkles size={16} style={{ color: "var(--accent)" }} />
              Gemini AI, Đa Luồng &amp; Tăng Tốc
            </div>
            {serverSettings && (
              <span
                className={`settings-stat-pill ${
                  serverSettings.ai.has_gemini_api_key ? "ok" : "warn"
                }`}
              >
                {serverSettings.ai.has_gemini_api_key
                  ? `Đã cấu hình (${serverSettings.ai.gemini_api_key_masked}) · ${
                      serverSettings.ai.key_source === "env" ? ".env" : "settings.json"
                    }`
                  : "Chưa cấu hình Key"}
              </span>
            )}
          </div>

          <div className="form-grid">
            <div>
              <label className="field-label">
                <span>Gemini API Key (Teencode, OCR &amp; High CTR)</span>
                {serverSettings?.ai.key_source === "settings" && (
                  <button
                    type="button"
                    className="thumb-clear-link"
                    onClick={() => void handleClearGeminiKey()}
                  >
                    <Trash2 size={11} style={{ verticalAlign: "middle", marginRight: 3 }} />
                    Xóa Key đã lưu
                  </button>
                )}
              </label>
              <input
                type="password"
                className="input"
                autoComplete="off"
                value={geminiApiKeyInput}
                onChange={(e) => setGeminiApiKeyInput(e.target.value)}
                placeholder={
                  serverSettings?.ai.has_gemini_api_key
                    ? `Đang dùng ${serverSettings.ai.gemini_api_key_masked} — nhập key mới để thay đổi`
                    : "AIzaSy... (Google AI Studio)"
                }
              />
            </div>

            <div className="two-col">
              <div>
                <label className="field-label">
                  <span>Model chính</span>
                </label>
                <select
                  className="select"
                  value={geminiModel}
                  onChange={(e) => setGeminiModel(e.target.value)}
                >
                  {availableModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: "flex", alignItems: "flex-end" }}>
                <button
                  type="button"
                  className="btn"
                  style={{ width: "100%" }}
                  disabled={testingGemini}
                  onClick={() => void handleTestGemini()}
                >
                  {testingGemini ? <Loader2 size={14} className="spin" /> : <KeyRound size={14} />}
                  {testingGemini ? "Đang kiểm tra..." : "Kiểm tra kết nối Gemini"}
                </button>
              </div>
            </div>

            {geminiTestMsg && (
              <div className={geminiTestMsg.kind === "ok" ? "settings-alert-ok" : "alert-error"}>
                {geminiTestMsg.text}
              </div>
            )}

            <div className="settings-subbox">
              <div className="field-label" style={{ marginBottom: 10, flexWrap: "wrap", gap: 6 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <Cpu size={14} style={{ color: "var(--accent)" }} />
                  Đa Luồng Xử Lý &amp; Tăng Tốc Phần Cứng
                </span>
                {serverSettings && (
                  <span className={`settings-stat-pill ${hwAvail ? "ok" : ""}`}>
                    {hwBadgeText}
                  </span>
                )}
              </div>

              <div className="form-grid" style={{ gap: 10 }}>
                <div className="settings-workers-grid">
                  <div>
                    <label className="field-label">
                      <span>Luồng Cào Threads</span>
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={6}
                      className="input"
                      value={maxScrapeWorkers}
                      onChange={(e) =>
                        setMaxScrapeWorkers(Math.max(1, Math.min(6, Number(e.target.value) || 2)))
                      }
                    />
                  </div>
                  <div>
                    <label className="field-label">
                      <span>Luồng Gemini AI</span>
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={12}
                      className="input"
                      value={maxAiWorkers}
                      onChange={(e) =>
                        setMaxAiWorkers(Math.max(1, Math.min(12, Number(e.target.value) || 4)))
                      }
                    />
                  </div>
                  <div>
                    <label className="field-label">
                      <span>Luồng Voice TTS</span>
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={12}
                      className="input"
                      value={maxTtsWorkers}
                      onChange={(e) =>
                        setMaxTtsWorkers(Math.max(1, Math.min(12, Number(e.target.value) || 4)))
                      }
                    />
                  </div>
                  <div>
                    <label className="field-label">
                      <span>Luồng Ghép FFmpeg</span>
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={6}
                      className="input"
                      value={maxRenderWorkers}
                      onChange={(e) =>
                        setMaxRenderWorkers(Math.max(1, Math.min(6, Number(e.target.value) || 2)))
                      }
                    />
                  </div>
                </div>

                <div>
                  <label className="field-label">
                    <span>Thư mục lưu Video xuất ra</span>
                  </label>
                  <input
                    type="text"
                    className="input"
                    value={outputRoot}
                    onChange={(e) => setOutputRoot(e.target.value)}
                  />
                </div>

                <label className="gen-check-row" style={{ paddingTop: 2 }}>
                  <input
                    type="checkbox"
                    checked={preferNvenc}
                    onChange={(e) => setPreferNvenc(e.target.checked)}
                  />
                  <span>{hwToggleLabel}</span>
                </label>
              </div>
            </div>
          </div>
        </section>

        {/* Card 3: Media Folders & Defaults */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <FolderOpen size={16} style={{ color: "var(--accent)" }} />
              Kho Nguồn Video, Nhạc Nền &amp; SFX
            </div>
          </div>

          <div className="form-grid">
            <div>
              <label className="field-label">
                <span>Thư mục Video Nền 9:16</span>
                <FolderBadge stats={serverSettings?.media.stats.bg_video} />
              </label>
              <input
                type="text"
                className="input"
                value={bgVideoDir}
                onChange={(e) => setBgVideoDir(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Thư mục Video Phụ (Meme / Anime / Gameplay)</span>
                <FolderBadge stats={serverSettings?.media.stats.sub_video} />
              </label>
              <input
                type="text"
                className="input"
                value={subVideoDir}
                onChange={(e) => setSubVideoDir(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Thư mục Nhạc Nền (BGM)</span>
                <FolderBadge stats={serverSettings?.media.stats.bgm} />
              </label>
              <input
                type="text"
                className="input"
                value={bgmDir}
                onChange={(e) => setBgmDir(e.target.value)}
              />
            </div>

            <div>
              <label className="field-label">
                <span>Thư mục Hiệu Ứng Chuyển Cảnh (SFX)</span>
                <FolderBadge stats={serverSettings?.media.stats.sfx} />
              </label>
              <input
                type="text"
                className="input"
                value={sfxDir}
                onChange={(e) => setSfxDir(e.target.value)}
              />
            </div>

            <div className="two-col">
              <div>
                <label className="field-label">
                  <span>Nhạc nền mặc định (%)</span>
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  className="input"
                  value={bgmVolumePct}
                  onChange={(e) =>
                    setBgmVolumePct(Math.max(0, Math.min(100, Number(e.target.value) || 0)))
                  }
                />
              </div>
              <div>
                <label className="field-label">
                  <span>SFX mặc định (%)</span>
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  className="input"
                  value={sfxVolumePct}
                  onChange={(e) =>
                    setSfxVolumePct(Math.max(0, Math.min(100, Number(e.target.value) || 0)))
                  }
                />
              </div>
            </div>
          </div>
        </section>

        {/* Card 2: AI Voice Studio & Cloning */}
        <section className="card settings-card-full">
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div className="card-title">
              <Mic size={16} style={{ color: "var(--accent)" }} />
              Phòng Thu Giọng Đọc AI &amp; Nhân Bản Giọng (Clone 3–8s)
            </div>
            <span className="settings-stat-pill ok">
              {effectiveSelectedVoices.length} giọng đang bật
            </span>
          </div>

          <div className="settings-voice-layout">
            {/* Left column: Assign Mode + Speed + VieNeu Clone */}
            <div className="form-grid">
              <div className="two-col">
                <div>
                  <label className="field-label">
                    <span>Cách phối giọng</span>
                  </label>
                  <select
                    className="select"
                    value={voiceAssignMode}
                    onChange={(e) => setVoiceAssignMode(e.target.value as VoiceAssignMode)}
                  >
                    <option value="random">Ngẫu nhiên theo tác giả</option>
                    <option value="single">1 giọng duy nhất (Kể chuyện)</option>
                  </select>
                </div>

                <div>
                  <label className="field-label">
                    <span>Tốc độ đọc mặc định</span>
                  </label>
                  <input
                    type="number"
                    min={0.7}
                    max={1.8}
                    step={0.05}
                    className="input"
                    value={voiceSpeed}
                    onChange={(e) =>
                      setVoiceSpeed(Math.max(0.7, Math.min(1.8, Number(e.target.value) || 1.2)))
                    }
                  />
                </div>
              </div>

              <div className="stage-hint-note">
                {voiceAssignMode === "random"
                  ? "Mỗi tài khoản Threads (bài gốc và các bình luận của chính họ) luôn giữ chung 1 giọng xuyên suốt video; người khác vào bình luận sẽ được gán giọng riêng ổn định."
                  : "Toàn bộ các đoạn trong video sẽ sử dụng duy nhất 1 giọng đầu tiên trong danh sách đã chọn — phù hợp video kể chuyện hoặc review."}
              </div>

              <div className="settings-subbox">
                <div className="field-label" style={{ marginBottom: 8, flexWrap: "wrap", gap: 6 }}>
                  <span>Nhân bản giọng đọc riêng (VieNeu-TTS Instant Clone 3–8s)</span>
                  <span
                    className={`settings-stat-pill ${
                      vieneuAvailable ? "ok" : "warn"
                    }`}
                  >
                    {vieneuInstalled
                      ? "Đã cài SDK vieneu"
                      : vieneuEndpoint.trim()
                        ? "Dùng VieNeu HTTP Server"
                        : "Chưa cài vieneu"}
                  </span>
                </div>

                <div className="form-grid" style={{ gap: 8 }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <input
                      type="text"
                      className="input"
                      value={vieneuCloneAudio}
                      onChange={(e) => setVieneuCloneAudio(e.target.value)}
                      placeholder="Đường dẫn file âm thanh mẫu (.wav/.mp3) hoặc bấm Tải file lên..."
                    />
                    <input
                      ref={sampleInputRef}
                      type="file"
                      accept=".wav,.mp3,.flac,.m4a,.ogg"
                      style={{ display: "none" }}
                      onChange={(e) => void handleCloneFilePicked(e.target.files?.[0] ?? null)}
                    />
                    <button
                      type="button"
                      className="btn"
                      style={{ flexShrink: 0 }}
                      disabled={uploadingSample}
                      onClick={() => sampleInputRef.current?.click()}
                    >
                      {uploadingSample ? (
                        <Loader2 size={14} className="spin" />
                      ) : (
                        <Upload size={14} />
                      )}
                      Tải file mẫu
                    </button>
                  </div>

                  <input
                    type="text"
                    className="input"
                    value={vieneuCloneText}
                    onChange={(e) => setVieneuCloneText(e.target.value)}
                    placeholder="Nội dung chữ nói chính xác trong file mẫu 3–8s (Reference Transcript)..."
                  />

                  <div className="two-col">
                    <input
                      type="text"
                      className="input"
                      value={vieneuEndpoint}
                      onChange={(e) => setVieneuEndpoint(e.target.value)}
                      placeholder="VieNeu HTTP Server (VD: http://127.0.0.1:8000)"
                    />
                    <input
                      type="text"
                      className="input"
                      value={capcutDeviceJson}
                      onChange={(e) => setCapcutDeviceJson(e.target.value)}
                      placeholder="CapCut device.json (Tuỳ chọn)"
                    />
                  </div>
                </div>
              </div>
            </div>

            {/* Right column: Multi-select Voice Pool + Inline Audition Text + Per-Voice Speaker Icon */}
            <div
              className="settings-subbox"
              style={{ display: "flex", flexDirection: "column", gap: 10 }}
            >
              <div className="field-label" style={{ marginBottom: 0, flexWrap: "wrap", gap: 6 }}>
                <span>Bộ giọng phối hợp trong video ({effectiveSelectedVoices.length} đã chọn)</span>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setSelectedVoices(DEFAULT_VOICE_POOL)}
                  >
                    Mặc định
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setSelectedVoices(
                        voices
                          .filter((v) => isFemaleVoice(v) && (vieneuAvailable || v.provider !== "vieneu"))
                          .map((v) => v.full_id)
                      )
                    }
                  >
                    Chỉ giọng Nữ
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setSelectedVoices(
                        voices
                          .filter(
                            (v) =>
                              !isFemaleVoice(v) &&
                              v.raw_voice !== "__clone__" &&
                              (vieneuAvailable || v.provider !== "vieneu")
                          )
                          .map((v) => v.full_id)
                      )
                    }
                  >
                    Chỉ giọng Nam
                  </button>
                </div>
              </div>

              <div className="input-icon-wrap">
                <Search size={14} className="input-icon-left" />
                <input
                  type="text"
                  className="input input-with-left-icon"
                  value={voiceSearch}
                  onChange={(e) => setVoiceSearch(e.target.value)}
                  placeholder="Tìm nhanh theo tên giọng hoặc mã giọng..."
                />
              </div>

              <div>
                <label className="field-label" style={{ marginBottom: 4 }}>
                  <span>Câu thoại nghe thử (bấm icon loa ở từng giọng)</span>
                </label>
                <input
                  type="text"
                  className="input"
                  value={auditionText}
                  onChange={(e) => setAuditionText(e.target.value)}
                  placeholder={DEFAULT_AUDITION_TEXT}
                />
              </div>

              <div className="voice-pool-list">
                {(["capcut", "edge", "vieneu"] as const).map((grpKey) => {
                  const items = groupedVoices[grpKey];
                  if (items.length === 0) return null;
                  const isVieneuGroup = grpKey === "vieneu";
                  const groupDisabled = isVieneuGroup && !vieneuAvailable;
                  const title =
                    grpKey === "capcut"
                      ? "CapCut Neural"
                      : grpKey === "edge"
                        ? "Microsoft Edge"
                        : "VieNeu-TTS & Clone";
                  return (
                    <div key={grpKey} className="voice-group-block">
                      <div className="voice-group-header">
                        <span className="voice-group-title">{title}</span>
                        {groupDisabled && (
                          <span className="voice-group-disabled-hint">
                            Chưa cài vieneu / HTTP Server — tạm khóa
                          </span>
                        )}
                      </div>
                      <div className="voice-pool-grid">
                        {items.map((v) => {
                          const checked = !groupDisabled && selectedVoices.includes(v.full_id);
                          const isLoadingThis = loadingVoiceId === v.full_id;
                          const isPlayingThis = playingVoiceId === v.full_id;
                          return (
                            <div
                              key={v.full_id}
                              className={`voice-item-chip ${checked ? "selected" : ""} ${
                                groupDisabled ? "disabled" : ""
                              }`}
                            >
                              <label className="voice-item-label">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  disabled={groupDisabled}
                                  onChange={() => toggleVoice(v.full_id)}
                                />
                                <span className="voice-item-name" title={v.display_name}>
                                  {v.display_name}
                                </span>
                              </label>
                              <button
                                type="button"
                                className={`voice-speaker-btn ${
                                  isPlayingThis ? "playing" : ""
                                }`}
                                disabled={groupDisabled}
                                onClick={() => void handleToggleVoicePreview(v.full_id)}
                                title={
                                  groupDisabled
                                    ? "Cài vieneu hoặc cấu hình VieNeu HTTP Server để nghe thử"
                                    : isPlayingThis
                                      ? "Dừng nghe thử"
                                      : `Nghe thử ${v.display_name}`
                                }
                                aria-label={
                                  isPlayingThis
                                    ? `Dừng nghe thử ${v.display_name}`
                                    : `Nghe thử ${v.display_name}`
                                }
                              >
                                {isLoadingThis ? (
                                  <Loader2 size={13} className="spin" />
                                ) : isPlayingThis ? (
                                  <Square size={12} />
                                ) : (
                                  <Volume2 size={13} />
                                )}
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>

        {/* Publishing Default Hashtags Card */}
        <section className="card" style={{ gridColumn: "1 / -1" }}>
          <div className="card-header">
            <div className="card-title">
              <Hash size={17} style={{ color: "#fbbf24" }} />
              Hashtag Mặc Định (Cấu hình Đăng bài)
            </div>
            <span className="dim">
              {defaultHashtags.length} hashtag mặc định
            </span>
          </div>
          <div className="card-body">
            <label className="field-label" htmlFor="studio-default-hashtags">
              <span>Danh sách Hashtag mặc định (nhấn Enter hoặc dấu phẩy để thêm)</span>
              <span className="dim">Hiển thị đầu tiên với chip màu vàng ở trang Đăng bài</span>
            </label>
            <HashtagInput
              id="studio-default-hashtags"
              tags={defaultHashtags}
              onChange={setDefaultHashtags}
              variant="amber"
              placeholder="shorts, viral, xuhuong..."
            />
            <div className="dim" style={{ marginTop: 6 }}>
              Các hashtag này sẽ tự động hiển thị đầu tiên tại ô Hashtag ở giao diện Nội dung &amp;
              Cấu hình Đăng bài (có thể bấm × gỡ tạm cho từng video, và tự động lọc trùng với hashtag
              riêng của video).
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
