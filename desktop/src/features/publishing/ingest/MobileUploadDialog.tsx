import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { CheckCircle2, Clipboard, Film, Image, LoaderCircle, Music, QrCode, Smartphone, Wifi, X } from "lucide-react";
import { toDataURL } from "qrcode";
import { useI18n } from "../../../shared/i18n";
import type { MobileUploadRecord, MobileUploadSession } from "./api";
import { useMobileUploadSession } from "./useMobileUploadSession";

interface MobileUploadDialogProps {
  onClose: () => void;
  onImport: (record: MobileUploadRecord) => Promise<void>;
}

const QR_SIZE = 184;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function getMediaIcon(mime: string, name: string) {
  const lower = name.toLowerCase();
  if (mime.startsWith("video/") || lower.endsWith(".mp4") || lower.endsWith(".mov") || lower.endsWith(".mkv") || lower.endsWith(".webm")) {
    return <Film size={13} className="media-type-icon video" />;
  }
  if (mime.startsWith("audio/") || lower.endsWith(".mp3") || lower.endsWith(".wav") || lower.endsWith(".aac")) {
    return <Music size={13} className="media-type-icon audio" />;
  }
  return <Image size={13} className="media-type-icon image" />;
}

function SessionContent({ session, imported }: { session: MobileUploadSession; imported: number }) {
  const { l } = useI18n();
  const [selectedUrl, setSelectedUrl] = useState(session.urls[0] ?? "");
  const [qrDataUrl, setQrDataUrl] = useState("");
  const [qrFailed, setQrFailed] = useState(false);
  const [copied, setCopied] = useState(false);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    let active = true;
    setQrFailed(false);
    setQrDataUrl("");
    void toDataURL(selectedUrl, { width: QR_SIZE, margin: 1, errorCorrectionLevel: "M" })
      .then((value) => { if (active) setQrDataUrl(value); })
      .catch(() => { if (active) setQrFailed(true); });
    return () => { active = false; };
  }, [selectedUrl]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const seconds = Math.max(0, Math.ceil((session.expiresAt - now) / 1000));
  const formatCountdown = (totalSeconds: number): string => {
    const m = Math.floor(totalSeconds / 60);
    const s = totalSeconds % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };
  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(selectedUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      window.prompt(l("Sao chép liên kết này", "Copy this link", "复制此链接"), selectedUrl);
    }
  };

  const receivedFiles = session.files ?? [];

  return (
    <div className="video-ai-mobile-upload-content">
      <div className="video-ai-mobile-upload-qr-column">
        <div className="video-ai-mobile-upload-qr">
          {qrDataUrl
            ? <img src={qrDataUrl} alt={l("Mã QR tải media", "Media upload QR code", "媒体上传二维码")} />
            : qrFailed
              ? <QrCode size={34} />
              : <LoaderCircle size={24} className="spin" />}
        </div>
        <div className="video-ai-mobile-upload-status">
          <span className="live" />
          <strong>{l(`${imported} file đã nhận`, `${imported} file(s) received`, `已接收 ${imported} 个文件`)}</strong>
          <small>{seconds > 0
            ? l(`Còn ${formatCountdown(seconds)}`, `${formatCountdown(seconds)} left`, `剩 ${formatCountdown(seconds)}`)
            : l("Hết hạn", "Expired", "已过期")}</small>
        </div>
      </div>
      <div className="video-ai-mobile-upload-guide">
        <ol>
          <li><Wifi size={14} /><span>{l("Kết nối điện thoại và máy tính cùng Wi-Fi", "Connect both devices to the same Wi-Fi", "让手机和电脑连接同一 Wi-Fi")}</span></li>
          <li><Smartphone size={14} /><span>{l("Quét mã QR bằng camera điện thoại", "Scan the QR code with your phone", "使用手机相机扫描二维码")}</span></li>
          <li><CheckCircle2 size={14} /><span>{l("Chọn file; video sẽ tự động vào danh sách đăng", "Choose files; videos are added to the publish list", "选择文件，视频会自动进入发布列表")}</span></li>
        </ol>
        {session.urls.length > 1 && (
          <label>
            <span>{l("Địa chỉ mạng", "Network address", "局域网地址")}</span>
            <select value={selectedUrl} onChange={(event) => setSelectedUrl(event.target.value)}>
              {session.urls.map((url) => <option key={url} value={url}>{new URL(url).host}</option>)}
            </select>
          </label>
        )}
        <div className="video-ai-mobile-upload-link">
          <code title={selectedUrl}>{selectedUrl}</code>
          <button type="button" onClick={() => void copyLink()} title={l("Sao chép link", "Copy link", "复制链接")}>
            {copied ? <CheckCircle2 size={14} /> : <Clipboard size={14} />}
          </button>
        </div>
        {receivedFiles.length > 0 && (
          <div className="video-ai-mobile-upload-received-section">
            <div className="video-ai-mobile-upload-received-title">
              <span>{l("Media vừa nhận", "Recently received", "刚接收的素材")}</span>
              <span className="received-badge">{receivedFiles.length}</span>
            </div>
            <div className="video-ai-mobile-upload-received-list">
              {receivedFiles.slice().reverse().map((file) => (
                <div key={file.id} className="video-ai-mobile-upload-received-row">
                  {getMediaIcon(file.mime, file.name)}
                  <span className="file-name" title={file.name}>{file.name}</span>
                  <span className="file-size">{formatBytes(file.bytes)}</span>
                  <CheckCircle2 size={12} className="file-imported-icon" />
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export function MobileUploadDialog({ onClose, onImport }: MobileUploadDialogProps) {
  const { l, language } = useI18n();
  const { session, error, imported, finish } = useMobileUploadSession(language === "zh-TW" ? "zh" : language, onImport);
  const [closing, setClosing] = useState(false);

  const close = () => {
    if (closing) return;
    setClosing(true);
    void finish().finally(onClose);
  };

  return createPortal(
    <div className="video-ai-dyna-media-modal-backdrop" role="dialog" aria-modal="true" aria-label={l("Tải media từ điện thoại", "Upload from phone", "从手机上传")} onPointerDown={close}>
      <div className="video-ai-mobile-upload-dialog video-ai-phone-dialog" onPointerDown={(event) => event.stopPropagation()}>
        <header>
          <div><strong>{l("Tải từ điện thoại", "Upload from phone", "从手机上传")}</strong><span>{l("Gửi trực tiếp qua mạng Wi-Fi nội bộ", "Send directly over your local Wi-Fi", "通过本地 Wi-Fi 直接发送")}</span></div>
          <button type="button" onClick={close} aria-label={l("Đóng", "Close", "关闭")}><X size={15} /></button>
        </header>
        {!session && !error && <div className="video-ai-mobile-upload-message"><LoaderCircle size={20} className="spin" />{l("Đang mở kênh tải lên...", "Opening upload channel...", "正在建立上传通道...")}</div>}
        {session && <SessionContent session={session} imported={imported} />}
        {error && <div className="video-ai-mobile-upload-message error">{l(`Không thể tải từ điện thoại: ${error}`, `Phone upload unavailable: ${error}`, `手机上传不可用：${error}`)}</div>}
        <footer>
          <span>{l("Kênh tạm thời tự đóng sau 10 phút.", "The temporary channel closes after 10 minutes.", "临时通道将在 10 分钟后关闭。")}</span>
          <button type="button" className="primary" disabled={closing} onClick={close}>{closing ? l("Đang hoàn tất...", "Finishing...", "正在完成...") : l("Hoàn tất", "Done", "完成")}</button>
        </footer>
      </div>
    </div>,
    document.body,
  );
}
