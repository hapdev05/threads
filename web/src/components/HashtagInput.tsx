import { useMemo, useState } from "react";

export type HashtagChipVariant = "default" | "amber" | "green";

interface HashtagInputProps {
  tags: string[];
  onChange: (next: string[]) => void;
  variant?: HashtagChipVariant;
  pinnedTags?: string[];
  pinnedVariant?: HashtagChipVariant;
  onRemovePinnedTag?: (tag: string) => void;
  placeholder?: string;
  id?: string;
}

function chipClass(variant: HashtagChipVariant): string {
  if (variant === "amber") return "tag-chip tag-chip-amber";
  if (variant === "green") return "tag-chip tag-chip-green";
  return "tag-chip";
}

function cleanToken(raw: string): string {
  return raw.trim().replace(/^#+/, "").trim();
}

export function canonicalHashtagKey(raw: string): string {
  const cleaned = cleanToken(raw).toLowerCase().replace(/[\s_-]+/g, "");
  // Treat common English singular/plural pairs (e.g. #short vs #shorts) as duplicates
  if (cleaned.length > 4 && /^[a-z0-9]+s$/.test(cleaned)) {
    return cleaned.slice(0, -1);
  }
  return cleaned;
}

export function HashtagInput({
  tags,
  onChange,
  variant = "default",
  pinnedTags = [],
  pinnedVariant = "amber",
  onRemovePinnedTag,
  placeholder = "shorts, threads, tam_su...",
  id,
}: HashtagInputProps) {
  const [draft, setDraft] = useState("");

  // Dedupe pinned tags by canonical key
  const normalizedPinned = useMemo(() => {
    const out: string[] = [];
    const seen = new Set<string>();
    for (const raw of pinnedTags) {
      const t = cleanToken(raw);
      if (!t) continue;
      const key = canonicalHashtagKey(t);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(t);
    }
    return out;
  }, [pinnedTags]);

  const pinnedSet = useMemo(
    () => new Set(normalizedPinned.map((t) => canonicalHashtagKey(t))),
    [normalizedPinned]
  );

  // Filter out any editable tag that duplicates an active pinned tag (default tag wins)
  const visibleTags = useMemo(() => {
    const out: string[] = [];
    const seen = new Set<string>(pinnedSet);
    for (const raw of tags) {
      const t = cleanToken(raw);
      if (!t) continue;
      const key = canonicalHashtagKey(t);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(t);
    }
    return out;
  }, [tags, pinnedSet]);

  const commitDraft = () => {
    if (!draft.trim()) {
      setDraft("");
      return;
    }
    const parts = draft
      .split(",")
      .map(cleanToken)
      .filter(Boolean);
    if (parts.length === 0) {
      setDraft("");
      return;
    }
    const seen = new Set<string>([
      ...Array.from(pinnedSet),
      ...visibleTags.map((t) => canonicalHashtagKey(t)),
    ]);
    const next = [...visibleTags];
    for (const p of parts) {
      const key = canonicalHashtagKey(p);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      next.push(p);
    }
    onChange(next);
    setDraft("");
  };

  return (
    <div className="tag-input-box">
      {normalizedPinned.map((tag) => (
        <span
          key={`pinned:${tag.toLowerCase()}`}
          className={chipClass(pinnedVariant)}
          title="Hashtag mặc định từ Cài đặt Studio"
        >
          #{tag}
          {onRemovePinnedTag && (
            <button
              type="button"
              onClick={() => onRemovePinnedTag(tag)}
              aria-label={`Gỡ tạm hashtag mặc định ${tag}`}
            >
              ×
            </button>
          )}
        </span>
      ))}

      {visibleTags.map((tag) => (
        <span key={`tag:${tag.toLowerCase()}`} className={chipClass(variant)}>
          #{tag}
          <button
            type="button"
            onClick={() =>
              onChange(visibleTags.filter((t) => t.toLowerCase() !== tag.toLowerCase()))
            }
            aria-label={`Xóa ${tag}`}
          >
            ×
          </button>
        </span>
      ))}

      <input
        id={id}
        className="tag-raw-input"
        placeholder={placeholder}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            commitDraft();
          } else if (e.key === "Backspace" && !draft && visibleTags.length > 0) {
            onChange(visibleTags.slice(0, -1));
          }
        }}
        onBlur={() => commitDraft()}
      />
    </div>
  );
}
