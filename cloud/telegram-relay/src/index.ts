/**
 * Relay Telegram host: one shared bot for every Relay install.
 *
 * Each install has a device id + secret (trust on first use, stored hashed). A Telegram chat is
 * linked to exactly one device through a short-lived code. Desktop apps talk to the REST API
 * below; Telegram talks to POST /telegram/webhook.
 */

export interface Env {
  DB: D1Database;
  TELEGRAM_BOT_TOKEN: string;
  TELEGRAM_BOT_USERNAME?: string;
  TELEGRAM_WEBHOOK_SECRET: string;
}

const MESSAGE_LIMIT = 3900;
const LINK_CODE_TTL_MS = 10 * 60 * 1000;
const ACTION_TTL_MS = 5 * 60 * 1000;
const CLAIM_TTL_MS = 90 * 1000;
const SUPPORTED_ACTIONS = new Set(["start_profile", "stop_profile", "refresh_readiness", "cancel_video"]);
const SUPPORTED_PLATFORMS = new Set(["youtube", "tiktok", "facebook"]);
const DEVICE_ID = /^[A-Za-z0-9_-]{16,64}$/;
const DEVICE_SECRET = /^[A-Za-z0-9_-]{32,128}$/;

type Json = Record<string, any>;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function fail(status: number, detail: string): Response {
  return json({ detail }, status);
}

function randomToken(bytes: number): string {
  const data = crypto.getRandomValues(new Uint8Array(bytes));
  let text = "";
  for (const value of data) text += String.fromCharCode(value);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function linkCode(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const data = crypto.getRandomValues(new Uint8Array(10));
  return Array.from(data, (value) => alphabet[value % alphabet.length]).join("");
}

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, "0")).join("");
}

function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let index = 0; index < a.length; index++) diff |= a.charCodeAt(index) ^ b.charCodeAt(index);
  return diff === 0;
}

// ---------------------------------------------------------------------------------------------
// Telegram Bot API
// ---------------------------------------------------------------------------------------------

async function telegram(env: Env, method: string, payload: Json | FormData): Promise<any> {
  const isForm = payload instanceof FormData;
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: isForm ? undefined : { "content-type": "application/json" },
    body: isForm ? payload : JSON.stringify(payload),
  });
  let data: Json = {};
  try {
    data = (await response.json()) as Json;
  } catch {
    // fall through to the error below
  }
  if (!response.ok || !data.ok) throw new Error(String(data.description || "Telegram API request failed"));
  return data.result;
}

async function sendText(env: Env, chatId: string, text: string): Promise<void> {
  const content = text.trim() || "Relay chưa có nội dung phản hồi.";
  for (let start = 0; start < content.length; start += MESSAGE_LIMIT) {
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: content.slice(start, start + MESSAGE_LIMIT),
      disable_web_page_preview: true,
    });
  }
}

// ---------------------------------------------------------------------------------------------
// Rate limiting and device authentication
// ---------------------------------------------------------------------------------------------

async function hit(env: Env, bucket: string, limit: number, windowMs: number): Promise<boolean> {
  const now = Date.now();
  const windowId = Math.floor(now / windowMs);
  const key = `${bucket}:${windowId}`;
  await env.DB.prepare(
    "INSERT INTO rate_limits (bucket, count, expires_at) VALUES (?, 1, ?) " +
      "ON CONFLICT(bucket) DO UPDATE SET count = count + 1",
  )
    .bind(key, (windowId + 2) * windowMs)
    .run();
  const row = await env.DB.prepare("SELECT count FROM rate_limits WHERE bucket = ?").bind(key).first<{ count: number }>();
  return (row?.count ?? 0) <= limit;
}

interface Device {
  device_id: string;
  chat_id: string | null;
  chat_name: string | null;
  linked_at: number | null;
}

