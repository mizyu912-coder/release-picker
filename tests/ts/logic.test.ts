import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import {
  companyNameFromFeedTitle, extractChannelTitle, normalizeQuery, parseCommand,
  parseInternalId, prtimesCompanyId, verifySlackSignature,
} from "../../supabase/functions/slack-command/logic.ts";

test("parseCommand", () => {
  assert.deepEqual(parseCommand("add トヨタ"), { action: "add", arg: "トヨタ" });
  assert.deepEqual(parseCommand("登録　株式会社 LIXIL"), { action: "add", arg: "株式会社 LIXIL" });
  assert.deepEqual(parseCommand("remove id:3"), { action: "remove", arg: "id:3" });
  assert.deepEqual(parseCommand("list"), { action: "list" });
  assert.deepEqual(parseCommand("new 株式会社テスト"), { action: "new", arg: "株式会社テスト" });
  assert.deepEqual(parseCommand("alias id:12 Salesforce Japan"), { action: "alias", id: 12, alias: "Salesforce Japan" });
  assert.deepEqual(parseCommand("別名 ID：3 ABC"), { action: "alias", id: 3, alias: "ABC" });
  assert.deepEqual(parseCommand("alias Salesforce"), { action: "help" });
  assert.deepEqual(parseCommand(""), { action: "help" });
  assert.deepEqual(parseCommand("add"), { action: "help" });
});

test("helpers", () => {
  assert.equal(normalizeQuery("株式会社 LIXIL"), "LIXIL");
  assert.equal(normalizeQuery("100%_"), "100");
  assert.equal(parseInternalId("id:12"), 12);
  assert.equal(parseInternalId("ID：7"), 7);
  assert.equal(parseInternalId("トヨタ"), null);
  assert.equal(prtimesCompanyId("https://prtimes.jp/main/html/searchrlp/company_id/15099"), 15099);
  assert.equal(prtimesCompanyId("https://prtimes.jp/main/html/rd/p/000000802.000015099.html"), 15099);
  assert.equal(prtimesCompanyId("https://example.com/company_id/1"), null);
  assert.equal(companyNameFromFeedTitle("株式会社LIXIL【プレスリリース】 by PR TIMES"), "株式会社LIXIL");
  assert.equal(extractChannelTitle("<channel><title>A</title></channel><item><title>B</title></item>"), "A");
});

test("verifySlackSignature", async () => {
  const secret = "8f742231b10e8888abcd99yyyzzz85a5";
  const ts = "1531420618";
  const body = "token=x&command=%2Frelease&text=list";
  const sig = "v0=" + createHmac("sha256", secret).update(`v0:${ts}:${body}`).digest("hex");
  assert.equal(await verifySlackSignature(secret, ts, sig, body, 1531420618), true);
  assert.equal(await verifySlackSignature(secret, ts, sig, body + "x", 1531420618), false);
  assert.equal(await verifySlackSignature(secret, ts, sig, body, 1531420618 + 3600), false);
  assert.equal(await verifySlackSignature(secret, null, sig, body), false);
});

test("parseCommand site", () => {
  assert.deepEqual(parseCommand("site id:12 https://example.co.jp/news/"), { action: "site", id: 12, url: "https://example.co.jp/news/" });
  assert.deepEqual(parseCommand("site id:12 <https://example.co.jp/ir/news.html>"), { action: "site", id: 12, url: "https://example.co.jp/ir/news.html" });
  assert.deepEqual(parseCommand("サイト ID：3 <https://example.co.jp/news|example.co.jp/news>"), { action: "site", id: 3, url: "https://example.co.jp/news" });
  assert.deepEqual(parseCommand("unsite id:12 https://example.co.jp/news/"), { action: "unsite", id: 12, url: "https://example.co.jp/news/" });
  assert.deepEqual(parseCommand("site https://example.co.jp/"), { action: "help" });
});
