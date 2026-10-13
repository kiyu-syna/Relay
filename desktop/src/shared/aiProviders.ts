export type AiProviderId = "gemini" | "openai" | "deepseek" | "anthropic" | "groq" | "openrouter" | "custom";

export type AiProvider = {
  id: AiProviderId;
  name: string;
  defaultModel: string;
  models: string[];
  endpoint: string;
  apiKeyUrl: string;
  apiKeyPlaceholder: string;
};

// OpenAI-compatible chat/completions endpoints.
export const AI_PROVIDERS: AiProvider[] = [
  {
    id: "gemini",
    name: "Google Gemini",
    defaultModel: "gemini-3.8-flash",
    models: ["gemini-3.8-flash", "gemini-3.5-flash"],
    endpoint: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    apiKeyUrl: "https://aistudio.google.com/app/apikey",
    apiKeyPlaceholder: "AIzaSy...",
  },
  {
    id: "openai",
    name: "OpenAI",
    defaultModel: "gpt-5.6-luna",
    models: ["gpt-5.6-luna", "gpt-5.6-terra", "gpt-5.5"],
    endpoint: "https://api.openai.com/v1/chat/completions",
    apiKeyUrl: "https://platform.openai.com/api-keys",
    apiKeyPlaceholder: "sk-proj-...",
  },
  {
    id: "deepseek",
    name: "DeepSeek",
    defaultModel: "deepseek-flash",
    models: ["deepseek-flash", "deepseek-v4-pro"],
    endpoint: "https://api.deepseek.com/chat/completions",
    apiKeyUrl: "https://platform.deepseek.com/api_keys",
    apiKeyPlaceholder: "sk-...",
  },
  {
    id: "anthropic",
    name: "Claude",
    defaultModel: "claude-haiku-5-5",
    models: ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
    endpoint: "https://api.anthropic.com/v1/chat/completions",
    apiKeyUrl: "https://console.anthropic.com/settings/keys",
    apiKeyPlaceholder: "sk-ant-...",
  },
  {
    id: "groq",
    name: "Groq",
    defaultModel: "openai/gpt-oss-120b",
    models: ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"],
    endpoint: "https://api.groq.com/openai/v1/chat/completions",
    apiKeyUrl: "https://console.groq.com/keys",
    apiKeyPlaceholder: "gsk_...",
  },
  {
    id: "openrouter",
    name: "OpenRouter",
    defaultModel: "google/gemini-3.8-flash",
    models: ["google/gemini-3.8-flash", "openai/gpt-5.6-luna", "anthropic/claude-sonnet-4.6"],
    endpoint: "https://openrouter.ai/api/v1/chat/completions",
    apiKeyUrl: "https://openrouter.ai/keys",
    apiKeyPlaceholder: "sk-or-v1-...",
  },
  {
    id: "custom",
    name: "Tùy chỉnh",
    defaultModel: "custom-model",
    models: [],
    endpoint: "",
    apiKeyUrl: "",
    apiKeyPlaceholder: "sk-...",
  },
];