async function authenticate(request: Request, env: Env, path: string): Promise<Device | Response> {
  const id = (request.headers.get("x-device-id") || "").trim();
  const secret = (request.headers.get("x-device-secret") || "").trim();
  if (!DEVICE_ID.test(id) || !DEVICE_SECRET.test(secret)) return fail(401, "Thiếu hoặc sai thông tin thiết bị");
  const hash = await sha256(secret);
  const now = Date.now();
  const row = await env.DB.prepare("SELECT device_id, secret_hash, last_seen, chat_id, chat_name, linked_at FROM devices WHERE device_id = ?")
    .bind(id)
    .first<Device & { secret_hash: string; last_seen: number }>();
  if (!row) {
    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    if (!(await hit(env, `register:${ip}`, 20, 3600_000))) return fail(429, "Quá nhiều thiết bị mới từ địa chỉ này");
    await env.DB.prepare("INSERT INTO devices (device_id, secret_hash, created_at, last_seen) VALUES (?, ?, ?, ?)")
      .bind(id, hash, now, now)
      .run();
    return { device_id: id, chat_id: null, chat_name: null, linked_at: null };
  }
  if (!safeEqual(row.secret_hash, hash)) return fail(401, "Thiếu hoặc sai thông tin thiết bị");
  // The desktop polls /remote-actions/claim all day: keep that path free of D1 writes
  // (the free plan allows only 100k row writes a day).
  if (path !== "/api/telegram/remote-actions/claim" && !(await hit(env, `device:${id}`, 120, 60_000))) {
    return fail(429, "Quá nhiều yêu cầu, thử lại sau");
  }
  if (now - row.last_seen > 5 * 60_000) {
    await env.DB.prepare("UPDATE devices SET last_seen = ? WHERE device_id = ?").bind(now, id).run();
  }
  return row;
}

// ---------------------------------------------------------------------------------------------
// Remote actions
// ---------------------------------------------------------------------------------------------

function profileId(value: unknown): string | null {
  const text = String(value ?? "").trim();
  return /^\d+$/.test(text) ? text : null;
}

export function normalizeAction(raw: any): Json | null {
  if (!raw || typeof raw !== "object") return null;
  const type = String(raw.type ?? "").trim();
  const args = raw.args;
  if (!SUPPORTED_ACTIONS.has(type) || !args || typeof args !== "object") return null;
  if (type === "start_profile" || type === "stop_profile") {
    const id = profileId(args.profile_id);
    return id ? { type, args: { profile_id: id } } : null;
  }
  if (type === "cancel_video") {
    const id = profileId(args.profile_id);
    const videoId = String(args.video_id ?? "").trim();
    return id && videoId && videoId.length <= 256 ? { type, args: { profile_id: id, video_id: videoId } } : null;
  }
  const targets: Json[] = [];
  const seen = new Set<string>();
  if (!Array.isArray(args.targets) || args.targets.length < 1 || args.targets.length > 50) return null;
  for (const target of args.targets) {
    const id = profileId(target?.profile_id);
    const platforms = Array.from(
      new Set((Array.isArray(target?.platforms) ? target.platforms : []).map((p: unknown) => String(p ?? "").trim().toLowerCase())),
    ) as string[];
    if (!id || seen.has(id) || !platforms.length || platforms.some((p) => !SUPPORTED_PLATFORMS.has(p))) return null;
    seen.add(id);
    targets.push({ profile_id: id, platforms });
  }
  return { type, args: { targets } };
}

async function createRemoteAction(env: Env, device: Device, chatId: string, actions: unknown[]): Promise<string | null> {
  const safe = actions.map(normalizeAction).filter((item): item is Json => item !== null).slice(0, 8);
  if (!safe.length) return null;
  const now = Date.now();
  const requestId = randomToken(18);
  await env.DB.prepare(
    "INSERT INTO remote_actions (request_id, device_id, chat_id, actions, status, created_at, expires_at) VALUES (?, ?, ?, ?, 'pending', ?, ?)",
  )
    .bind(requestId, device.device_id, chatId, JSON.stringify(safe), now, now + ACTION_TTL_MS)
    .run();
  return requestId;
}

