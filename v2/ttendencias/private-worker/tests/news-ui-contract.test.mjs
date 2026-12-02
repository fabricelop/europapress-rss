import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const js=readFileSync(new URL('../web-source/news.js',import.meta.url),'utf8');

test('all news mutations carry the same security header as Trends',()=>{
 const posts=js.match(/fetch\("\/api\/news-master-action"[^;]*/g)||[];
 assert.equal(posts.length,2);
 for(const post of posts)assert.match(post,/"x-ttv2-action":"1"/);
});

test('news uses fixed cards, without source links or green Noticia status',()=>{
 assert.match(js,/node\("article","news-card"\)/);
 assert.doesNotMatch(js,/node\("details","news-card"\)/);
 assert.doesNotMatch(js,/node\("ul","news-sources"\)/);
 assert.doesNotMatch(js,/"news-status ready"/);
});

test('P-X uses the BOL story permanent URL, while radar keeps the Site home',()=>{
 assert.ok(js.includes('const publicSite="https://ttactualidad.rainyraven22.chatgpt.site/";'));
 assert.ok(js.includes('if(item.origin!=="trend_hourly")return publicSite;'));
 assert.ok(js.includes('const expected=publicSite+"noticias/"+item.id;'));
 assert.ok(js.includes('return item.permalink===expected?item.permalink:expected;'));
 assert.ok(js.includes('const link=publicationUrl(item);'));
 assert.ok(js.includes('item.x_text+"\\n"+link'));
 assert.ok(js.includes('const caption=item.title.slice(0,280-link.length-1)+" "+link;'));
 assert.ok(!js.includes('item.x_text+" "+publicSite'));
 assert.ok(!js.includes('const caption=item.title.slice(0,280-publicSite.length'));
 assert.ok(!js.includes('const link=item.url;'));
 assert.match(js,/"PU ✓":"PU"/);
});
test('P-IA and Copy X share exactly the same BOL permalink as P-X',()=>{
 assert.ok(js.includes('const text=item.x_text+"\\n"+publicationUrl(item);'));
 assert.ok(js.includes('navigator.clipboard.writeText(item.x_text+"\\n"+publicationUrl(item))'));
 assert.ok(!js.includes('navigator.clipboard.writeText(item.x_text+" "+publicSite)'));
});

test('BOL cards offer manual P-IA with their already-authorized image and X copy',()=>{
 assert.match(js,/item\.origin==="trend_hourly"&&item\.image_url/);
 assert.match(js,/node\("button","publish-action","P-IA"\)/);
 assert.match(js,/navigator\.share\(\{files:\[file\],text\}\)/);
 assert.match(js,/navigator\.clipboard\.writeText\(text\)/);
 assert.match(js,/item\.id\+"\."\+ext/);
 assert.match(js,/pia\.disabled=!!item\.published_at/);
 assert.doesNotMatch(js,/P-IA[^\n]*action\(item,"published"\)/);
 assert.doesNotMatch(js,/P-IA[^\n]*\/api\/news-master-action/);
});


test('BOL P-IA and preview use authenticated same-origin images (CSP connect-src self)',()=>{
 assert.ok(js.includes('const bolImageUrl=item=>"/api/news-master-image/"+encodeURIComponent(item.id);'));
 assert.ok(js.includes('image.src=bolImageUrl(item);'));
 assert.ok(js.includes('fetch(bolImageUrl(item),{credentials:"same-origin",cache:"no-store"})'));
 assert.ok(!js.includes('fetch(item.image_url'));
 assert.ok(!js.includes('image.src=item.image_url'));
 // Never revert permalinks or silently mark PU when preparing an image.
 assert.ok(js.includes('const text=item.x_text+"\\n"+publicationUrl(item);'));
 assert.ok(js.includes('pia.disabled=!!item.published_at'));
});

test('Radar health is rendered from the existing private news response, not a second request',()=>{
 assert.match(js,/renderRadarHealth\(data\)/);
 assert.ok(js.includes("Cobertura no disponible"));
 assert.ok(js.includes("Radar desactualizado"));
 assert.ok(js.includes("Radar · actualización no disponible"));
 assert.doesNotMatch(js,/fetch\([^\n]*source-health/);
});
