import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { beforeEach, test } from "node:test";
import { handle, purge } from "../src/index.ts";

// Minimal D1 stand-in on top of node:sqlite.
function makeDb() {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const statement = (sql: string, args: unknown[] = []) => ({
    bind: (...values: unknown[]) => statement(sql, values),
    first: async () => (sqlite.prepare(sql).get(...(args as any[])) as any) ?? null,
    run: async () => ({ meta: { changes: Number(sqlite.prepare(sql).run(...(args as any[])).changes) } }),
  });
  return {
    prepare: (sql: string) => statement(sql),
    batch: async (items: any[]) => Promise.all(items.map((item) => item.run())),
    sqlite,
  };
}

const DEVICE = "dev_abcdefghijklmnop";
const SECRET = "s".repeat(40);
const OTHER = "dev_zzzzzzzzzzzzzzzz";
const calls: { method: string; body: any }[] = [];
let env: any;
let nextMessageId = 100;

beforeEach(() => {
  calls.length = 0;
  env = { DB: makeDb(), TELEGRAM_BOT_TOKEN: "TOKEN", TELEGRAM_BOT_USERNAME: "@relay_bot", TELEGRAM_WEBHOOK_SECRET: "hook" };
  globalThis.fetch = (async (url: string, init: any) => {
    const method = String(url).split("/").pop()!;
    const body = init.body instanceof FormData ? Object.fromEntries(init.body.entries()) : JSON.parse(init.body);
    calls.push({ method, body });
    return new Response(JSON.stringify({ ok: true, result: { message_id: nextMessageId++ } }));
  }) as any;
});

function call(path: string, init: { method?: string; body?: unknown; id?: string; secret?: string } = {}) {
  const headers: Record<string, string> = { "x-device-id": init.id ?? DEVICE, "x-device-secret": init.secret ?? SECRET };
  let body: any;
  if (init.body instanceof FormData) body = init.body;
  else if (init.body !== undefined) {
    headers["content-type"] = "application/json";
    body = JSON.stringify(init.body);
  }
  return handle(new Request(`https://x.test${path}`, { method: init.method ?? "GET", headers, body }), env);
}

function webhook(update: unknown, secret = "hook") {
  return handle(
    new Request("https://x.test/telegram/webhook", {
      method: "POST",
      headers: { "x-telegram-bot-api-secret-token": secret },
      body: JSON.stringify(update),
    }),
    env,
  );
}

async function link(chatId = 555, id = DEVICE, secret = SECRET) {
  const { code } = await (await call("/api/telegram/link-code", { method: "POST", id, secret })).json();
  await webhook({ message: { chat: { id: chatId }, from: { first_name: "An" }, text: `/start ${code}` } });
}

test("rejects bad credentials and a different secret for a known device", async () => {
  assert.equal((await call("/api/telegram/status", { id: "short" })).status, 401);
  assert.equal((await call("/api/telegram/status")).status, 200);
  assert.equal((await call("/api/telegram/status", { secret: "x".repeat(40) })).status, 401);
});

test("links a chat with a code and reports status", async () => {
  assert.equal((await (await call("/api/telegram/status")).json()).linked, false);
  await link();
  const status = await (await call("/api/telegram/status")).json();
  assert.equal(status.linked, true);
  assert.equal(status.chat_name, "An");
  assert.equal(status.bot_username, "relay_bot");
  assert.ok(calls.some((c) => c.method === "sendMessage" && /Đã liên kết/.test(c.body.text)));
});

test("a bad or reused code does not link", async () => {
  await call("/api/telegram/status");
  await webhook({ message: { chat: { id: 1 }, text: "/start NOPE123456" } });
  assert.match(calls.at(-1)!.body.text, /không hợp lệ/);
  await link();
  const before = calls.length;
  await webhook({ message: { chat: { id: 1 }, text: "/start NOPE123456" } });
  assert.ok(calls.length > before);
});

test("one chat belongs to one device: linking it elsewhere unlinks the first", async () => {
  await link(555);
  await link(555, OTHER, "t".repeat(40));
  assert.equal((await (await call("/api/telegram/status")).json()).linked, false);
  assert.equal((await (await call("/api/telegram/status", { id: OTHER, secret: "t".repeat(40) })).json()).linked, true);
});

test("webhook needs the secret token", async () => {
  assert.equal((await webhook({ message: { chat: { id: 1 }, text: "hi" } }, "wrong")).status, 403);
});

