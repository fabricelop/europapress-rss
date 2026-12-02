# V3 DELAY integration contract
Default disabled in staged SQL. Existing one-minute manual cloud tick drives due requests; no new cron or paid API.
Site (private, owner-only) must route via existing owner-authenticated Edge function using service_role, never expose service_role:
- public.ttv3_delay(owner,'list',{}) -> READY / DISABLED.
- set with {trend_id,identity,revision,entered_top30_at,until:ISO UTC}; WAITING and exact request_id.
- cancel / finish with exact original identity/revision/entry and request_id; CANCELLED or REFRESHING.
- ttv3_editorial read projects delay.state/until/request_id and delay_previous {revision,editorial_job_id,summary,text,explained_at,image_job_id}.
- WAITING keeps original row; disable REI-T/RE-X/IA/REI-IA while waiting; no extra R. REFRESHING displays old text separately if new text is pending, old image separately until new is verified. Don't use old image in publishing/new revision. Previous image read via ttv3_image_asset(display) only.
- DELAY reaching time enqueues one priority rei_t with explicit current-fact verification; existing V3 consumer/tanda must actually process it. No fake immediate auto ChatGPT launch.
- Server rejects active jobs and reserved links/batches; wait/cancel existing reservation before setting. R cancels WAITING, as does leaving exact fresh Top30. Change time creates new request_id.
- Default off until V2 Windows workers, D1 and Site tested; validate transactional fixtures, new and prior revision IDs, image readiness, R and race conditions.
- SQL guard requires exact baseline of each patched function; never blindly overwrite a changed function. Rollback file for pre-activation only.

## 2026-12-02 — installed disabled
Migration `ttv3_delay_staged_disabled` applied successfully to live Supabase. Config false; zero delay rows; anon/authenticated cannot execute RPC; service_role can. Transactional test with a current RECEIVED editorial verified set, block, projection, cancel, finish, exactly one new job, previous text, duplicate rejection; all test writes rolled back. Site and activation still pending.

## Site endpoint
POST `/functions/v1/ttactualidad-v3-delay` with existing authenticated user JWT and anon/publishable apikey, same origin as V3. Body: {op:"list"} or {op:"set",trend_id,identity,revision,entered_top30_at,until} or {op:"cancel"|"finish",trend_id,identity,revision,entered_top30_at,request_id}. Response {ok,result}. No owner parameter, no ticket or service key. READY/DISABLED/WAITING/CANCELLED/REFRESHING are HTTP 200; state conflicts HTTP 409. Never treat DISABLED as a saved operation. No tick exposed. Read projection remains in existing editorial read; do not modify other Edge functions.
