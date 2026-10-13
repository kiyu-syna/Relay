// Stable translation keys used by shared application chrome.
export type CatalogMessage = Readonly<Record<"vi" | "en" | "zh", string>>;

export const messages = {
  "app.startup.failed": {
    vi: "Không thể khởi động Relay",
    en: "Cannot start Relay",
    zh: "无法启动 Relay",
  },
} as const satisfies Record<string, CatalogMessage>;

export type MessageId = keyof typeof messages;