async function confirmRemoteAction(env: Env, deviceId: string, chatId: string, requestId: string): Promise<boolean> {
  const now = Date.now();
  const result = await env.DB.prepare(
    "UPDATE remote_actions SET status = 'confirmed', confirmed_at = ? " +
      "WHERE request_id = ? AND device_id = ? AND chat_id = ? AND status = 'pending' AND expires_at > ?",
  )
    .bind(now, requestId, deviceId, chatId, now)
    .run();
  return (result.meta?.changes ?? 0) === 1;
}

async function cancelRemoteAction(env: Env, deviceId: string, chatId: string, requestId: string): Promise<boolean> {
  const result = await env.DB.prepare(
    "UPDATE remote_actions SET status = 'cancelled' WHERE request_id = ? AND device_id = ? AND chat_id = ? AND status = 'pending'",
  )
    .bind(requestId, deviceId, chatId)
    .run();
  return (result.meta?.changes ?? 0) === 1;
}

async function claimRemoteAction(env: Env, deviceId: string): Promise<Json | null> {
  const now = Date.now();
  // Claim one row atomically: the UPDATE only matches while the row is still claimable.
  const row = await env.DB.prepare(
    "UPDATE remote_actions SET status = 'claimed', claim_expires_at = ? WHERE request_id = (" +
      "SELECT request_id FROM remote_actions WHERE device_id = ? AND expires_at > ? AND " +
      "(status = 'confirmed' OR (status = 'claimed' AND claim_expires_at <= ?)) " +
      "ORDER BY confirmed_at ASC, created_at ASC LIMIT 1) " +
      "RETURNING request_id, actions",
  )
    .bind(now + CLAIM_TTL_MS, deviceId, now, now)
    .first<{ request_id: string; actions: string }>();
  if (!row) return null;
  return { request_id: row.request_id, actions: JSON.parse(row.actions) };
}

// ---------------------------------------------------------------------------------------------
// REST API for the desktop app
// ---------------------------------------------------------------------------------------------

function botUsername(env: Env): string {
  return (env.TELEGRAM_BOT_USERNAME || "").trim().replace(/^@/, "");
}

async function readBody(request: Request): Promise<Json> {
  try {
    const body = await request.json();
    return body && typeof body === "object" ? (body as Json) : {};
  } catch {
    return {};
  }
}

// Muting lives in its own table so a worker deployed before the table exists keeps working (not muted).
async function isMuted(env: Env, deviceId: string): Promise<boolean> {
  try {
    const row = await env.DB.prepare("SELECT muted FROM device_prefs WHERE device_id = ?").bind(deviceId).first<{ muted: number }>();
    return Boolean(row?.muted);
  } catch {
    return false;
  }
}

async function setMuted(env: Env, deviceId: string, muted: boolean): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO device_prefs (device_id, muted, updated_at) VALUES (?, ?, ?) " +
      "ON CONFLICT(device_id) DO UPDATE SET muted = excluded.muted, updated_at = excluded.updated_at",
  )
    .bind(deviceId, muted ? 1 : 0, Date.now())
    .run();
}

async function notify(env: Env, device: Device, text: string, cancelJob?: Json | null): Promise<boolean> {
  if (!device.chat_id) return false;
  if (await isMuted(env, device.device_id)) return false;
  const payload: Json = { chat_id: device.chat_id, text: text.slice(0, 4000), disable_web_page_preview: true };
  const jobProfile = String(cancelJob?.profile_id ?? "").trim();
  const jobVideo = String(cancelJob?.video_id ?? "").trim();
  if (jobProfile && jobVideo) {
    payload.reply_markup = { inline_keyboard: [[{ text: "Huỷ video", callback_data: `job:${jobProfile}:${jobVideo}` }]] };
  }
  await telegram(env, "sendMessage", payload);
  return true;
}

