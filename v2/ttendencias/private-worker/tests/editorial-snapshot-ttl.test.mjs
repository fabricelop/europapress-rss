import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const source=readFileSync(new URL("../src/index.js",import.meta.url),"utf8");
const implementation=source.match(/function editorialSnapshotTtlMs\(\)\{[\s\S]*?\n\}/)?.[0];

test("permanent three minute shared snapshot survives daily quota reset",()=>{
 assert.ok(implementation);
 const ttl=instant=>new Function("Date",implementation+";return editorialSnapshotTtlMs()")({now:()=>instant,parse:Date.parse});
 for(const at of ["2026-11-24T23:59:59Z","2026-11-25T00:00:00Z","2026-12-01T00:00:00Z"])
   assert.equal(ttl(Date.parse(at)),180000);
 assert.match(source,/if\(request.method==="POST"&&response.ok\)await clearEditorialOverridesCache/);
 assert.match(source,/max-age=45/);
});
