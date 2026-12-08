import { Lock } from "lucide-react";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import { type Account, ACCOUNT_PATH } from "./account";

/** In the top bar only while videos cannot be published. */
export default function AccountNotice({ onOpen }: { onOpen(): void }) {
  const { l } = useI18n();
  const { data } = usePolling<Account>(ACCOUNT_PATH, 5000);
  if (!data?.required || data.can_publish) return null;
  return (
    <button type="button" className="stat-button critical" onClick={onOpen} title={l("Chưa đăng được video, mở Cài đặt", "Publishing is locked, open Settings", "暂时无法发布，打开设置")}>
      <Lock size={12} />
      {data.signed_in ? l("Mua gói", "Buy a plan", "购买套餐") : l("Đăng nhập", "Sign in", "登录")}
    </button>
  );
}
