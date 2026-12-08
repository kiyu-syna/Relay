import type { ReactNode } from "react";
import WindowTitleBar from "../../app/WindowTitleBar";
import appMark from "../../assets/relay-mark.png";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import { type Account, ACCOUNT_PATH } from "./account";
import AccountSection from "./AccountSection";
import "../settings/settings.css";
import "./account.css";

/** The workspace opens only for a signed-in account with a trial or a paid plan. */
export default function AccountGate({ children }: { children: ReactNode }) {
  const { l } = useI18n();
  const { data, error } = usePolling<Account>(ACCOUNT_PATH, 3000);

  if (data && !(data.required && !data.can_publish)) return <>{children}</>;
  return (
    <>
      <WindowTitleBar />
      <main className="account-gate">
        <img src={appMark} alt="" />
        {data ? (
          <>
            <h1>
              {data.signed_in
                ? l("Chưa thể dùng Relay", "Relay is locked", "暂时无法使用 Relay")
                : l("Đăng nhập để dùng Relay", "Sign in to use Relay", "登录后使用 Relay")}
            </h1>
            <AccountSection />
          </>
        ) : (
          <p>{error || l("Đang mở Relay...", "Starting Relay...", "正在启动 Relay...")}</p>
        )}
      </main>
    </>
  );
}
