import { useState } from "react";
import { request } from "../../shared/api/client";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import { type Account, ACCOUNT_PATH } from "./account";

export default function AccountSection() {
  const { l } = useI18n();
  const { data: account, refresh, setData } = usePolling<Account>(ACCOUNT_PATH, 3000);
  const [error, setError] = useState("");

  if (!account?.required) return null;

  const run = (action: () => Promise<unknown>) => {
    setError("");
    void action().catch((reason) => setError(reason instanceof Error ? reason.message : String(reason)));
  };
  /** Signing in and paying both happen in the browser. */
  const open = async (path: string, body?: unknown) => {
    const { url } = await request<{ url: string }>(path, { method: "POST", body });
    await window.dyna?.openExternal(url);
  };

  const until = account.expires_at ? new Date(account.expires_at).toLocaleDateString("vi-VN") : "";
  const state = {
    signed_out: l("Đăng nhập để dùng thử 7 ngày hoặc mua gói.", "Sign in for a 7-day trial or to buy a plan.", "登录后可试用 7 天或购买套餐。"),
    trial: l(`Đang dùng thử, hết ngày ${until}.`, `Trial, until ${until}.`, `试用中，${until} 到期。`),
    pro: until
      ? l(`Đã mua gói, hết ngày ${until}.`, `Paid, until ${until}.`, `已订阅，${until} 到期。`)
      : l("Gói vĩnh viễn.", "Lifetime plan.", "永久套餐。"),
    expired: l("Đã hết hạn. Mua gói để đăng video tiếp.", "Expired. Buy a plan to keep publishing.", "已过期，购买套餐后可继续发布。"),
    device_limit: l(
      `Tài khoản đã dùng đủ ${account.device_limit} máy. Đăng xuất ở máy khác rồi bấm Kiểm tra lại.`,
      `This account is on ${account.device_limit} computers already. Sign out on one, then check again.`,
      `该账号已在 ${account.device_limit} 台电脑上使用。请在其他电脑退出后重新检查。`,
    ),
    offline: l("Lâu chưa kiểm tra được gói. Hãy kết nối mạng.", "The plan could not be checked for a while. Go online.", "长时间无法检查套餐，请联网。"),
  }[account.status || "signed_out"];

  return (
    <section className="form-section">
      <h3>{l("Tài khoản", "Account", "账号")}</h3>
      <div className="settings-row">
        <div>
          <strong>{account.signed_in ? account.email : l("Chưa đăng nhập", "Not signed in", "未登录")}</strong>
          <span>{state}</span>
          {error && <span className="danger-text">{error}</span>}
        </div>
        {account.signed_in ? (
          <div className="account-actions">
            <button type="button" className="small-button" onClick={() => run(async () => setData(await request<Account>(`${ACCOUNT_PATH}?refresh=true`)))}>
              {l("Kiểm tra lại", "Check again", "重新检查")}
            </button>
            <button type="button" className="small-button" onClick={() => run(async () => { await request(`${ACCOUNT_PATH}/sign-out`, { method: "POST" }); await refresh(); })}>
              {l("Đăng xuất", "Sign out", "退出登录")}
            </button>
          </div>
        ) : (
          <button type="button" className="small-button primary" onClick={() => run(() => open(`${ACCOUNT_PATH}/sign-in`))}>
            {l("Đăng nhập bằng Google", "Sign in with Google", "使用 Google 登录")}
          </button>
        )}
      </div>
      {account.signed_in && !!account.plans?.length && !(account.status === "pro" && !account.expires_at) && (
        <div className="account-plans" role="group" aria-label={l("Mua gói", "Buy a plan", "购买套餐")}>
          {account.plans.map((plan) => (
            <button type="button" key={plan.code} title={plan.name} onClick={() => run(() => open(`${ACCOUNT_PATH}/order`, { plan_code: plan.code }))}>
              <strong>{plan.periods === 12 ? l("1 năm", "1 year", "1 年") : l(`${plan.periods} tháng`, `${plan.periods} month(s)`, `${plan.periods} 个月`)}</strong>
              <span>{plan.price_vnd.toLocaleString("vi-VN")}đ</span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
