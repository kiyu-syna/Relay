import { Check, Eye, EyeOff, FlaskConical, Lock, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../../shared/api/client";
import { AI_PROVIDERS, type AiProviderId } from "../../shared/aiProviders";
import { useI18n } from "../../shared/i18n";

type TranslationConfig = {
  provider: string;
  model: string;
  endpoint: string;
  has_key: boolean;
};

export default function TranslationApiSection() {
  const { l } = useI18n();
  const [provider, setProvider] = useState<AiProviderId>("gemini");
  const [model, setModel] = useState(AI_PROVIDERS[0].defaultModel);
  const [endpoint, setEndpoint] = useState(AI_PROVIDERS[0].endpoint);
  const [apiKey, setApiKey] = useState("");
  const [hasKey, setHasKey] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [busy, setBusy] = useState<"" | "save" | "test">("");
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const meta = AI_PROVIDERS.find((item) => item.id === provider) || AI_PROVIDERS[0];

  useEffect(() => {
    void request<TranslationConfig>("/api/translation/config")
      .then((saved) => {
        const known = AI_PROVIDERS.find((item) => item.id === saved.provider);
        if (!known || !saved.model) return;
        setProvider(known.id);
        setModel(saved.model);
        setEndpoint(saved.endpoint || known.endpoint);
        setHasKey(saved.has_key);
      })
      .catch(() => undefined);
  }, []);

  function chooseProvider(id: AiProviderId) {
    const next = AI_PROVIDERS.find((item) => item.id === id) || AI_PROVIDERS[0];
    setProvider(next.id);
    setModel(next.defaultModel);
    setEndpoint(next.endpoint);
    setMessage(null);
  }

  async function save(): Promise<boolean> {
    setBusy("save");
    setMessage(null);
    try {
      const saved = await request<TranslationConfig>("/api/translation/config", {
        method: "PUT",
        body: { provider, model: model.trim() || meta.defaultModel, endpoint: endpoint.trim(), api_key: apiKey.trim() },
      });
      setHasKey(saved.has_key);
      setApiKey("");
      setMessage({ tone: "ok", text: l("Đã lưu cấu hình API.", "API settings saved.", "API 设置已保存。") });
      return true;
    } catch (caught) {
      setMessage({ tone: "error", text: caught instanceof Error ? caught.message : String(caught) });
      return false;
    } finally {
      setBusy("");
    }
  }

  async function test() {
    if (!(await save())) return;
    setBusy("test");
    try {
      const result = await request<{ translated: string }>("/api/translation/test", {
        method: "POST",
        body: {},
      });
      setMessage({
        tone: "ok",
        text: l("Kết nối thành công. Bản dịch thử: ", "Connected. Sample translation: ", "连接成功。试译：") + result.translated,
      });
    } catch (caught) {
      setMessage({ tone: "error", text: caught instanceof Error ? caught.message : String(caught) });
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="form-section">
      <h3>{l("API AI", "AI API", "AI API")}</h3>
      <p className="settings-help">
        {l(
          "Dùng để tự dịch mô tả của hồ sơ và để tạo mô tả AI trong Trung tâm đăng.",
          "Used to auto-translate Profile captions and to create AI captions in the Publish Center.",
          "用于自动翻译配置文件文案，以及在发布中心生成 AI 文案。",
        )}
      </p>
      <div className="ai-api-field">
        <span>{l("Nhà cung cấp", "Provider", "提供商")}</span>
        <div className="ai-provider-grid">
          {AI_PROVIDERS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`ai-provider-chip ${provider === item.id ? "selected" : ""}`}
              onClick={() => chooseProvider(item.id)}
            >
              {item.name}
              {provider === item.id && <Check size={12} />}
            </button>
          ))}
        </div>
      </div>
      <div className="ai-api-field">
        <span>{l("Tên model", "Model name", "模型名称")}</span>
        {meta.models.length > 0 && (
          <div className="ai-model-picks">
            {meta.models.map((name) => (
              <button
                key={name}
                type="button"
                className={`ai-model-pill ${model === name ? "active" : ""}`}
                onClick={() => setModel(name)}
              >
                {name}
              </button>
            ))}
          </div>
        )}
        <input value={model} onChange={(event) => setModel(event.target.value)} placeholder={meta.defaultModel} spellCheck={false} />
      </div>
      <div className="ai-api-field">
        <div className="ai-api-label-row">
          <span>API key</span>
          {meta.apiKeyUrl && (
            <a href={meta.apiKeyUrl} target="_blank" rel="noreferrer">
              {l("Lấy API key", "Get API key", "获取 API 密钥")}
            </a>
          )}
        </div>
        <div className="ai-api-key-row">
          <input
            type={showKey ? "text" : "password"}
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
            placeholder={
              hasKey
                ? l("Đã cấu hình, dán để thay thế key cũ", "Configured. Paste to replace the old key", "已配置，粘贴以替换旧密钥")
                : meta.apiKeyPlaceholder
            }
            autoComplete="off"
            spellCheck={false}
          />
          <button type="button" className="icon-button" onClick={() => setShowKey(!showKey)} title={showKey ? l("Ẩn", "Hide", "隐藏") : l("Hiện", "Show", "显示")}>
            {showKey ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
        </div>
      </div>
      {(provider === "custom" || endpoint !== meta.endpoint) && (
        <div className="ai-api-field">
          <span>API endpoint</span>
          <input
            value={endpoint}
            onChange={(event) => setEndpoint(event.target.value)}
            placeholder="https://api.openai.com/v1/chat/completions"
            spellCheck={false}
          />
        </div>
      )}
      <p className="ai-api-secure">
        <Lock size={12} />
        {l(
          "API key được mã hóa bằng Windows DPAPI và chỉ lưu trên máy này.",
          "The API key is encrypted with Windows DPAPI and stored only on this device.",
          "API 密钥使用 Windows DPAPI 加密，仅保存在本设备。",
        )}
      </p>
      {message && <p className={message.tone === "ok" ? "success-text" : "danger-text"}>{message.text}</p>}
      <div className="ai-api-actions">
        <button className="secondary-button" disabled={busy !== "" || (!hasKey && !apiKey.trim())} onClick={() => void test()}>
          <FlaskConical size={15} />
          {busy === "test" ? l("Đang thử", "Testing", "测试中") : l("Lưu & thử dịch", "Save & test", "保存并试译")}
        </button>
        <button className="primary-button" disabled={busy !== ""} onClick={() => void save()}>
          <Save size={15} />
          {busy === "save" ? l("Đang lưu", "Saving", "保存中") : l("Lưu API", "Save API", "保存 API")}
        </button>
      </div>
    </section>
  );
}