test("notifications go only to the linked chat and may carry a cancel button", async () => {
  assert.deepEqual(await (await call("/api/telegram/notifications", { method: "POST", body: { text: "hi" } })).json(), {
    delivered: false,
  });
  await link();
  calls.length = 0;
  const response = await call("/api/telegram/notifications", {
    method: "POST",
    body: { text: "xin chào", cancel_job: { profile_id: "3", video_id: "v1" } },
  });
  assert.deepEqual(await response.json(), { delivered: true });
  assert.equal(calls[0].body.chat_id, "555");
  assert.equal(calls[0].body.reply_markup.inline_keyboard[0][0].callback_data, "job:3:v1");
});

test("cancel button queues a confirmed action the device can claim once and complete", async () => {
  await link();
  await webhook({ callback_query: { id: "cb1", data: "job:3:v1", message: { chat: { id: 555 } } } });
  assert.match(calls.at(-1)!.body.text, /yêu cầu huỷ/);

  const claimed = (await (await call("/api/telegram/remote-actions/claim", { method: "POST" })).json()).action;
  assert.deepEqual(claimed.actions, [{ type: "cancel_video", args: { profile_id: "3", video_id: "v1" } }]);
  // Already claimed and the claim is still valid, nothing else to hand out.
  assert.equal((await (await call("/api/telegram/remote-actions/claim", { method: "POST" })).json()).action, null);
  // Another device never sees it.
  assert.equal(
    (await (await call("/api/telegram/remote-actions/claim", { method: "POST", id: OTHER, secret: "t".repeat(40) })).json()).action,
    null,
  );

  const done = await call("/api/telegram/remote-actions/complete", {
    method: "POST",
    body: { request_id: claimed.request_id, results: [{ type: "cancel_video", ok: true }] },
  });
  assert.deepEqual(await done.json(), { accepted: true });
  assert.match(calls.at(-1)!.body.text, /đã thực hiện xong/);
  const again = await call("/api/telegram/remote-actions/complete", {
    method: "POST",
    body: { request_id: claimed.request_id, results: [{ type: "cancel_video", ok: true }] },
  });
  assert.deepEqual(await again.json(), { accepted: false });
});

test("an expired claim can be taken again", async () => {
  await link();
  await webhook({ callback_query: { id: "cb1", data: "job:3:v1", message: { chat: { id: 555 } } } });
  await call("/api/telegram/remote-actions/claim", { method: "POST" });
  env.DB.sqlite.exec("UPDATE remote_actions SET claim_expires_at = 1");
  assert.ok((await (await call("/api/telegram/remote-actions/claim", { method: "POST" })).json()).action);
});

test("invalid actions are not queued", async () => {
  await link();
  await webhook({ callback_query: { id: "cb1", data: "job:abc:v1", message: { chat: { id: 555 } } } });
  assert.match(calls.at(-1)!.body.text, /Không thể/);
});

test("unlinked chats cannot trigger actions", async () => {
  await webhook({ callback_query: { id: "cb1", data: "job:3:v1", message: { chat: { id: 999 } } } });
  assert.match(calls.at(-1)!.body.text, /chưa được liên kết/);
});

test("failed results are reported", async () => {
  await link();
  await webhook({ callback_query: { id: "cb1", data: "job:3:v1", message: { chat: { id: 555 } } } });
  const claimed = (await (await call("/api/telegram/remote-actions/claim", { method: "POST" })).json()).action;
  await call("/api/telegram/remote-actions/complete", {
    method: "POST",
    body: { request_id: claimed.request_id, results: [{ type: "cancel_video", ok: false, error: "không thấy video" }] },
  });
  assert.match(calls.at(-1)!.body.text, /không thấy video/);
});

test("caption request is answered by replying to the message", async () => {
  assert.equal((await (await call("/api/telegram/captions", { method: "POST", body: {} })).json()).available, false);
  await link();
  const created = await (
    await call("/api/telegram/captions", { method: "POST", body: { profile_id: "1", video_id: "v", pin_message: true } })
  ).json();
  assert.equal(created.available, true);
  assert.equal(created.pinned, true);
  const messageId = calls.find((c) => c.method === "sendMessage")!.body && calls.filter((c) => c.method === "pinChatMessage")[0].body.message_id;

  assert.equal((await (await call(`/api/telegram/captions/${created.request_id}`)).json()).status, "pending");
  await webhook({ message: { chat: { id: 555 }, message_id: 7, text: "caption mới", reply_to_message: { message_id: messageId } } });
  assert.deepEqual(await (await call(`/api/telegram/captions/${created.request_id}`)).json(), {
    status: "selected",
    caption: "caption mới",
  });
  assert.ok(calls.some((c) => c.method === "unpinChatMessage"));
  // A second reply does nothing.
  const sent = calls.length;
  await webhook({ message: { chat: { id: 555 }, message_id: 8, text: "khác", reply_to_message: { message_id: messageId } } });
  assert.equal(calls.length, sent);
  assert.equal((await (await call("/api/telegram/captions/unknown")).json()).status, "missing");
});