async function api(request: Request, env: Env, path: string): Promise<Response> {
  if (path === "/api/health") return json({ ok: true });
  const auth = await authenticate(request, env, path);
  if (auth instanceof Response) return auth;
  const device = auth;
  const method = request.method;

  try {
    if (path === "/api/telegram/status" && method === "GET") {
      return json({
        configured: Boolean(env.TELEGRAM_BOT_TOKEN),
        linked: Boolean(device.chat_id),
        chat_name: device.chat_name || "",
        linked_at: device.linked_at ? new Date(device.linked_at).toISOString() : null,
        bot_username: botUsername(env),
        notifications_muted: await isMuted(env, device.device_id),
      });
    }

    if (path === "/api/telegram/mute" && method === "POST") {
      const body = await readBody(request);
      if (typeof body.muted !== "boolean") return fail(422, "Giá trị muted phải là true hoặc false");
      try {
        await setMuted(env, device.device_id, body.muted);
      } catch {
        return fail(503, "Máy chủ Relay chưa được cập nhật để hỗ trợ tắt thông báo");
      }
      return json({ muted: body.muted });
    }

    if (path === "/api/telegram/link-code" && method === "POST") {
      if (!env.TELEGRAM_BOT_TOKEN) return fail(503, "Bot Telegram chưa được cấu hình trên máy chủ Relay");
      if (!(await hit(env, `code:${device.device_id}`, 10, 3600_000))) return fail(429, "Tạo mã quá nhiều lần, thử lại sau");
      const code = linkCode();
      const expires = Date.now() + LINK_CODE_TTL_MS;
      await env.DB.prepare("DELETE FROM link_codes WHERE device_id = ?").bind(device.device_id).run();
      await env.DB.prepare("INSERT INTO link_codes (code, device_id, expires_at) VALUES (?, ?, ?)")
        .bind(code, device.device_id, expires)
        .run();
      return json({ code, expires_at: new Date(expires).toISOString(), bot_username: botUsername(env) });
    }

    if (path === "/api/telegram/link" && method === "DELETE") {
      await env.DB.prepare("UPDATE devices SET chat_id = NULL, chat_name = NULL, linked_at = NULL WHERE device_id = ?")
        .bind(device.device_id)
        .run();
      return json({ ok: true });
    }

    if (path === "/api/telegram/notifications" && method === "POST") {
      const body = await readBody(request);
      const text = String(body.text ?? "");
      if (!text || text.length > 4000) return fail(422, "Nội dung thông báo không hợp lệ");
      return json({ delivered: await notify(env, device, text, body.cancel_job) });
    }

    if (path === "/api/telegram/diagnostics" && method === "POST") {
      const form = await request.formData();
      const text = String(form.get("text") ?? "");
      const image = form.get("image");
      if (!text || text.length > 1024 || !image || typeof image === "string") return fail(422, "Dữ liệu chẩn đoán không hợp lệ");
      const file = image as File;
      if (file.size > 10 * 1024 * 1024) return fail(413, "Ảnh chẩn đoán vượt quá 10 MB");
      if (!device.chat_id) return json({ delivered: false });
      if (await isMuted(env, device.device_id)) return json({ delivered: false, muted: true });
      const out = new FormData();
      out.set("chat_id", device.chat_id);
      out.set("caption", text.slice(0, 1024));
      out.set("photo", file, file.name || "diagnostic.png");
      await telegram(env, "sendPhoto", out);
      return json({ delivered: true });
    }

    if (path === "/api/telegram/remote-actions/claim" && method === "POST") {
      return json({ action: await claimRemoteAction(env, device.device_id) });
    }

    if (path === "/api/telegram/remote-actions/complete" && method === "POST") {
      const body = await readBody(request);
      const requestId = String(body.request_id ?? "");
      const results = Array.isArray(body.results) ? body.results.slice(0, 8) : [];
      if (requestId.length < 12 || requestId.length > 128 || !results.length) return fail(422, "Kết quả không hợp lệ");
      const ok = results.every((item: Json) => item && item.ok === true);
      const update = await env.DB.prepare(
        "UPDATE remote_actions SET status = ?, results = ? WHERE request_id = ? AND device_id = ? AND status = 'claimed'",
      )
        .bind(ok ? "completed" : "failed", JSON.stringify(results), requestId, device.device_id)
        .run();
      if ((update.meta?.changes ?? 0) !== 1) return json({ accepted: false });
      const failed = results.filter((item: Json) => !item.ok);
      let text: string;
      if (failed.length) {
        text =
          "Relay không thể hoàn tất một số thao tác:\n" +
          failed.map((item: Json) => `• ${item.type}: ${String(item.error || "Không thực hiện được").slice(0, 800)}`).join("\n");
      } else {
        text = "Relay đã thực hiện xong thao tác đã xác nhận.";
        const done = results.map((item: Json) => `• ${item.type}`);
        if (done.length) text += "\n" + done.join("\n");
      }
      try {
        await notify(env, device, text);
      } catch {
        // The desktop already did the work even if Telegram is briefly down.
      }
      return json({ accepted: true });
    }

    if (path === "/api/telegram/captions" && method === "POST") {
      if (!device.chat_id) return json({ available: false, reason: "Telegram chưa được liên kết" });
      const body = await readBody(request);
      const defaultCaption = String(body.default_caption ?? "").trim().slice(0, 10000);
      const description = String(body.description ?? "").trim().slice(0, 1200);
      const text =
        "DYNA CẦN CAPTION CHO VIDEO\n\n" +
        "Hãy Reply chính tin nhắn này và gửi caption bạn muốn dùng. " +
        "Relay sẽ chờ đến khi nhận được reply rồi mới đăng video.\n\n" +
        `Hồ sơ: ${body.profile_name || body.profile_id || "-"}\n` +
        `Nguồn: ${body.source_label || "-"}\n` +
        `Video: ${body.video_id || "-"}\n\n` +
        `Mô tả nguồn:\n${description || "(trống)"}\n\n` +
        `Caption hiện tại:\n${defaultCaption || "(trống)"}`;
      const sent = await telegram(env, "sendMessage", {
        chat_id: device.chat_id,
        text: text.slice(0, 4000),
        disable_web_page_preview: true,
      });
      let pinned = false;
      let pinError = "";
      if (body.pin_message === true) {
        try {
          await telegram(env, "pinChatMessage", {
            chat_id: device.chat_id,
            message_id: Number(sent.message_id),
            disable_notification: true,
          });
          pinned = true;
        } catch (error) {
          pinError = String((error as Error).message);
        }
      }
      const requestId = randomToken(18);
      const now = Date.now();
      await env.DB.prepare(
        "INSERT INTO captions (request_id, device_id, chat_id, message_id, status, default_caption, pinned, created_at, updated_at) " +
          "VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
      )
        .bind(requestId, device.device_id, device.chat_id, Number(sent.message_id), defaultCaption, pinned ? 1 : 0, now, now)
        .run();
      return json({ available: true, request_id: requestId, pinned, pin_error: pinError });
    }

    const captionMatch = path.match(/^\/api\/telegram\/captions\/([A-Za-z0-9_-]{1,128})$/);
    if (captionMatch && method === "GET") {
      const row = await env.DB.prepare("SELECT status, caption FROM captions WHERE request_id = ? AND device_id = ?")
        .bind(captionMatch[1], device.device_id)
        .first<{ status: string; caption: string }>();
      return json(row ? { status: row.status, caption: row.caption || "" } : { status: "missing", caption: "" });
    }
  } catch (error) {
    return fail(502, String((error as Error).message || error));
  }
  return fail(404, "Not found");
}

