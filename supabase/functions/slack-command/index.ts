// Slack の /release コマンドを受ける Supabase Edge Function。
// デプロイ: supabase functions deploy slack-command --no-verify-jwt
// 必要な秘密情報: SLACK_SIGNING_SECRET (SUPABASE_URL と SUPABASE_SERVICE_ROLE_KEY は自動で入る)

import { createClient } from "jsr:@supabase/supabase-js@2";
import {
  companyNameFromFeedTitle,
  extractChannelTitle,
  HELP_TEXT,
  normalizeQuery,
  parseCommand,
  parseInternalId,
  prtimesCompanyId,
  verifySlackSignature,
} from "./logic.ts";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});

type Company = { id: number; name: string };

function reply(text: string): Response {
  // ephemeral = 本人にだけ見える返信
  return new Response(JSON.stringify({ response_type: "ephemeral", text }), {
    headers: { "Content-Type": "application/json" },
  });
}

async function fetchPrtimesName(prtimesId: number): Promise<string | null> {
  try {
    const res = await fetch(`https://prtimes.jp/companyrdf.php?company_id=${prtimesId}`, {
      headers: { "User-Agent": "release-picker/0.1 (internal notification tool)" },
      signal: AbortSignal.timeout(2000), // Slack は3秒以内の応答を求める
    });
    if (!res.ok) return null;
    return companyNameFromFeedTitle(extractChannelTitle(await res.text()));
  } catch {
    return null;
  }
}

async function subscribe(userId: string, c: Company): Promise<string> {
  const { error } = await db
    .from("subscriptions")
    .upsert({ user_id: userId, company_id: c.id }, { onConflict: "user_id,company_id", ignoreDuplicates: true });
  if (error) throw error;
  return `✅ *${c.name}* を登録しました。次回の取得(毎時)以降に出た新着をDMでお知らせします。`;
}

async function add(userId: string, arg: string): Promise<string> {
  // 1. PR TIMES の URL
  const pid = prtimesCompanyId(arg);
  if (pid !== null) {
    const { data: existing } = await db.from("companies").select("id,name").eq("prtimes_company_id", pid).maybeSingle();
    let company = existing as Company | null;
    if (!company || company.name.startsWith("PR TIMES企業ID")) {
      const name = (await fetchPrtimesName(pid)) ?? company?.name ?? `PR TIMES企業ID ${pid}`;
      const { data, error } = await db
        .from("companies")
        .upsert({ name, prtimes_company_id: pid }, { onConflict: "prtimes_company_id" })
        .select("id,name")
        .single();
      if (error) throw error;
      company = data as Company;
    }
    return subscribe(userId, company);
  }

  // 2. 候補の番号
  const id = parseInternalId(arg);
  if (id !== null) {
    const { data } = await db.from("companies").select("id,name").eq("id", id).maybeSingle();
    if (!data) return `id:${id} の企業は見つかりませんでした。\`/release add 企業名\` で探し直してください。`;
    return subscribe(userId, data as Company);
  }

  // 3. 企業名で検索
  const q = normalizeQuery(arg);
  if (!q) return HELP_TEXT;
  const { data, error } = await db.from("companies").select("id,name").ilike("name", `%${q}%`).order("name").limit(10);
  if (error) throw error;
  // 別名(英語名など)でも探す
  const { data: aliasRows, error: aliasError } = await db
    .from("company_aliases")
    .select("companies(id,name)")
    .ilike("alias", `%${q}%`)
    .limit(10);
  if (aliasError) throw aliasError;
  const byId = new Map<number, Company>();
  for (const c of (data ?? []) as Company[]) byId.set(c.id, c);
  // deno-lint-ignore no-explicit-any
  for (const r of (aliasRows ?? []) as any[]) if (r.companies) byId.set(r.companies.id, r.companies as Company);
  const hits = [...byId.values()].slice(0, 10);
  const exact = hits.filter((c) => normalizeQuery(c.name) === q);
  if (exact.length === 1) return subscribe(userId, exact[0]);
  if (hits.length === 1) return subscribe(userId, hits[0]);
  if (hits.length === 0) {
    return [
      `「${arg}」に当たる企業はまだ一覧にありません。次のどちらかで登録できます。`,
      "• PR TIMES に企業ページがあれば、そのURLで登録(確実): `/release add https://prtimes.jp/main/html/searchrlp/company_id/15099`",
      `• 企業名だけで登録(@Press などは企業名で照合): \`/release new ${arg}\``,
    ].join("\n");
  }
  return [
    `「${arg}」の候補が ${hits.length} 件あります。番号で登録してください。`,
    ...hits.map((c) => `• \`/release add id:${c.id}\` ${c.name}`),
  ].join("\n");
}

async function createByName(userId: string, name: string): Promise<string> {
  const clean = name.trim();
  if (!clean) return HELP_TEXT;
  const { data: existing } = await db.from("companies").select("id,name").eq("name", clean).limit(1);
  let company = ((existing ?? []) as Company[])[0];
  if (!company) {
    const { data, error } = await db.from("companies").insert({ name: clean }).select("id,name").single();
    if (error) throw error;
    company = data as Company;
  }
  return subscribe(userId, company);
}

