// TTV3 sports follow-up: pure policy layer; not connected to production.
// A trusted upstream must verify motive and fixtureId before calling decideTrend.
export function normalizeFixture(raw, observedAt) {
  const f=raw?.fixture, h=raw?.teams?.home, a=raw?.teams?.away;
  if (!Number.isSafeInteger(f?.id)||!h?.name||!a?.name||!Number.isFinite(Date.parse(observedAt))) return null;
  const code=f.status?.short;
  const states={TBD:"PREMATCH",NS:"PREMATCH","1H":"LIVE",HT:"BREAK","2H":"LIVE",ET:"EXTRA_TIME",BT:"BREAK",P:"PENALTIES",SUSP:"SUSPENDED",INT:"INTERRUPTED",LIVE:"LIVE",FT:"FINAL",AET:"FINAL",PEN:"FINAL",PST:"POSTPONED",CANC:"CANCELLED",ABD:"ABANDONED",AWD:"ADMIN_RESULT",WO:"ADMIN_RESULT"};
  const score=[raw.goals?.home,raw.goals?.away];
  return {id:String(f.id),home:h.name,away:a.name,competition:raw.league?.name??null,kickoff:f.date??null,state:states[code]??"UNKNOWN",code:code??null,minute:Number.isInteger(f.status?.elapsed)?f.status.elapsed:null,extra:Number.isInteger(f.status?.extra)?f.status.extra:null,score:score.every(x=>Number.isInteger(x)&&x>=0)?score:null,penalties:[raw.score?.penalty?.home,raw.score?.penalty?.away].every(x=>Number.isInteger(x)&&x>=0)?[raw.score.penalty.home,raw.score.penalty.away]:null,observedAt};
}

export function fresh(match, now, maxAgeMs=5*60*1000) {
  const delta=Date.parse(now)-Date.parse(match?.observedAt);
  return Number.isFinite(delta)&&delta>=0&&delta<=maxAgeMs;
}

export function decideTrend(trend, match, now) {
  if (trend.published||trend.dismissed) return "IGNORE";
  if (trend.manualOverride) return "MAIN";
  if (!match||trend.fixtureId!==match.id||trend.linkVerified!==true||!fresh(match,now)) return "MAIN";
  if (["GOAL","RED_CARD","CONFIRMED_INJURY","RECORD","INDEPENDENT_NEWS"].includes(trend.motive)) return "MAIN";
  if (!["TEAM","MATCH","PROVISIONAL_SCORE","MATCH_PREVIEW","GENERAL_MATCH_REACTION"].includes(trend.motive)) return "MAIN";
  if (["PREMATCH","LIVE","BREAK","EXTRA_TIME","PENALTIES"].includes(match.state)) return "HOLD";
  return "MAIN";
}

export function reconcileHeld(held, match, now) {
  if (held.published||held.dismissed) return "IGNORE";
  if (held.finalDelivered||held.finalQueued) return "NO_DUPLICATE";
  if (!match||held.fixtureId!==match.id||!fresh(match,now)) return "KEEP_STALE";
  if (match.state==="FINAL"&&match.score&&(["FT","AET"].includes(match.code)||(match.code==="PEN"&&match.penalties))) return "QUEUE_FINAL";
  if (["POSTPONED","CANCELLED","ABANDONED","ADMIN_RESULT"].includes(match.state)) return "QUEUE_REVIEW";
  return "KEEP";
}

export function panelGroups(holds, matches) {
  const grouped=new Map();
  for (const t of holds) {
    if(t.dismissed||t.published||t.finalDelivered) continue;
    if(!grouped.has(t.fixtureId)) grouped.set(t.fixtureId,{fixtureId:t.fixtureId,match:matches.find(m=>m.id===t.fixtureId)??null,trends:[]});
    grouped.get(t.fixtureId).trends.push({trendId:t.trendId,name:t.name,rank:t.rank??null,top30:t.top30!==false,action:"EXPLAIN"});
  }
  return [...grouped.values()].map(g=>({...g,trends:g.trends.sort((a,b)=>(a.rank??999)-(b.rank??999))}));
}

export function pollIntervalSeconds({trackedCount,remainingCalls,activeHours=4,reserve=10}) {
  if(trackedCount===0||remainingCalls<=reserve) return null;
  const batches=Math.ceil(trackedCount/20);
  return Math.max(120,Math.ceil(activeHours*3600*batches/(remainingCalls-reserve)));
}
