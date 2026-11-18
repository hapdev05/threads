import { useEffect, useState } from "react";

interface ChannelAvatarProps {
  name: string;
  avatarUrl?: string;
  platform?: string;
  size?: number;
}

const FALLBACK_PALETTES = [
  "linear-gradient(135deg, #2563eb, #06b6d4)",
  "linear-gradient(135deg, #dc2626, #f97316)",
  "linear-gradient(135deg, #059669, #14b8a6)",
  "linear-gradient(135deg, #7c3aed, #ec4899)",
  "linear-gradient(135deg, #d97706, #eab308)",
];

function extractInitials(name: string): string {
  const clean = (name || "?").trim().replace(/^@+/, "");
  if (!clean) return "?";
  const words = clean.split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[words.length - 1][0]}`.toUpperCase();
  }
  return clean.slice(0, 2).toUpperCase();
}

function pickPalette(name: string, platform?: string): string {
  if (platform === "youtube") return "linear-gradient(135deg, #dc2626, #ef4444)";
  if (platform === "tiktok") return "linear-gradient(135deg, #0891b2, #2563eb)";
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0;
  }
  return FALLBACK_PALETTES[Math.abs(hash) % FALLBACK_PALETTES.length];
}

export function ChannelAvatar({
  name,
  avatarUrl,
  platform,
  size = 34,
}: ChannelAvatarProps) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [avatarUrl]);

  const showImg = Boolean(avatarUrl && avatarUrl.trim() && !failed);

  return (
    <span
      className="channel-avatar"
      style={{
        width: size,
        height: size,
        fontSize: Math.max(11, Math.round(size * 0.36)),
        background: showImg ? "var(--bg-elevated)" : pickPalette(name, platform),
      }}
      aria-hidden="true"
    >
      {showImg ? (
        <img
          src={avatarUrl}
          alt=""
          referrerPolicy="no-referrer"
          loading="lazy"
          onError={() => setFailed(true)}
        />
      ) : (
        <span>{extractInitials(name)}</span>
      )}
    </span>
  );
}
