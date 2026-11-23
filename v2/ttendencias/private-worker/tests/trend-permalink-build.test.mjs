import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const source=readFileSync(new URL("../web-source/app.js",import.meta.url),"utf8");
const build=readFileSync(new URL("../scripts/build.mjs",import.meta.url),"utf8");
const canonical='const WEB_URL="https://ttactualidad.rainyraven22.chatgpt.site/tendencias/";';
const retired='https://fabricelop.github.io/europapress-rss/v2/';

test("Trend P-X and P-IA source reserves the verified, stable V1 permalink",()=>{
 assert.ok(source.includes(canonical));
 assert.ok(source.includes("const permalink=trendPermalink(item);"));
 assert.ok(source.includes("parts.push(permalink);"));
 assert.ok(source.includes("const text=tweetText(item.explanation,item);"));
 assert.ok(!source.includes(retired));
});

test("Private Worker builder must not rewrite permalinks back to the homepage",()=>{
 assert.ok(build.includes("const correctPublicUrl = '"+canonical+"';"));
 assert.ok(build.includes("if (!app.includes(correctPublicUrl)"));
 assert.ok(!build.includes("app = app.replace(oldPublicUrl"));
 assert.ok(!build.includes("Old public tweet URL not found"));
});
