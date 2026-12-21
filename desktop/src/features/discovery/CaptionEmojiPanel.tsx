import EmojiPicker from "emoji-picker-react";
import vietnamese from "emoji-picker-react/data/emojis-vi";
import { useI18n } from "../../shared/i18n";

export default function CaptionEmojiPanel({ onSelect }: { onSelect(emoji: string): void }) {
  const { language, l } = useI18n();
  return (
    <EmojiPicker
      emojiStyle="native"
      colorScheme={document.documentElement.dataset.theme === "light" ? "light" : "dark"}
      emojiData={language === "vi" ? vietnamese : undefined}
      width="100%"
      height="100%"
      previewConfig={{ showPreview: false }}
      searchPlaceholder={l("Tìm emoji…", "Search emoji…", "搜索表情…")}
      onEmojiClick={({ emoji }) => onSelect(emoji)}
    />
  );
}
