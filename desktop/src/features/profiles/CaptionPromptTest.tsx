import { Sparkles } from "lucide-react";
import { useState } from "react";
import { request } from "../../shared/api/client";
import { useI18n } from "../../shared/i18n";

/** Runs the caption prompt once through the same AI call publishing uses and shows what comes back. */
export default function CaptionPromptTest({ prompt }: { prompt: string }) {
  const { l } = useI18n();
  const [busy, setBusy] = useState(false);
  const [output, setOutput] = useState("");
  const [error, setError] = useState("");

  async function run() {
    setBusy(true);
    setError("");
    try {
      const result = await request<{ caption: string }>("/api/assistant/captions/test-prompt", {
        method: "POST",
        body: { prompt },
      });
      setOutput(result.caption);
    } catch (caught) {
      setOutput("");
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="prompt-test">
      <button type="button" className="secondary-button" disabled={busy || !prompt.trim()} onClick={() => void run()}>
        <Sparkles size={14} />
        {busy ? l("Đang tạo...", "Generating...", "生成中...") : l("Test prompt", "Test prompt", "测试提示词")}
      </button>
      {error && <div className="action-error">{error}</div>}
      {output && (
        <div className="prompt-test-output">
          <small>{l("Kết quả (mỗi lần chạy sẽ khác)", "Output (differs every run)", "输出（每次不同）")}</small>
          <pre>{output}</pre>
        </div>
      )}
    </div>
  );
}