// ---------------------------------------------------------------------------------------------
// Telegram webhook
// ---------------------------------------------------------------------------------------------

async function deviceForChat(env: Env, chatId: string): Promise<Device | null> {
  return env.DB.prepare("SELECT device_id, chat_id, chat_name, linked_at FROM devices WHERE chat_id = ?")
    .bind(chatId)
    .first<Device>();
}

async function handleMessage(env: Env, message: Json): Promise<void> {
  const text = String(message.text ?? message.caption ?? "").trim();
  const chat = message.chat || {};
  const chatId = String(chat.id ?? "");
  if (!chatId) return;

  if (text.startsWith("/start")) {
    const parts = text.split(/\s+/, 2);
    const code = (parts[1] || "").toUpperCase();
    if (!code) {
      await telegram(env, "sendMessage", { chat_id: chatId, text: "Mở Relay > Cài đặt > Telegram để lấy mã liên kết." });
      return;
    }
    if (!(await hit(env, `start:${chatId}`, 10, 600_000))) return;
    const now = Date.now();
    const row = await env.DB.prepare("SELECT device_id FROM link_codes WHERE code = ? AND expires_at > ?")
      .bind(code, now)
      .first<{ device_id: string }>();
    if (!row) {
      await telegram(env, "sendMessage", {
        chat_id: chatId,
        text: "Mã liên kết không hợp lệ hoặc đã hết hạn. Hãy tạo mã mới trong Relay.",
      });
      return;
    }
    const name = String(chat.title || message.from?.first_name || "Telegram");
    // A Telegram chat belongs to a single Relay install.
    await env.DB.prepare("UPDATE devices SET chat_id = NULL, chat_name = NULL, linked_at = NULL WHERE chat_id = ? AND device_id != ?")
      .bind(chatId, row.device_id)
      .run();
    await env.DB.prepare("UPDATE devices SET chat_id = ?, chat_name = ?, linked_at = ? WHERE device_id = ?")
      .bind(chatId, name, now, row.device_id)
      .run();
    await env.DB.prepare("DELETE FROM link_codes WHERE device_id = ?").bind(row.device_id).run();
    await telegram(env, "sendMessage", {
      chat_id: chatId,
      text: "Đã liên kết Telegram với Relay. Từ giờ bạn sẽ nhận thông báo tại đây.",
    });
    return;
  }

  const command = text.match(/^\/(tat|mute|bat|unmute)(?:@\w+)?(?:\s|$)/i);
  if (command) {
    const device = await deviceForChat(env, chatId);
    if (!device) {
      await telegram(env, "sendMessage", { chat_id: chatId, text: "Telegram này chưa được liên kết với Relay." });
      return;
    }
    const mute = ["tat", "mute"].includes(command[1].toLowerCase());
    try {
      await setMuted(env, device.device_id, mute);
      await telegram(env, "sendMessage", {
        chat_id: chatId,
        text: mute
          ? "Đã tắt thông báo từ Relay. Gửi /bat để bật lại."
          : "Đã bật lại thông báo từ Relay. Gửi /tat để tắt.",
      });
    } catch {
      await telegram(env, "sendMessage", { chat_id: chatId, text: "Máy chủ Relay chưa hỗ trợ tắt thông báo. Hãy cập nhật máy chủ." });
    }
    return;
  }

  const replyTo = message.reply_to_message?.message_id;
  if (replyTo && text) {
    const result = await env.DB.prepare(
      "UPDATE captions SET status = 'selected', caption = ?, updated_at = ? " +
        "WHERE chat_id = ? AND message_id = ? AND status = 'pending' RETURNING pinned",
    )
      .bind(text.slice(0, 10000), Date.now(), chatId, Number(replyTo))
      .first<{ pinned: number }>();
    if (!result) return;
    if (result.pinned) {
      try {
        await telegram(env, "unpinChatMessage", { chat_id: chatId, message_id: Number(replyTo) });
      } catch {
        // best effort
      }
    }
    try {
      await telegram(env, "sendMessage", {
        chat_id: chatId,
        text: "Relay đã nhận caption và sẽ tiếp tục đăng video.",
        reply_to_message_id: Number(message.message_id || 0),
      });
    } catch {
      // best effort
    }
  }
}