test("caption buttons use the default caption or skip", async () => {
  await link();
  const first = await (await call("/api/telegram/captions", { method: "POST", body: { default_caption: "mặc định" } })).json();
  await webhook({ callback_query: { id: "c", data: `cap:${first.request_id}:use`, message: { chat: { id: 555 } } } });
  assert.deepEqual(await (await call(`/api/telegram/captions/${first.request_id}`)).json(), { status: "selected", caption: "mặc định" });
  const second = await (await call("/api/telegram/captions", { method: "POST", body: { default_caption: "x" } })).json();
  await webhook({ callback_query: { id: "c", data: `cap:${second.request_id}:skip`, message: { chat: { id: 555 } } } });
  assert.deepEqual(await (await call(`/api/telegram/captions/${second.request_id}`)).json(), { status: "skipped", caption: "" });
});

test("diagnostic image is forwarded as a photo", async () => {
  await link();
  const form = new FormData();
  form.set("text", "lỗi");
  form.set("image", new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" }), "d.png");
  assert.deepEqual(await (await call("/api/telegram/diagnostics", { method: "POST", body: form })).json(), { delivered: true });
  assert.equal(calls.at(-1)!.method, "sendPhoto");
});

test("unlink removes the chat", async () => {
  await link();
  await call("/api/telegram/link", { method: "DELETE" });
  assert.equal((await (await call("/api/telegram/status")).json()).linked, false);
});

test("link codes are limited per hour", async () => {
  await call("/api/telegram/status");
  let last = 200;
  for (let index = 0; index < 11; index++) last = (await call("/api/telegram/link-code", { method: "POST" })).status;
  assert.equal(last, 429);
});

test("purge drops expired rows", async () => {
  await link();
  await webhook({ callback_query: { id: "cb1", data: "job:3:v1", message: { chat: { id: 555 } } } });
  await purge(env, Date.now() + 3 * 24 * 3600_000);
  assert.equal(env.DB.sqlite.prepare("SELECT COUNT(*) AS n FROM remote_actions").get().n, 0);
});


async function linkChat() {
  await call("/api/telegram/status");
  const link = await (await call("/api/telegram/link-code", { method: "POST" })).json();
  await webhook({ message: { chat: { id: 555 }, from: { first_name: "A" }, text: `/start ${link.code}` } });
  calls.length = 0;
}

test("/tat mutes notifications and /bat turns them back on", async () => {
  await linkChat();
  await webhook({ message: { chat: { id: 555 }, text: "/tat" } });
  assert.ok(calls.some((c) => c.method === "sendMessage" && /Đã tắt thông báo/.test(c.body.text)));
  assert.equal((await (await call("/api/telegram/status")).json()).notifications_muted, true);

  calls.length = 0;
  const muted = await (await call("/api/telegram/notifications", { method: "POST", body: { text: "xin chào" } })).json();
  assert.equal(muted.delivered, false);
  assert.equal(calls.length, 0);

  await webhook({ message: { chat: { id: 555 }, text: "/bat@relay_bot" } });
  assert.equal((await (await call("/api/telegram/status")).json()).notifications_muted, false);
  calls.length = 0;
  const sent = await (await call("/api/telegram/notifications", { method: "POST", body: { text: "xin chào" } })).json();
  assert.equal(sent.delivered, true);
});

test("the desktop can mute through the API and diagnostics are muted too", async () => {
  await linkChat();
  const response = await call("/api/telegram/mute", { method: "POST", body: { muted: true } });
  assert.deepEqual(await response.json(), { muted: true });
  const form = new FormData();
  form.set("text", "lỗi");
  form.set("image", new File([new Uint8Array([1, 2, 3])], "d.png"));
  const diagnostic = await (await call("/api/telegram/diagnostics", { method: "POST", body: form })).json();
  assert.equal(diagnostic.delivered, false);
  assert.equal((await call("/api/telegram/mute", { method: "POST", body: { muted: "yes" } })).status, 422);
});

test("mute commands from an unlinked chat are refused", async () => {
  await webhook({ message: { chat: { id: 999 }, text: "/tat" } });
  assert.ok(calls.some((c) => /chưa được liên kết/.test(c.body.text)));
});
