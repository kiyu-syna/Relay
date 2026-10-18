import { Clapperboard } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../../shared/api/client";
import { StatusPill } from "../../shared/components/Common";
import { useI18n } from "../../shared/i18n";
import type { ProfileConfig } from "../../shared/types/profiles";

type ProcessorStatus = {
  online: boolean;
  name: string;
  presets: Array<{ id: string; name: string }>;
  queued: number;
  running: number;
};

/** The id that means "whatever settings the processor used last". */
const LAST_USED = "__last_used__";

export function ProcessingSection({ profile, onChange }: { profile: ProfileConfig; onChange(patch: Partial<ProfileConfig>): void }) {
  const { l } = useI18n();
  const [status, setStatus] = useState<ProcessorStatus | null>(null);

  useEffect(() => {
    let active = true;
    const refresh = () =>
      void request<ProcessorStatus>("/api/processing/status")
        .then((next) => active && setStatus(next))
        .catch(() => undefined);
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const processing = profile.processing || {};
  const enabled = processing.enabled === true;
  const presetId = processing.preset_id || LAST_USED;
  const presets = status?.presets || [];
  const known = presetId === LAST_USED || presets.some((preset) => preset.id === presetId);

  function change(patch: Partial<NonNullable<ProfileConfig["processing"]>>) {
    onChange({ processing: { enabled, preset_id: processing.preset_id || "", preset_name: processing.preset_name || "", ...patch } });
  }

  function choosePreset(id: string) {
    const preset = presets.find((entry) => entry.id === id);
    change({ preset_id: id === LAST_USED ? "" : id, preset_name: preset?.name || "" });
  }

  return (
    <section className="form-section">
      <div className="form-section-title">
        <div className="profile-section-heading">
          <span>
            <Clapperboard size={18} />
          </span>
          <div>
            <h3>{l("Xử lý video", "Video processing", "视频处理")}</h3>
            <p>
              {l(
                "Video tải về được dịch, lồng tiếng và che chữ bằng DynaCut trước khi đăng",
                "Downloaded videos are translated, dubbed and cleaned by DynaCut before they are published",
                "下载的视频先经 DynaCut 翻译、配音并遮盖原字幕，再发布",
              )}
            </p>
          </div>
        </div>
        {enabled && (
          <StatusPill
            text={
              status?.online
                ? l("DynaCut đã kết nối", "DynaCut connected", "DynaCut 已连接")
                : l("DynaCut chưa kết nối", "DynaCut not connected", "DynaCut 未连接")
            }
            tone={status?.online ? "success" : "warning"}
          />
        )}
      </div>
      <label className="switch-row">
        <input type="checkbox" checked={enabled} onChange={(event) => change({ enabled: event.target.checked })} />
        <span>{l("Xử lý video bằng DynaCut trước khi đăng", "Process videos with DynaCut before publishing", "发布前使用 DynaCut 处理视频")}</span>
      </label>
      {enabled && (
        <div className="form-grid">
          <label>
            <span>{l("Cài đặt xử lý", "Processing preset", "处理预设")}</span>
            <select value={presetId} onChange={(event) => choosePreset(event.target.value)}>
              <option value={LAST_USED}>{l("Cài đặt Tự động hóa gần nhất", "Last Automation settings", "最近的自动化设置")}</option>
              {!known && <option value={presetId}>{processing.preset_name || presetId}</option>}
              {presets.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name}
                </option>
              ))}
            </select>
          </label>
          <p className="captions-manager-hint full">
            {l(
              "Cài đặt được tạo và đặt tên trong DynaCut. Bước duyệt phụ đề bị bỏ qua khi chạy tự động; video chỉ được đăng sau khi xử lý xong.",
              "Presets are created and named in DynaCut. Subtitle review is skipped on automatic runs; a video is published only after processing is done.",
              "预设在 DynaCut 中创建并命名。自动运行时会跳过字幕审核；视频处理完成后才会发布。",
            )}
          </p>
        </div>
      )}
    </section>
  );
}