async function handleCallback(env: Env, call: Json): Promise<void> {
  const parts = String(call.data ?? "").split(":");
  const chatId = String(call.message?.chat?.id ?? "");
  let answer = "";
  const kind = parts[0];
  if (parts.length < 3 || !chatId || !["ai", "job", "cap"].includes(kind)) {
    if (call.id) await telegram(env, "answerCallbackQuery", { callback_query_id: call.id });
    return;
  }
  const device = await deviceForChat(env, chatId);

  if (kind === "cap") {
    const requestId = parts[1];
    const action = parts[2];
    const row = await env.DB.prepare("SELECT default_caption FROM captions WHERE request_id = ? AND chat_id = ? AND status = 'pending'")
      .bind(requestId, chatId)
      .first<{ default_caption: string }>();
    if (!row) {
      answer = "Yêu cầu này đã được xử lý hoặc hết hạn.";
    } else {
      const skipped = action === "skip";
      await env.DB.prepare("UPDATE captions SET status = ?, caption = ?, updated_at = ? WHERE request_id = ? AND status = 'pending'")
        .bind(skipped ? "skipped" : "selected", skipped ? "" : row.default_caption || "", Date.now(), requestId)
        .run();
      answer = "Đã ghi nhận caption.";
    }
  } else if (!device) {
    answer = "Telegram này chưa được liên kết với Relay.";
  } else if (kind === "job") {
    const profile = parts[1];
    const video = parts.slice(2).join(":");
    const id = await createRemoteAction(env, device, chatId, [
      { type: "cancel_video", args: { profile_id: profile, video_id: video } },
    ]);
    answer =
      id && (await confirmRemoteAction(env, device.device_id, chatId, id))
        ? "Đã yêu cầu huỷ video. Relay sẽ xử lý khi đang trực tuyến."
        : "Không thể yêu cầu huỷ video.";
  } else {
    const requestId = parts[1];
    const decision = parts[2];
    if (decision === "confirm") {
      if (await confirmRemoteAction(env, device.device_id, chatId, requestId)) {
        answer = "Đã xác nhận. Relay desktop sẽ thực hiện khi đang trực tuyến.";
        await sendText(env, chatId, "Đã xác nhận thao tác. Relay sẽ thực hiện ngay khi ứng dụng desktop đang mở.");
      } else {
        answer = "Lệnh đã hết hạn hoặc đã được xử lý.";
      }
    } else if (decision === "cancel") {
      answer = (await cancelRemoteAction(env, device.device_id, chatId, requestId))
        ? "Đã hủy thao tác."
        : "Lệnh đã hết hạn hoặc đã được xử lý.";
    } else {
      answer = "Thao tác không hợp lệ.";
    }
  }
  await telegram(env, "answerCallbackQuery", { callback_query_id: call.id, text: answer });
}

