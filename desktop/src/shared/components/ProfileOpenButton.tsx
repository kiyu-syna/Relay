import { AppWindow, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { request } from "../api/client";
import { useI18n } from "../i18n";
import { ProfileAvatar } from "./ProfileAvatar";

/** A Profile in a queue: pressing it opens that Profile's browser, as the sign-in button does. */
export function ProfileOpenButton({ id, name, avatar }: { id: string; name?: string; avatar?: string }) {
  const { l, language } = useI18n();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");

  async function open() {
    setOpening(true);
    setError("");
    try {
      await request(`/api/browser-profiles/${id}/open`, {
        method: "POST",
        body: { language: language === "zh-TW" ? "zh" : language },
        timeoutMs: 120_000,
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setOpening(false);
    }
  }

  return (
    <>
      <button
        type="button"
        className="profile-open"
        disabled={opening}
        title={l(`Mở trình duyệt của P${id}`, `Open the browser of P${id}`, `打开 P${id} 的浏览器`)}
        onClick={() => void open()}
      >
        <ProfileAvatar id={id} name={name} avatar={avatar} size={20} />
        <b className="mono">P{id}</b>
        {name && <small>{name}</small>}
        {opening ? <LoaderCircle size={12} className="spin" aria-hidden="true" /> : <AppWindow size={12} aria-hidden="true" />}
      </button>
      {error && <small className="profile-open-error">{error}</small>}
    </>
  );
}
