import { useState, type ClipboardEvent, type FormEvent } from "react";
import { Modal } from "../../../shared/components/Common";
import { useI18n } from "../../../shared/i18n";
import type { ProfileConfig } from "../../../shared/types";
import type { ProxyScheme } from "../types";
import { parseQuickProxy, proxyEndpointOf, proxyServerOf, validateProxyServer } from "../utils/proxy";
import "./proxy.css";

export type ProxyConfig = NonNullable<NonNullable<ProfileConfig["browser"]>["proxy"]>;

interface ProxyDialogProps {
  profileName: string;
  proxy: ProxyConfig | undefined;
  onSave(proxy: ProxyConfig): Promise<void>;
  onClose(): void;
}

/** One Profile's proxy. Nothing is saved until "Save", so a half-typed address never reaches the browser. */
export default function ProxyDialog({ profileName, proxy, onSave, onClose }: ProxyDialogProps) {
  const { l } = useI18n();
  const initial = proxyEndpointOf(proxy?.server);
  const [enabled, setEnabled] = useState(proxy?.enabled === true);
  const [scheme, setScheme] = useState<ProxyScheme>(proxy?.server ? initial.scheme : "http");
  const [host, setHost] = useState(initial.host);
  const [port, setPort] = useState(initial.port);
  const [username, setUsername] = useState(proxy?.username || "");
  const [password, setPassword] = useState("");
  const [passwordSaved, setPasswordSaved] = useState(proxy?.password_set === true);
  const [bypass, setBypass] = useState(proxy?.bypass || "");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  /** Providers hand out "host:port:user:password"; pasting it into the host box fills every field. */
  function pasteWholeProxy(event: ClipboardEvent<HTMLInputElement>) {
    const parsed = parseQuickProxy(event.clipboardData.getData("text"), scheme);
    if (!parsed?.endpoint.host || !parsed.endpoint.port) return;
    event.preventDefault();
    setScheme(parsed.endpoint.scheme);
    setHost(parsed.endpoint.host);
    setPort(parsed.endpoint.port);
    setUsername(parsed.username);
    setPassword(parsed.password);
    setPasswordSaved(false);
    setError("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const server = proxyServerOf({ scheme, host, port });
    if (enabled && !validateProxyServer(server).valid) {
      setError(
        l(
          "Nhập máy chủ và cổng (1 đến 65535).",
          "Enter a host and a port (1 to 65535).",
          "请输入主机和端口（1 到 65535）。",
        ),
      );
      return;
    }
    if (enabled && scheme === "socks5" && username.trim()) {
      setError(
        l(
          "Trình duyệt không hỗ trợ SOCKS5 có mật khẩu. Hãy dùng HTTP, hoặc bỏ tên đăng nhập.",
          "The browser does not support SOCKS5 with a password. Use HTTP, or remove the username.",
          "浏览器不支持带密码的 SOCKS5。请使用 HTTP，或清除用户名。",
        ),
      );
      return;
    }
    const hasUser = Boolean(username.trim());
    setSaving(true);
    setError("");
    try {
      await onSave({
        enabled,
        server,
        username: username.trim(),
        password: hasUser ? password : "",
        // True with an empty password keeps the one already stored.
        password_set: hasUser && (Boolean(password) || passwordSaved),
        bypass: bypass.trim(),
      });
      onClose();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setSaving(false);
    }
  }

  return (
    <Modal
      title={l(`Proxy của ${profileName}`, `Proxy for ${profileName}`, `${profileName} 的代理`)}
      onClose={onClose}
      className="proxy-dialog"
      footer={
        <>
          <button type="button" className="secondary-button" onClick={onClose}>
            {l("Hủy", "Cancel", "取消")}
          </button>
          <button type="submit" form="proxy-form" className="primary-button" disabled={saving}>
            {l("Lưu", "Save", "保存")}
          </button>
        </>
      }
    >
      <form id="proxy-form" className="proxy-form" onSubmit={(event) => void submit(event)}>
        <label className="proxy-enable">
          <span>
            <strong>{l("Dùng proxy", "Use a proxy", "使用代理")}</strong>
            <small>
              {enabled
                ? l("Trình duyệt của hồ sơ đi qua máy chủ này", "This Profile's browser goes through this server", "此配置文件的浏览器经由该服务器")
                : l("Đang dùng mạng của máy", "Using this computer's network", "正在使用本机网络")}
            </small>
          </span>
          <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} />
          <i aria-hidden="true" />
        </label>
        {enabled && (
          <>
            <div className="proxy-types" role="radiogroup" aria-label={l("Loại proxy", "Proxy type", "代理类型")}>
              {(["http", "https", "socks5"] as ProxyScheme[]).map((value) => (
                <label key={value} className={scheme === value ? "selected" : ""}>
                  <input type="radio" name="proxy-type" checked={scheme === value} onChange={() => setScheme(value)} />
                  {value.toUpperCase()}
                </label>
              ))}
            </div>
            <div className="proxy-row proxy-address">
              <label>
                <span>{l("Máy chủ", "Host", "主机")}</span>
                <input
                  className="mono"
                  value={host}
                  onChange={(event) => setHost(event.target.value)}
                  onPaste={pasteWholeProxy}
                  placeholder="123.45.67.89"
                  spellCheck={false}
                  autoFocus
                />
              </label>
              <label>
                <span>{l("Cổng", "Port", "端口")}</span>
                <input
                  className="mono"
                  inputMode="numeric"
                  value={port}
                  onChange={(event) => setPort(event.target.value.replace(/\D/g, ""))}
                  placeholder="8080"
                />
              </label>
              <small>
                {l(
                  "Dán nguyên chuỗi host:port:user:pass vào ô Máy chủ để tự điền.",
                  "Paste host:port:user:pass into Host to fill everything.",
                  "将 host:port:user:pass 粘贴到主机框即可自动填写。",
                )}
              </small>
            </div>
            <div className="proxy-row">
              <label>
                <span>{l("Tên đăng nhập", "Username", "用户名")}</span>
                <input
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder={l("Không bắt buộc", "Optional", "可选")}
                  autoComplete="off"
                />
              </label>
              <label>
                <span>{l("Mật khẩu", "Password", "密码")}</span>
                <input
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder={passwordSaved ? l("•••••• đã lưu", "•••••• saved", "•••••• 已保存") : l("Không bắt buộc", "Optional", "可选")}
                  autoComplete="new-password"
                />
              </label>
            </div>
            <details open={Boolean(proxy?.bypass)}>
              <summary>{l("Nâng cao", "Advanced", "高级")}</summary>
              <label>
                <span>{l("Địa chỉ không đi qua proxy", "Addresses that skip the proxy", "不经代理的地址")}</span>
                <input
                  className="mono"
                  value={bypass}
                  onChange={(event) => setBypass(event.target.value)}
                  placeholder="localhost, *.internal"
                  spellCheck={false}
                />
              </label>
            </details>
            <small>
              {l(
                "Áp dụng từ lần mở trình duyệt tiếp theo. Khi đăng nhập, Chrome/Edge có thể hỏi lại mật khẩu proxy.",
                "Applies the next time the browser opens. While signing in, Chrome/Edge may ask for the proxy password.",
                "下次打开浏览器时生效。登录时 Chrome/Edge 可能会要求输入代理密码。",
              )}
            </small>
          </>
        )}
        {error && (
          <p className="proxy-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}
