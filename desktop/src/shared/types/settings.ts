export type AppSettings = {
  BROWSER_HEADLESS?: boolean;
  LOGIN_CHECK_ENABLED?: boolean;
  LOGIN_CHECK_INTERVAL_MINUTES?: number;
  API_URL?: string;
  MAX_CONCURRENT_DOWNLOADS?: number;
  MAX_CONCURRENT_FFMPEG?: number;
  MAX_CONCURRENT_UPLOADS?: number;
  UI_THEME?: "system" | "light" | "dark";
  UI_LANGUAGE?: "vi" | "en" | "zh" | "zh-TW";
};
