// Advisory only. Uses the already-authorized master projection; no I/O or writes.
const DAY=86400000;
const STOP=new Set('a al algo ante bajo con contra cual cuando de del desde donde durante e el ella ellos en entre era es esa ese esta este estos fue ha han hasta hay la las le les lo los mas me mi mientras muy ni no nos o para pero por porque que quien se sin sobre son su sus te tras tu un una unas uno unos y ya hoy ayer nuevo nueva ultima ultimas noticia noticias video directo'.split(' '));
const GENERIC=new Set('gobierno presidente ministro partido pais personas persona anos ano millones euros mundo ciudad estado politica caso equipo actor actriz muerte muere muertos fallece fallecido fallecidos anuncia confirma afirma declara presenta nuevo nueva victoria gana pierde elecciones'.split(' '));
const idPattern=/^ttn2-[a-f0-9]{24}$/;
const time=v=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(v)?Date.parse(v):NaN;
const tokenize=v=>new Set((v.slice(0,500).replace(/\\[nr]/g,' ').normalize('NFD').replace(/\p{M}/gu,'').toLowerCase().match(/[a-z0-9]+/g)||[]).filter(x=>x.length>=3&&!STOP.has(x)&&!/^\d+$/.test(x)));
const numbers=v=>new Set(v.slice(0,500).match(/\b\d+(?:[.,]\d+)?\b/g)||[]);
export function canonicalSource(v){try{const u=new URL(v);if(u.protocol!=='https:'||u.username||u.password||u.port||u.pathname==='/')return null;u.hash='';for(const k of [...u.searchParams.keys()])if(/^utm_/i.test(k)||['fbclid','gclid','mc_cid','mc_eid'].includes(k))u.searchParams.delete(k);u.searchParams.sort();return u.hostname.replace(/^www\./,'')+u.pathname.replace(/\/$/,'')+u.search;}catch{return null;}}
function prepare(row){if(!idPattern.test(row?.id||'')||typeof row.title!=='string'||!row.title.trim()||!Number.isFinite(time(row.verified_at)))return null;const at=time(row.arrived_at||row.verified_at);if(!Number.isFinite(at))return null;const words=tokenize(row.title);return {row,at,words,specific:[...words].filter(x=>!GENERIC.has(x)),numbers:numbers(row.title),urls:new Set((row.sources||[]).slice(0,20).map(s=>canonicalSource(s.url)).filter(Boolean))};}
function compare(a,b){if(a.row.id===b.row.id||Math.abs(a.at-b.at)>7*DAY)return null;let common=0,specific=0;for(const w of a.words)if(b.words.has(w)){common++;if(!GENERIC.has(w))specific++;}if(common<2||specific<1)return null;const conflicting=a.numbers.size&&b.numbers.size&&![...a.numbers].some(x=>b.numbers.has(x));if([...a.urls].some(x=>b.urls.has(x)))return {score:0.98,reason:'SHARED_SOURCE',numbers_differ:!!conflicting};if(conflicting||common<3||specific<2)return null;const score=.65*(2*common/(a.words.size+b.words.size))+.35*(common/Math.min(a.words.size,b.words.size));return score>=.58?{score:Math.round(score*1000)/1000,reason:'HEADLINE_SIMILARITY',numbers_differ:false}:null;}
export function relatePage(catalog,page){
 if(!Array.isArray(catalog)||!Array.isArray(page)||page.length>40)throw Error('RELATED_INPUT_INVALID');
 if(!page.length)return [];
 const times=page.map(x=>time(x.arrived_at||x.verified_at)).filter(Number.isFinite);
 if(!times.length)throw Error('RELATED_INVALID_DATE');
 const min=Math.min(...times)-7*DAY,max=Math.max(...times)+7*DAY;
 const recent=catalog.filter(x=>{const t=time(x.arrived_at||x.verified_at);return t>=min&&t<=max;});
 if(recent.length>1000)throw Error('RELATED_CATALOG_LIMIT');
 const by=new Map(),index=new Map();
 for(const r of recent){const x=prepare(r);if(!x)continue;if(by.has(r.id))throw Error('RELATED_DUPLICATE_ID');by.set(r.id,x);for(const w of x.specific){if(!index.has(w))index.set(w,[]);index.get(w).push(x);}}
 let comparisons=0;
 return page.map(row=>{
  const a=by.get(row.id);if(!a||a.row.verified_at!==row.verified_at||a.row.title!==row.title)throw Error('RELATED_ID_CHANGED');
  const candidates=new Set(a.specific.flatMap(w=>index.get(w)||[]));
  const hits=[];
  for(const b of candidates){if(++comparisons>12000)throw Error('RELATED_COMPARISON_LIMIT');const match=compare(a,b);if(match)hits.push({id:b.row.id,verified_at:b.row.verified_at,kind:b.row.origin==='trend_hourly'?'BOL':'RADAR',title:b.row.title,arrived_at:b.row.arrived_at||b.row.verified_at,published:!!b.row.published_at,...match});}
  hits.sort((a,b)=>b.score-a.score||time(b.arrived_at)-time(a.arrived_at)||a.id.localeCompare(b.id));
  return {...row,related:hits.slice(0,5),related_count:hits.length};
 });
}