async function addAlias(id: number, alias: string): Promise<string> {
  const { data: company } = await db.from("companies").select("id,name").eq("id", id).maybeSingle();
  if (!company) return `id:${id} の企業は見つかりませんでした。\`/release list\` で番号を確認してください。`;
  const { error } = await db
    .from("company_aliases")
    .upsert({ company_id: id, alias }, { onConflict: "company_id,alias_key", ignoreDuplicates: true });
  if (error) throw error;
  return `🏷️ *${(company as Company).name}* に別名「${alias}」を追加しました。この表記のリリースも届くようになります。`;
}

async function addSite(userId: string, id: number, url: string): Promise<string> {
  const { data: company } = await db.from("companies").select("id,name").eq("id", id).maybeSingle();
  if (!company) return `id:${id} の企業は見つかりませんでした。\`/release list\` で番号を確認してください。`;
  const { error } = await db
    .from("company_sites")
    .upsert({ company_id: id, url, added_by: userId }, { onConflict: "company_id,url", ignoreDuplicates: true });
  if (error) throw error;
  await subscribe(userId, company as Company);
  return [
    `🌐 *${(company as Company).name}* の公式サイト ${url} を監視に追加しました。`,
    "次回の取得でいまの掲載内容を記録し、それ以降に増えた記事をDMでお知らせします。",
    "ニュース一覧やIRニュースの一覧ページを指定してください(トップページだと関係ない更新も届くことがあります)。",
  ].join("\n");
}

async function removeSite(id: number, url: string): Promise<string> {
  const { data, error } = await db.from("company_sites").delete().eq("company_id", id).eq("url", url).select("id");
  if (error) throw error;
  if (!data || data.length === 0) return `id:${id} の企業に ${url} は登録されていません。\`/release list\` で確認できます。`;
  return `🗑️ ${url} の監視をやめました。`;
}

type Site = { company_id: number; url: string; last_error: string | null };

async function mySubscriptions(userId: string): Promise<Company[]> {
  const { data, error } = await db.from("subscriptions").select("companies(id,name)").eq("user_id", userId);
  if (error) throw error;
  // deno-lint-ignore no-explicit-any
  return ((data ?? []) as any[]).map((r) => r.companies as Company).sort((a, b) => a.name.localeCompare(b.name, "ja"));
}

async function remove(userId: string, arg: string): Promise<string> {
  const mine = await mySubscriptions(userId);
  const id = parseInternalId(arg);
  const q = normalizeQuery(arg);
  const targets = id !== null ? mine.filter((c) => c.id === id) : mine.filter((c) => c.name.includes(q));
  if (targets.length === 0) return `登録中の企業に「${arg}」は見つかりませんでした。\`/release list\` で確認できます。`;
  if (targets.length > 1) {
    return ["複数当てはまります。番号で指定してください。", ...targets.map((c) => `• \`/release remove id:${c.id}\` ${c.name}`)].join("\n");
  }
  const { error } = await db.from("subscriptions").delete().eq("user_id", userId).eq("company_id", targets[0].id);
  if (error) throw error;
  return `🗑️ *${targets[0].name}* の登録を解除しました。`;
}

async function list(userId: string): Promise<string> {
  const mine = await mySubscriptions(userId);
  if (mine.length === 0) return "登録中の企業はありません。`/release add 企業名` で登録できます。";
  const { data: siteRows, error } = await db
    .from("company_sites")
    .select("company_id,url,last_error")
    .in("company_id", mine.map((c) => c.id));
  if (error) throw error;
  const lines = [`登録中の企業(${mine.length}社)`];
  for (const c of mine) {
    lines.push(`• ${c.name} (id:${c.id})`);
    for (const s of ((siteRows ?? []) as Site[]).filter((s) => s.company_id === c.id)) {
      lines.push(`    🌐 ${s.url}${s.last_error ? `  ⚠️ ${s.last_error}` : ""}`);
    }
  }
  return lines.join("\n");
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("ok");
  const body = await req.text();
  const ok = await verifySlackSignature(
    Deno.env.get("SLACK_SIGNING_SECRET") ?? "",
    req.headers.get("x-slack-request-timestamp"),
    req.headers.get("x-slack-signature"),
    body,
  );
  if (!ok) return new Response("invalid signature", { status: 401 });

  const form = new URLSearchParams(body);
  const userId = form.get("user_id");
  if (!userId) return reply("ユーザーを特定できませんでした。");

  try {
    const { error: userError } = await db
      .from("slack_users")
      .upsert({ id: userId }, { onConflict: "id", ignoreDuplicates: true });
    if (userError) throw userError;
    const cmd = parseCommand(form.get("text") ?? "");
    switch (cmd.action) {
      case "add":
        return reply(await add(userId, cmd.arg));
      case "remove":
        return reply(await remove(userId, cmd.arg));
      case "new":
        return reply(await createByName(userId, cmd.arg));
      case "alias":
        return reply(await addAlias(cmd.id, cmd.alias));
      case "site":
        return reply(await addSite(userId, cmd.id, cmd.url));
      case "unsite":
        return reply(await removeSite(cmd.id, cmd.url));
      case "list":
        return reply(await list(userId));
      default:
        return reply(HELP_TEXT);
    }
  } catch (e) {
    console.error(e);
    // 本人にだけ見える返信なので、原因の調査用にエラー内容を添える
    const detail = e && typeof e === "object" && "message" in e ? String((e as { message: unknown }).message) : String(e);
    return reply(`エラーが起きました。少し待ってからもう一度試してください。\n(詳細: ${detail.slice(0, 200)})`);
  }
});