async function webhook(request: Request, env: Env): Promise<Response> {
  const secret = request.headers.get("x-telegram-bot-api-secret-token") || "";
  if (!env.TELEGRAM_WEBHOOK_SECRET || !safeEqual(secret, env.TELEGRAM_WEBHOOK_SECRET)) return fail(403, "Forbidden");
  const update = await readBody(request);
  try {
    if (update.callback_query) await handleCallback(env, update.callback_query);
    else if (update.message) await handleMessage(env, update.message);
  } catch (error) {
    // Answer 200 so Telegram does not redeliver the same update forever.
    console.warn("telegram update failed", String((error as Error).message || error));
  }
  return json({ ok: true });
}

// ---------------------------------------------------------------------------------------------
// Entry points
// ---------------------------------------------------------------------------------------------

export async function purge(env: Env, now = Date.now()): Promise<void> {
  const day = 24 * 3600_000;
  await env.DB.batch([
    env.DB.prepare("DELETE FROM link_codes WHERE expires_at <= ?").bind(now),
    env.DB.prepare("DELETE FROM rate_limits WHERE expires_at <= ?").bind(now),
    env.DB.prepare("DELETE FROM remote_actions WHERE created_at <= ?").bind(now - day),
    env.DB.prepare("DELETE FROM captions WHERE created_at <= ?").bind(now - 7 * day),
    env.DB.prepare("DELETE FROM devices WHERE last_seen <= ? AND chat_id IS NULL").bind(now - 90 * day),
  ]);
}

export async function handle(request: Request, env: Env): Promise<Response> {
  const path = new URL(request.url).pathname.replace(/\/+$/, "") || "/";
  if (path === "/telegram/webhook" && request.method === "POST") return webhook(request, env);
  if (path.startsWith("/api/")) return api(request, env, path);
  return fail(404, "Not found");
}

export default {
  fetch: handle,
  async scheduled(_event: unknown, env: Env): Promise<void> {
    await purge(env);
  },
};
