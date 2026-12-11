// Slack スラッシュコマンドの解釈と署名検証。Deno と Node のどちらでも動く純粋な関数だけを置く。

export type Command =
  | { action: "add"; arg: string }
  | { action: "remove"; arg: string }
  | { action: "new"; arg: string }
  | { action: "alias"; id: number; alias: string }
  | { action: "site"; id: number; url: string }
  | { action: "unsite"; id: number; url: string }
  | { action: "list" }
  | { action: "help" };

export function parseCommand(text: string): Command {
  const t = (text ?? "").trim().replace(/　/g, " ");
  const [head, ...rest] = t.split(/\s+/);
  const arg = rest.join(" ").trim();
  const verb = (head ?? "").toLowerCase();
  if (["add", "登録", "追加"].includes(verb) && arg) return { action: "add", arg };
  if (["remove", "rm", "delete", "解除", "削除"].includes(verb) && arg) return { action: "remove", arg };
  if (["new", "新規"].includes(verb) && arg) return { action: "new", arg };
  if (["alias", "別名"].includes(verb)) {
    const m = arg.match(/^id[:：]\s*(\d+)\s+(.+)$/i);
    if (m) return { action: "alias", id: Number(m[1]), alias: m[2].trim() };
  }
  if (["site", "サイト", "unsite", "サイト解除"].includes(verb)) {
    // Slack は URL を <https://...> や <https://...|表示名> の形で送ってくる
    const m = arg.match(/^id[:：]\s*(\d+)\s+<?(https?:\/\/[^\s|>]+)[^\s]*$/i);
    if (m) {
      const id = Number(m[1]);
      return verb === "site" || verb === "サイト" ? { action: "site", id, url: m[2] } : { action: "unsite", id, url: m[2] };
    }
  }
  if (["list", "ls", "一覧"].includes(verb)) return { action: "list" };
  return { action: "help" };
}

// 「株式会社」などを外して部分一致検索しやすくする
export function normalizeQuery(q: string): string {
  return q
    .replace(/株式会社|（株）|\(株\)|㈱|有限会社|合同会社/g, "")
    .replace(/[%_\\]/g, "")
    .trim();
}

// "id:12" → 12
export function parseInternalId(arg: string): number | null {
  const m = arg.trim().match(/^id[:：]\s*(\d+)$/i);
  return m ? Number(m[1]) : null;
}

// PR TIMES の企業ページ・記事・RSS の URL から企業IDを取り出す
export function prtimesCompanyId(arg: string): number | null {
  if (!arg.includes("prtimes.jp")) return null;
  const article = arg.match(/\/rd\/p\/\d+\.(\d+)\.html/);
  if (article) return Number(article[1]);
  const page = arg.match(/company_id[\/=](\d+)/);
  return page ? Number(page[1]) : null;
}

// 企業別RSSのチャンネル名 "株式会社LIXIL【プレスリリース】 by PR TIMES" から企業名を取り出す
export function companyNameFromFeedTitle(title: string | null | undefined): string | null {
  if (!title) return null;
  const name = title.replace(/【.*$/, "").replace(/\s*by PR TIMES\s*$/, "").trim();
  return name || null;
}

export function extractChannelTitle(xml: string): string | null {
  const head = xml.split(/<item\b/)[0];
  const m = head.match(/<title>([\s\S]*?)<\/title>/);
  return m ? m[1].trim() : null;
}

export const HELP_TEXT = [
  "*リリースピッカーの使い方*",
  "`/release add 企業名` 企業を登録(候補が複数あれば番号つきで表示)",
  "`/release add id:12` 候補の番号で登録",
  "`/release add https://prtimes.jp/main/html/searchrlp/company_id/...` PR TIMES の企業ページURLで登録",
  "`/release new 企業名` 一覧に無い企業を企業名だけで登録(@Press などは企業名で照合)",
  "`/release alias id:12 英語名など` 別名を追加(外資の英語表記・旧社名・ブランド名など)",
  "`/release site id:12 https://...` 企業の公式サイトのニュース・IRページを監視に追加",
  "`/release unsite id:12 https://...` 公式サイトの監視をやめる",
  "`/release remove 企業名` または `/release remove id:12` 登録を解除",
  "`/release list` 登録中の企業を表示",
].join("\n");

const enc = new TextEncoder();

function hex(buf: ArrayBuffer): string {
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

// https://api.slack.com/authentication/verifying-requests-from-slack
export async function verifySlackSignature(
  signingSecret: string,
  timestamp: string | null,
  signature: string | null,
  body: string,
  nowSeconds: number = Math.floor(Date.now() / 1000),
): Promise<boolean> {
  if (!timestamp || !signature) return false;
  if (Math.abs(nowSeconds - Number(timestamp)) > 60 * 5) return false; // リプレイ対策
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(signingSecret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const mac = await crypto.subtle.sign("HMAC", key, enc.encode(`v0:${timestamp}:${body}`));
  return timingSafeEqual(`v0=${hex(mac)}`, signature);
}
