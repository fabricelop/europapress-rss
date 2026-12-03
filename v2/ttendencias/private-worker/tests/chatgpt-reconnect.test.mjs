import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
const html=readFileSync(new URL("../web-source/index.html",import.meta.url),"utf8");
const app=readFileSync(new URL("../web-source/app.js",import.meta.url),"utf8");
test("reconnect button uses explicit local user action and mobile guidance",()=>{
 assert.match(html,/id="chatgpt-reconnect" type="button">Reconectar ChatGPT/);
 assert.equal((html.match(/ttv2-reconnect:\/\/login/g)||[]).length,1);
 assert.match(html,/id="chatgpt-reconnect-mobile" hidden/);
 assert.match(html,/id="chatgpt-reconnect-windows" hidden/);
 assert.match(app,/editorial_failure\?\.code==="chat_not_ready"/);
 assert.match(app,/\$\("chatgpt-reconnect-dialog"\)\.showModal\(\)/);
 assert.match(app,/\$\("chatgpt-reconnect-windows"\)\.hidden=!windows/);
 assert.doesNotMatch(app,/fetch\([^)]*reconnect/i);
});
