import { EyeOff, Monitor } from "lucide-react";
import { useI18n } from "../../../shared/i18n";
import type { BrowserRunMode } from "../types";

interface RunModeSwitchProps {
  profileId: string;
  headless: boolean;
  disabled?: boolean;
  onChange(mode: BrowserRunMode): void;
}

/** Compact headless / visible-window switch for the Profile toolbar. */
export default function RunModeSwitch({ profileId, headless, disabled, onChange }: RunModeSwitchProps) {
  const { l } = useI18n();
  const options: Array<{ mode: BrowserRunMode; label: string; hint: string; icon: typeof Monitor }> = [
    {
      mode: "headless",
      label: l("Ẩn cửa sổ", "Hide window", "隐藏窗口"),
      hint: l(
        "Chạy ngầm, không có cửa sổ trình duyệt. Gọn nhưng một số trang có thể nhận biết hoặc kém ổn định hơn.",
        "Runs with no browser window. Tidy, but some sites may detect it or behave less reliably.",
        "不显示浏览器窗口，更整洁，但部分网站可能检测到或不够稳定。",
      ),
      icon: EyeOff,
    },
    {
      mode: "offscreen",
      label: l("Hiện cửa sổ", "Show window", "显示窗口"),
      hint: l(
        "Mở trình duyệt trên màn hình: tương thích tốt nhất, dễ theo dõi và xử lý CAPTCHA.",
        "Opens the browser on screen: best compatibility, easy to watch and handle CAPTCHAs.",
        "在屏幕上打开浏览器：兼容性最佳，便于观察和处理验证码。",
      ),
      icon: Monitor,
    },
  ];
  return (
    <div
      className="run-mode-switch"
      role="radiogroup"
      aria-label={l("Chế độ chạy trình duyệt", "Browser run mode", "浏览器运行模式")}
    >
      {options.map(({ mode, label, hint, icon: Icon }) => {
        const selected = (mode === "headless") === headless;
        return (
          <label key={mode} className={selected ? "selected" : ""} title={hint}>
            <input
              type="radio"
              name={`run-mode-${profileId}`}
              checked={selected}
              disabled={disabled}
              onChange={() => onChange(mode)}
            />
            <Icon size={14} />
            {label}
          </label>
        );
      })}
    </div>
  );
}
