-- Fail closed if the live RPC changed since the inspected baseline.
do $$ begin
 if md5(pg_get_functiondef('ttv3_auto_dispatch(uuid,text,uuid)'::regprocedure)) <> 'dec8e7f7a0160fa94a8d30676e80e4af' then raise exception 'DELAY_BASE_CHANGED: ttv3_auto_dispatch'; end if;
 if md5(pg_get_functiondef('ttv3_chat_queue_status(uuid)'::regprocedure)) <> 'c77f7fe0de6e371dce518aa17c206f8a' then raise exception 'DELAY_BASE_CHANGED: ttv3_chat_queue_status'; end if;
 if md5(pg_get_functiondef('ttv2_planb_pilot.ttv3_cloud_manual_tick()'::regprocedure)) <> '81ff1427bef94ce01890303519f704c3' then raise exception 'DELAY_BASE_CHANGED: ttv3_cloud_manual_tick'; end if;
 if md5(pg_get_functiondef('ttv3_editorial(uuid,text,jsonb)'::regprocedure)) <> '18841d9457ded215bb357b37cbb75a11' then raise exception 'DELAY_BASE_CHANGED: ttv3_editorial'; end if;
 if md5(pg_get_functiondef('ttv3_editorial_prepared(uuid,text,jsonb)'::regprocedure)) <> '1f9a7faa307995fc70f2b51ff290477e' then raise exception 'DELAY_BASE_CHANGED: ttv3_editorial_prepared'; end if;
 if md5(pg_get_functiondef('ttv3_image_asset(uuid,uuid,text)'::regprocedure)) <> '15987856ed86270ac08ec269aa21d0fb' then raise exception 'DELAY_BASE_CHANGED: ttv3_image_asset'; end if;
 if md5(pg_get_functiondef('ttv3_image_dispatch(uuid,text,uuid)'::regprocedure)) <> 'bbd5b19ba94ecf29d2d1de38e0133d4a' then raise exception 'DELAY_BASE_CHANGED: ttv3_image_dispatch'; end if;
 if md5(pg_get_functiondef('ttv3_image_dispatch_exact(uuid,uuid,uuid)'::regprocedure)) <> '83e9d9f415b621b3eb553e5c5d3a5689' then raise exception 'DELAY_BASE_CHANGED: ttv3_image_dispatch_exact'; end if;
 if md5(pg_get_functiondef('ttv3_image_manual_action(uuid,uuid,uuid,text,text)'::regprocedure)) <> '92977a0dbbaccc7380b30c60bf894c7d' then raise exception 'DELAY_BASE_CHANGED: ttv3_image_manual_action'; end if;
 if md5(pg_get_functiondef('ttv3_image_queue(uuid,text,jsonb)'::regprocedure)) <> 'e9f6c6d8f036b88c4c057d822de5cf5a' then raise exception 'DELAY_BASE_CHANGED: ttv3_image_queue'; end if;
 if md5(pg_get_functiondef('ttv3_manual_chat_link(uuid,text,uuid,uuid)'::regprocedure)) <> '17fcf5847b8ae77c92d02773ad40cbfe' then raise exception 'DELAY_BASE_CHANGED: ttv3_manual_chat_link'; end if;
 if md5(pg_get_functiondef('ttv3_manual_dispatch(uuid,text,uuid)'::regprocedure)) <> '59d6406be0f2f5a3c851d319c7aaf7eb' then raise exception 'DELAY_BASE_CHANGED: ttv3_manual_dispatch'; end if;
 if md5(pg_get_functiondef('ttv3_revise(uuid,jsonb)'::regprocedure)) <> 'a345b4299dbd7462b9fc5621b664537f' then raise exception 'DELAY_BASE_CHANGED: ttv3_revise'; end if;
end $$;

-- TTActualidad V3 DELAY. Default OFF until coordinated V2/V3 rollout.
-- Existing editorial, image and R identities remain independent.
create table ttv2_planb_pilot.v3_delay_config (
  singleton boolean primary key default true check(singleton),
  enabled boolean not null default false
);
insert into ttv2_planb_pilot.v3_delay_config(singleton,enabled) values(true,false);
alter table ttv2_planb_pilot.v3_delay_config enable row level security;
revoke all on ttv2_planb_pilot.v3_delay_config from public,anon,authenticated;
grant select on ttv2_planb_pilot.v3_delay_config to service_role;
create table ttv2_planb_pilot.v3_trend_delays (
 owner_id uuid not null,trend_id text not null check(trend_id ~ '^trv2-[a-f0-9]{24}$'),
 identity text not null check(identity ~ '^[a-f0-9]{64}$'),entered_top30_at timestamptz not null,
 base_revision int not null check(base_revision>0),request_id uuid not null default gen_random_uuid(),
 until_at timestamptz not null,state text not null check(state in ('WAITING','REFRESHING','CANCELLED','DONE')),
 previous_job_id uuid,previous_image_job_id uuid,refresh_job_id uuid,refresh_revision int,
 updated_at timestamptz not null default now(),primary key(owner_id,trend_id),unique(request_id)
);
alter table ttv2_planb_pilot.v3_trend_delays enable row level security;
revoke all on ttv2_planb_pilot.v3_trend_delays from public,anon,authenticated;
grant select,insert,update,delete on ttv2_planb_pilot.v3_trend_delays to service_role;
create index v3_trend_delays_due on ttv2_planb_pilot.v3_trend_delays(owner_id,state,until_at) where state in ('WAITING','REFRESHING');

create function ttv2_planb_pilot.ttv3_delay_enabled() returns boolean language sql stable set search_path to '' as $$
 select coalesce((select enabled from ttv2_planb_pilot.v3_delay_config where singleton),false)
$$;
create function ttv2_planb_pilot.ttv3_delay_blocked(p_owner uuid,p_trend text,p_identity text,p_entered timestamptz)
 returns boolean language sql stable set search_path to '' as $$
 select ttv2_planb_pilot.ttv3_delay_enabled() and exists(select 1 from ttv2_planb_pilot.v3_trend_delays d
 where d.owner_id=p_owner and d.trend_id=p_trend and d.identity=p_identity and d.entered_top30_at=p_entered and d.state='WAITING')
$$;
create function ttv2_planb_pilot.ttv3_delay_previous_image(p_owner uuid,p_job uuid)
 returns boolean language sql stable set search_path to '' as $$
 select ttv2_planb_pilot.ttv3_delay_enabled() and exists(
 select 1 from ttv2_planb_pilot.v3_trend_delays d join ttv2_planb_pilot.v3_cloud_snapshot s on s.owner_id=d.owner_id
 cross join lateral jsonb_array_elements(s.items) i
 where d.owner_id=p_owner and d.previous_image_job_id=p_job and d.state='REFRESHING'
 and i->>'trend_id'=d.trend_id and i->>'identity'=d.identity and (i->>'entered_top30_at')::timestamptz=d.entered_top30_at
 and (i->>'revision')::int=d.refresh_revision and i->>'status'<>'desestimada'
 and not exists(select 1 from ttv2_planb_pilot.v3_image_jobs j where j.owner_id=d.owner_id and j.editorial_job_id=d.refresh_job_id and j.state in ('ORIGINAL_STORED','STORED')))
$$;
create function ttv2_planb_pilot.ttv3_delay_project(p_owner uuid,p_items jsonb)
 returns jsonb language sql stable set search_path to '' as $$
 select case when not ttv2_planb_pilot.ttv3_delay_enabled() then p_items else coalesce(jsonb_agg(
 case when d.state='WAITING' and (i->>'revision')::int=d.base_revision then
 i||jsonb_build_object('delay',jsonb_build_object('state','WAITING','until',d.until_at,'request_id',d.request_id))
 when d.state='REFRESHING' and (i->>'revision')::int=d.refresh_revision then
 i||jsonb_build_object('delay',jsonb_build_object('state','REFRESHING','request_id',d.request_id,'until',d.until_at),
 'delay_previous',jsonb_build_object('revision',d.base_revision,'editorial_job_id',e.job_id,
 'summary',case when i->>'status'<>'explicada' then e.receipt->>'summary' end,
 'text',case when i->>'status'<>'explicada' then coalesce(c.extended_text,e.receipt->>'extended_text') end,
 'explained_at',e.received_at,'image_job_id',case when ttv2_planb_pilot.ttv3_delay_previous_image(p_owner,d.previous_image_job_id) then d.previous_image_job_id end))
 else i end order by ord),'[]'::jsonb) end
 from jsonb_array_elements(coalesce(p_items,'[]')) with ordinality x(i,ord)
 left join ttv2_planb_pilot.v3_trend_delays d on d.owner_id=p_owner and d.trend_id=i->>'trend_id' and d.identity=i->>'identity' and d.entered_top30_at=(i->>'entered_top30_at')::timestamptz
 left join ttv2_planb_pilot.v3_editorial e on e.owner_id=p_owner and e.job_id=d.previous_job_id and e.state='RECEIVED'
 left join ttv2_planb_pilot.v3_editorial_display_clean c on c.owner_id=p_owner and c.editorial_job_id=e.job_id and c.receipt_md5=md5(e.receipt::text)
$$;
create function ttv2_planb_pilot.ttv3_delay_cancel_on_r() returns trigger language plpgsql set search_path to '' as $$
begin
 update ttv2_planb_pilot.v3_trend_delays set state='CANCELLED',updated_at=now()
 where owner_id=new.owner_id and trend_id=new.trend_id and identity=new.identity and entered_top30_at=new.entered_top30_at and state='WAITING';
 return new;
end $$;
create trigger ttv3_delay_cancel_on_r after insert or update on ttv2_planb_pilot.v3_trend_marks
 for each row execute function ttv2_planb_pilot.ttv3_delay_cancel_on_r();

create function public.ttv3_delay(p_user_id uuid,p_op text,p_args jsonb default '{}'::jsonb)
 returns jsonb language plpgsql set search_path to '' as $$
declare s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; i jsonb; d ttv2_planb_pilot.v3_trend_delays%rowtype;
 tid text; ident text; entered timestamptz; rev int; until_time timestamptz; t timestamptz:=clock_timestamp();
 old_job uuid; old_image uuid; r jsonb; changed jsonb; rid uuid;
 hint constant text:='ACTUALIZACIÓN DELAY: investiga de nuevo con fuentes primarias y prensa actual. Comprueba especialmente los hechos nuevos posteriores a la explicación anterior; confirma si terminó el partido, sorteo, decisión o evento. Incluye resultado oficial solo si está confirmado y distingue lo provisional de lo definitivo. No reutilices hechos sin contrastar ni inventes novedades.';
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if not ttv2_planb_pilot.ttv3_delay_enabled() then return jsonb_build_object('state','DISABLED');end if;
 if jsonb_typeof(p_args) is distinct from 'object' or p_op not in ('list','set','cancel','finish','tick') then return jsonb_build_object('state','INVALID_REQUEST');end if;
 if p_op='list' then
  return jsonb_build_object('state','READY','items',coalesce((select jsonb_agg(to_jsonb(x)-'owner_id' order by x.until_at) from ttv2_planb_pilot.v3_trend_delays x where x.owner_id=p_user_id and x.state in ('WAITING','REFRESHING')),'[]'),'publication_allowed',false);
 end if;
 if coalesce(p_args->>'trend_id','') !~ '^trv2-[a-f0-9]{24}$' or coalesce(p_args->>'identity','') !~ '^[a-f0-9]{64}$' or coalesce(p_args->>'revision','') !~ '^[1-9][0-9]{0,5}$' then return jsonb_build_object('state','INVALID_REQUEST');end if;
 begin
  tid:=p_args->>'trend_id';ident:=p_args->>'identity';rev:=(p_args->>'revision')::int;entered:=(p_args->>'entered_top30_at')::timestamptz;
  if p_op='set' then until_time:=(p_args->>'until')::timestamptz;else rid:=(p_args->>'request_id')::uuid;end if;
 exception when invalid_text_representation or datetime_field_overflow or invalid_datetime_format then return jsonb_build_object('state','INVALID_REQUEST');end;
 if entered is null or (p_op='set' and (until_time is null or until_time<=t or until_time>t+interval '7 days')) or (p_op<>'set' and rid is null) then return jsonb_build_object('state','INVALID_REQUEST');end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for update;
 if not found or s.captured_at not between t-interval '20 minutes' and t+interval '60 seconds' then return jsonb_build_object('state','STALE_CAPTURE');end if;
 select value into i from jsonb_array_elements(s.items) where value->>'trend_id'=tid and value->>'identity'=ident and (value->>'entered_top30_at')::timestamptz=entered and (value->>'revision')::int=rev and value->>'status'<>'desestimada';
 select * into d from ttv2_planb_pilot.v3_trend_delays where owner_id=p_user_id and trend_id=tid for update;
 if p_op='tick' and d.request_id=rid and d.state='WAITING' and i is null and jsonb_array_length(s.items)=30 then
  update ttv2_planb_pilot.v3_trend_delays set state='CANCELLED',updated_at=t where request_id=rid;
  return jsonb_build_object('state','CANCELLED','request_id',rid);
 end if;
 if i is null then return jsonb_build_object('state','IDENTITY_MISMATCH');end if;
 if p_op='cancel' then
  if d.request_id is distinct from rid or d.state is distinct from 'WAITING' or d.base_revision<>rev or d.identity<>ident or d.entered_top30_at<>entered then return jsonb_build_object('state','NO_CURRENT_DELAY');end if;
  update ttv2_planb_pilot.v3_trend_delays set state='CANCELLED',updated_at=t where request_id=rid;
  return jsonb_build_object('state','CANCELLED','request_id',rid,'revision',rev,'trend_id',tid);
 end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,tid,ident,entered) then return jsonb_build_object('state','MARKED_R');end if;
 if exists(select 1 from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=tid and (e.state='CLAIMED' or (e.state='PENDING' and (e.manual_dispatch_at>=t-interval '10 minutes' or e.auto_dispatch_at>=t-interval '30 minutes'))))
 or exists(select 1 from ttv2_planb_pilot.v3_editorial_batches b cross join lateral jsonb_array_elements(b.candidates)c where b.owner_id=p_user_id and b.finished_at is null and c->>'trend_id'=tid)
 or exists(select 1 from ttv2_planb_pilot.v3_manual_chat_links l join ttv2_planb_pilot.v3_editorial e on e.job_id=l.job_id and e.owner_id=l.owner_id where l.owner_id=p_user_id and e.trend_id=tid and l.taken_at is null and l.expires_at>t)
 or exists(select 1 from ttv2_planb_pilot.v3_image_jobs j where j.owner_id=p_user_id and j.trend_id=tid and j.state in ('CLAIMED','UPLOADING','DELETING'))
 or exists(select 1 from ttv2_planb_pilot.v3_image_dispatches l join ttv2_planb_pilot.v3_image_jobs j on j.image_job_id=l.image_job_id and j.owner_id=l.owner_id where l.owner_id=p_user_id and j.trend_id=tid and l.taken_at is null and l.expires_at>t)
 then return jsonb_build_object('state','IN_PROGRESS');end if;
 if p_op='set' then
  if d.state='REFRESHING' then return jsonb_build_object('state','IN_PROGRESS');end if;
  select e.job_id into old_job from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=tid and e.identity=ident and e.entered_top30_at=entered and e.revision=rev and e.state='RECEIVED' order by e.received_at desc limit 1;
  select j.image_job_id into old_image from ttv2_planb_pilot.v3_image_jobs j where j.owner_id=p_user_id and j.editorial_job_id=old_job and j.state in ('ORIGINAL_STORED','STORED') and (j.original_removed_at is null or j.preview_removed_at is null) limit 1;
  insert into ttv2_planb_pilot.v3_trend_delays(owner_id,trend_id,identity,entered_top30_at,base_revision,until_at,state,previous_job_id,previous_image_job_id,updated_at)
  values(p_user_id,tid,ident,entered,rev,until_time,'WAITING',old_job,old_image,t)
  on conflict(owner_id,trend_id) do update set identity=excluded.identity,entered_top30_at=excluded.entered_top30_at,base_revision=excluded.base_revision,request_id=gen_random_uuid(),until_at=excluded.until_at,state='WAITING',previous_job_id=excluded.previous_job_id,previous_image_job_id=excluded.previous_image_job_id,refresh_job_id=null,refresh_revision=null,updated_at=t
  returning * into d;
  return jsonb_build_object('state','WAITING','request_id',d.request_id,'trend_id',tid,'revision',rev,'until',d.until_at,'publication_allowed',false);
 end if;
 if d.request_id is distinct from rid or d.state is distinct from 'WAITING' or d.base_revision<>rev or d.identity<>ident or d.entered_top30_at<>entered then return jsonb_build_object('state','NO_CURRENT_DELAY');end if;
 if p_op='tick' and d.until_at>t then return jsonb_build_object('state','WAITING','request_id',rid);end if;
 if rev>=999999 then return jsonb_build_object('state','REVISION_LIMIT');end if;
 -- Atomic transition, so retry/cancel never creates a second revision.
 update ttv2_planb_pilot.v3_editorial set state='STALE' where owner_id=p_user_id and trend_id=tid and state='PENDING';
 update ttv2_planb_pilot.v3_trend_delays set state='REFRESHING',refresh_revision=rev+1,updated_at=t where request_id=rid;
 select jsonb_agg(case when v.value->>'trend_id'=tid then v.value||jsonb_build_object('revision',rev+1,'status','pendiente','summary','','text','') else v.value end order by v.ordinality) into changed from jsonb_array_elements(s.items) with ordinality v(value,ordinality);
 update ttv2_planb_pilot.v3_cloud_snapshot set items=changed,updated_at=t,generation=gen_random_uuid() where owner_id=p_user_id;
 r:=public.ttv3_manual_enqueue(p_user_id,jsonb_build_object('trend_id',tid,'revision',rev+1,'identity',ident,'entered_top30_at',entered,'mode','rei_t','hints',hint));
 if r->>'state'<>'PENDING' then raise exception 'DELAY_ENQUEUE_FAILED';end if;
 update ttv2_planb_pilot.v3_trend_delays set refresh_job_id=(r->>'job_id')::uuid where request_id=rid;
 return jsonb_build_object('state','REFRESHING','request_id',rid,'trend_id',tid,'revision',rev+1,'job_id',r->>'job_id','publication_allowed',false);
end $$;

create function ttv2_planb_pilot.ttv3_delay_tick() returns int language plpgsql set search_path to '' as $$
declare d ttv2_planb_pilot.v3_trend_delays%rowtype; s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; r jsonb; n int:=0;
begin
 if not ttv2_planb_pilot.ttv3_delay_enabled() then return 0;end if;
 for d in select * from ttv2_planb_pilot.v3_trend_delays where state in ('WAITING','REFRESHING') order by until_at limit 60 loop
  begin
   if d.state='WAITING' then
    -- Also reconcile departures before due; ttv3_delay rejects stale captures.
    if d.until_at<=now() or not exists(select 1 from ttv2_planb_pilot.v3_cloud_snapshot a cross join lateral jsonb_array_elements(a.items)i where a.owner_id=d.owner_id and i->>'trend_id'=d.trend_id and i->>'identity'=d.identity and (i->>'entered_top30_at')::timestamptz=d.entered_top30_at and (i->>'revision')::int=d.base_revision) then
     r:=public.ttv3_delay(d.owner_id,'tick',jsonb_build_object('trend_id',d.trend_id,'identity',d.identity,'entered_top30_at',d.entered_top30_at,'revision',d.base_revision,'request_id',d.request_id));
     if r->>'state'='REFRESHING' then n:=n+1;end if;
    end if;
   else
    select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=d.owner_id;
    if found and s.captured_at>=now()-interval '20 minutes' and jsonb_array_length(s.items)=30 and not exists(select 1 from jsonb_array_elements(s.items)i where i->>'trend_id'=d.trend_id and i->>'identity'=d.identity and (i->>'entered_top30_at')::timestamptz=d.entered_top30_at and (i->>'revision')::int=d.refresh_revision) then
     update ttv2_planb_pilot.v3_trend_delays set state='DONE',updated_at=now() where request_id=d.request_id and state='REFRESHING';
    elsif exists(select 1 from ttv2_planb_pilot.v3_editorial e where e.job_id=d.refresh_job_id and e.state='RECEIVED') and (d.previous_image_job_id is null or exists(select 1 from ttv2_planb_pilot.v3_image_jobs j where j.editorial_job_id=d.refresh_job_id and j.state in ('ORIGINAL_STORED','STORED'))) then
     update ttv2_planb_pilot.v3_trend_delays set state='DONE',updated_at=now() where request_id=d.request_id and state='REFRESHING';
    end if;
   end if;
  exception when others then raise warning 'TT_V3_DELAY_TICK_FAILED SQLSTATE %',SQLSTATE;
  end;
 end loop;
 delete from ttv2_planb_pilot.v3_trend_delays where state in ('CANCELLED','DONE') and updated_at<now()-interval '31 days';
 return n;
end $$;
revoke all on function public.ttv3_delay(uuid,text,jsonb) from public,anon,authenticated;
grant execute on function public.ttv3_delay(uuid,text,jsonb) to service_role;
revoke all on function ttv2_planb_pilot.ttv3_delay_enabled(),ttv2_planb_pilot.ttv3_delay_blocked(uuid,text,text,timestamptz),ttv2_planb_pilot.ttv3_delay_previous_image(uuid,uuid),ttv2_planb_pilot.ttv3_delay_project(uuid,jsonb),ttv2_planb_pilot.ttv3_delay_cancel_on_r(),ttv2_planb_pilot.ttv3_delay_tick() from public,anon,authenticated;
grant execute on function ttv2_planb_pilot.ttv3_delay_enabled(),ttv2_planb_pilot.ttv3_delay_blocked(uuid,text,text,timestamptz),ttv2_planb_pilot.ttv3_delay_previous_image(uuid,uuid),ttv2_planb_pilot.ttv3_delay_project(uuid,jsonb),ttv2_planb_pilot.ttv3_delay_cancel_on_r(),ttv2_planb_pilot.ttv3_delay_tick() to service_role;

CREATE OR REPLACE FUNCTION public.ttv3_auto_dispatch(p_user_id uuid, p_op text, p_job_id uuid DEFAULT NULL::uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
DECLARE s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; j ttv2_planb_pilot.v3_editorial%rowtype; candidate jsonb;
BEGIN
 IF public.ttv2_bench_is_allowed(p_user_id) IS DISTINCT FROM true THEN RAISE EXCEPTION 'not_allowed'; END IF;
 IF p_op NOT IN ('next','claim_exact','status') OR (p_op<>'next' AND p_job_id IS NULL) THEN RAISE EXCEPTION 'invalid_op'; END IF;
 IF p_op='status' THEN
  SELECT * INTO j FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.job_id=p_job_id AND e.auto_dispatch_at IS NOT NULL;
  IF NOT FOUND THEN RETURN jsonb_build_object('state','NOT_FOUND');END IF;
  RETURN jsonb_build_object('state',j.state,'job_id',j.job_id,'received_at',j.received_at,'publication_allowed',false);
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 SELECT * INTO s FROM ttv2_planb_pilot.v3_cloud_snapshot WHERE owner_id=p_user_id FOR SHARE;
 IF NOT FOUND THEN RETURN jsonb_build_object('state','EMPTY');END IF;
 IF s.captured_at>now()+interval '60 seconds' THEN RETURN jsonb_build_object('state','STALE_CAPTURE');END IF;
 UPDATE ttv2_planb_pilot.v3_editorial e SET state='STALE' WHERE e.owner_id=p_user_id AND e.state IN ('PENDING','CLAIMED') AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(s.items) i WHERE i->>'trend_id'=e.trend_id AND (i->>'revision')::int=e.revision AND i->>'identity'=e.identity AND (i->>'entered_top30_at')::timestamptz=e.entered_top30_at AND i->>'status'<>'desestimada');
 UPDATE ttv2_planb_pilot.v3_editorial e SET state='FAILED' WHERE e.owner_id=p_user_id AND ((e.state='CLAIMED' AND e.claimed_at<now()-interval '30 minutes') OR (e.state='PENDING' AND e.auto_dispatch_at<now()-interval '30 minutes'));
 IF p_op='claim_exact' THEN
  SELECT * INTO j FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.job_id=p_job_id AND e.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at)) AND e.auto_dispatch_at>=now()-interval '30 minutes' FOR UPDATE;
  IF NOT FOUND THEN RETURN jsonb_build_object('state','CLAIM_REJECTED');END IF;
  UPDATE ttv2_planb_pilot.v3_editorial SET state='CLAIMED',ticket=gen_random_uuid(),claimed_at=now() WHERE job_id=j.job_id AND state='PENDING' RETURNING * INTO j;
  IF NOT FOUND THEN RETURN jsonb_build_object('state','CLAIM_REJECTED');END IF;
  RETURN jsonb_build_object('state','CLAIMED','jobs',jsonb_build_array(to_jsonb(j)),'publication_allowed',false);
 END IF;
 IF EXISTS(SELECT 1 FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND (e.state='CLAIMED' OR (e.state='PENDING' AND (NOT ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) AND NOT ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at)) AND (e.auto_dispatch_at IS NOT NULL OR e.manual_dispatch_at>=now()-interval '5 minutes')))) THEN RETURN jsonb_build_object('state','BUSY');END IF;
 -- Prefer a current manual pending job. A manual dispatch older than five minutes can be picked
 -- only if it never claimed; the exact atomic claim prevents two chats from persisting.
 SELECT * INTO j FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at)) AND e.auto_dispatch_at IS NULL
 ORDER BY e.requested_manually DESC,(e.mode='normal'),e.created_at,e.job_id LIMIT 1 FOR UPDATE;
 IF NOT FOUND THEN
  SELECT i INTO candidate FROM jsonb_array_elements(s.items) i WHERE i->>'status'<>'desestimada' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz))
  AND NOT EXISTS(SELECT 1 FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.trend_id=i->>'trend_id' AND e.revision=(i->>'revision')::int AND e.identity=i->>'identity' AND e.entered_top30_at=(i->>'entered_top30_at')::timestamptz AND (e.state IN ('PENDING','CLAIMED','RECEIVED') OR (e.state='FAILED' AND (e.auto_dispatch_at IS NOT NULL OR coalesce(e.claimed_at,e.created_at)>now()-interval '30 minutes'))))
  ORDER BY (i->>'rank')::int LIMIT 1;
  IF NOT FOUND THEN RETURN jsonb_build_object('state','IDLE');END IF;
  INSERT INTO ttv2_planb_pilot.v3_editorial(owner_id,trend_id,revision,identity,entered_top30_at,captured_at,name,mode)
  VALUES(p_user_id,candidate->>'trend_id',(candidate->>'revision')::int,candidate->>'identity',(candidate->>'entered_top30_at')::timestamptz,s.captured_at,candidate->>'name','normal') ON CONFLICT DO NOTHING RETURNING * INTO j;
  IF NOT FOUND THEN RETURN jsonb_build_object('state','BUSY');END IF;
 END IF;
 UPDATE ttv2_planb_pilot.v3_editorial SET auto_dispatch_at=now(),manual_dispatch_at=CASE WHEN requested_manually THEN coalesce(manual_dispatch_at,now()) ELSE manual_dispatch_at END WHERE job_id=j.job_id AND state='PENDING' AND auto_dispatch_at IS NULL RETURNING * INTO j;
 IF NOT FOUND THEN RETURN jsonb_build_object('state','BUSY');END IF;
 RETURN jsonb_build_object('state','DISPATCH','job_id',j.job_id,'publication_allowed',false);
END $function$;

CREATE OR REPLACE FUNCTION public.ttv3_chat_queue_status(p_user_id uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare im jsonb; ba jsonb; a jsonb; m jsonb;t timestamptz;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 im:=public.ttv3_image_dispatch(p_user_id,'status',null);
 ba:=public.ttv3_editorial_batch(p_user_id,'status',null,null)-'items';
 t:=clock_timestamp();
 select coalesce(jsonb_agg(jsonb_build_object('request_id',d.request_id,'image_job_id',j.image_job_id,'name',v.name,'rank',v.rank,'revision',v.revision,'trend_id',v.trend_id,'identity',j.identity,'created_at',d.created_at,'expires_at',case when d.taken_at is null then d.expires_at when j.state='CLAIMED' then j.claimed_at+interval '10 minutes' else null end,'taken_at',d.taken_at,'state',case when d.taken_at is null then 'PREPARED' else j.state end) order by d.created_at),'[]'::jsonb) into a
 from ttv2_planb_pilot.v3_image_dispatches d join ttv2_planb_pilot.v3_image_jobs j on j.owner_id=d.owner_id and j.image_job_id=d.image_job_id join ttv2_planb_pilot.v3_image_eligible v on v.owner_id=j.owner_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256
 where d.owner_id=p_user_id and ((d.taken_at is null and d.expires_at>t and j.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,j.trend_id,j.identity,j.entered_top30_at))) or (d.taken_at is not null and d.taken_at=j.claimed_at and j.state in ('CLAIMED','UPLOADING')));
 select coalesce(jsonb_agg(jsonb_build_object('request_id',d.request_id,'job_id',j.job_id,'name',j.name,'mode',j.mode,'trend_id',j.trend_id,'identity',j.identity,'revision',j.revision,'created_at',d.created_at,'expires_at',case when d.taken_at is null then d.expires_at else null end,'taken_at',d.taken_at,'state',case when d.taken_at is null then 'PREPARED' else j.state end) order by d.created_at),'[]'::jsonb) into m
 from ttv2_planb_pilot.v3_manual_chat_links d join ttv2_planb_pilot.v3_editorial j on j.owner_id=d.owner_id and j.job_id=d.job_id join ttv2_planb_pilot.v3_cloud_snapshot s on s.owner_id=j.owner_id
 where d.owner_id=p_user_id and exists(select 1 from jsonb_array_elements(s.items)i where i->>'trend_id'=j.trend_id and i->>'identity'=j.identity and (i->>'revision')::int=j.revision and (i->>'entered_top30_at')::timestamptz=j.entered_top30_at and i->>'status'<>'desestimada')
 and ((d.taken_at is null and d.expires_at>t and j.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,j.trend_id,j.identity,j.entered_top30_at))) or (d.taken_at is not null and d.taken_at=j.claimed_at and j.state='CLAIMED' and j.claimed_at>t-interval '30 minutes'));
 return jsonb_build_object('state','READY','server_now',t,'image_links',a,'editorial_links',m,'image_dispatch',im,'batch',ba,'publication_allowed',false);
end;$function$;

CREATE OR REPLACE FUNCTION ttv2_planb_pilot.ttv3_cloud_manual_tick()
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare q ttv2_planb_pilot.v3_cloud_refresh_requests%rowtype; r jsonb;
begin
 begin perform ttv2_planb_pilot.ttv3_delay_tick(); exception when others then raise warning 'TT_V3_DELAY_TICK_FAILED SQLSTATE %',SQLSTATE;end;
 select * into q from ttv2_planb_pilot.v3_cloud_refresh_requests where processed_at is null order by requested_at limit 1 for update skip locked;
 if not found then return jsonb_build_object('state','IDLE');end if;
 begin
  r:=public.ttv3_cloud_refresh(q.owner_id);
 exception when others then
  r:=jsonb_build_object('state','FAILED','error','CAPTURE_FAILED');
 end;
 update ttv2_planb_pilot.v3_cloud_refresh_requests set processed_at=now(),result=r where owner_id=q.owner_id and requested_at=q.requested_at;
 return r;
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_editorial(p_user_id uuid, p_op text, p_args jsonb DEFAULT '{}'::jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; j ttv2_planb_pilot.v3_editorial%rowtype; item jsonb; out_items jsonb; jobs jsonb; r jsonb; m text; n int; fresh boolean;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed'; end if;
 if jsonb_typeof(p_args) is distinct from 'object' then raise exception 'invalid_args';end if;
 if p_op='read' then
   select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id;
 else
   perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
   select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for share;
 end if;
 if not found then return jsonb_build_object('state','EMPTY');end if;
 fresh := s.captured_at between now()-interval '20 minutes' and now()+interval '60 seconds';
 if p_op='read' then
   select jsonb_agg((case
     when i->>'status'='desestimada' then i
     when q.state='RECEIVED' then i||jsonb_build_object('status','explicada','summary',q.receipt->>'summary','text',coalesce(clean.extended_text,q.receipt->>'extended_text'),'x_text',coalesce(clean.x_text,q.receipt->>'x_text'),'cause_status',q.receipt->>'cause_status','editorial_job_id',q.editorial_job_id)
     when q.state in ('PENDING','CLAIMED') then i||jsonb_build_object('status','en_elaboracion','summary','','text','')
     when q.state='FAILED' then i||jsonb_build_object('status','incidencia','summary','','text','')
     else i end)||jsonb_build_object('explained_at',case when q.state='RECEIVED' and i->>'status'<>'desestimada' then q.received_at else null end,'received_at',case when q.state='RECEIVED' and i->>'status'<>'desestimada' then q.received_at else null end,'previous_explained_at',case when i->>'status'<>'desestimada' then prev.dt else null end) order by (i->>'rank')::int)
     into out_items from jsonb_array_elements(s.items) i
     left join lateral (select e.state,e.receipt,e.job_id as editorial_job_id,e.received_at from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=i->>'trend_id' and e.revision=(i->>'revision')::int and e.identity=i->>'identity' and e.entered_top30_at=(i->>'entered_top30_at')::timestamptz and e.state<>'STALE' order by e.created_at desc,e.job_id desc limit 1) q on true
 left join ttv2_planb_pilot.v3_editorial_display_clean clean on clean.owner_id=p_user_id and clean.editorial_job_id=q.editorial_job_id and clean.receipt_md5=md5(q.receipt::text)
 left join lateral (select e.received_at dt from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=i->>'trend_id' and e.state='RECEIVED' and e.received_at is not null and (q.state is distinct from 'RECEIVED' or q.received_at is null or e.received_at<q.received_at) order by e.received_at desc limit 1) prev on true;
   out_items:=ttv2_planb_pilot.ttv3_delay_project(p_user_id,out_items);
   return jsonb_build_object('state','READY','generation',s.generation,'captured_at',s.captured_at,'updated_at',s.updated_at,'fresh',fresh,'items',out_items,'publication_allowed',false);
 end if;
 if s.captured_at>now()+interval '60 seconds' or (p_op='enqueue' and not fresh) then return jsonb_build_object('state','STALE_CAPTURE');end if;
 if p_op not in ('enqueue','claim','receive','fail') then raise exception 'invalid_op';end if;
 -- Keep V3 jobs independent of the Windows snapshot; invalidate only V3 active jobs no longer matching.
 update ttv2_planb_pilot.v3_editorial e set state='STALE' where e.owner_id=p_user_id and e.state in ('PENDING','CLAIMED') and not exists(select 1 from jsonb_array_elements(s.items) i where i->>'trend_id'=e.trend_id and (i->>'revision')::int=e.revision and i->>'identity'=e.identity and (i->>'entered_top30_at')::timestamptz=e.entered_top30_at and i->>'status'<>'desestimada');
 update ttv2_planb_pilot.v3_editorial e set state='FAILED' where e.owner_id=p_user_id and e.state='CLAIMED' and e.claimed_at<now()-interval '30 minutes';
 if p_op='enqueue' then
   m:=p_args->>'mode';
   if m is null or m not in ('normal','rei_t','re_x') or length(coalesce(p_args->>'hints',''))>2000 then raise exception 'invalid_mode';end if;
   select i into item from jsonb_array_elements(s.items) i where i->>'trend_id'=p_args->>'trend_id' and i->>'revision'=p_args->>'revision' and i->>'identity'=p_args->>'identity' and (i->>'entered_top30_at')::timestamptz=(p_args->>'entered_top30_at')::timestamptz and i->>'status'<>'desestimada' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz));
   if not found then return jsonb_build_object('state','IDENTITY_MISMATCH');end if;
   insert into ttv2_planb_pilot.v3_editorial(owner_id,trend_id,revision,identity,entered_top30_at,captured_at,name,mode,hints)
   values(p_user_id,item->>'trend_id',(item->>'revision')::int,item->>'identity',(item->>'entered_top30_at')::timestamptz,s.captured_at,item->>'name',m,coalesce(p_args->>'hints','')) on conflict do nothing returning * into j;
   if not found then return jsonb_build_object('state','DUPLICATE');end if;
   return jsonb_build_object('state','PENDING','job_id',j.job_id,'publication_allowed',false);
 elsif p_op='claim' then
   n:=coalesce((p_args->>'limit')::int,3);
   if n not between 1 and 5 then raise exception 'invalid_limit';end if;
   -- Auto seed current, eligible identities not yet done or active; a 30min retry delay for failures.
   insert into ttv2_planb_pilot.v3_editorial(owner_id,trend_id,revision,identity,entered_top30_at,captured_at,name,mode)
    select p_user_id,i->>'trend_id',(i->>'revision')::int,i->>'identity',(i->>'entered_top30_at')::timestamptz,s.captured_at,i->>'name','normal'
    from jsonb_array_elements(s.items) i where i->>'status'<>'desestimada' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz))
     and not exists(select 1 from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=i->>'trend_id' and (e.state in ('PENDING','CLAIMED') or (e.revision=(i->>'revision')::int and e.identity=i->>'identity' and e.entered_top30_at=(i->>'entered_top30_at')::timestamptz and (e.state='RECEIVED' or (e.state='FAILED' and coalesce(e.claimed_at,e.created_at)>now()-interval '30 minutes')))))
    order by (i->>'rank')::int limit n on conflict do nothing;
   with candidates as (select e.job_id from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at)) order by e.requested_manually desc,(e.mode='normal'),e.created_at,e.job_id limit n for update skip locked),
   claimed as (update ttv2_planb_pilot.v3_editorial e set state='CLAIMED',ticket=gen_random_uuid(),claimed_at=now() from candidates c where e.job_id=c.job_id returning e.*)
   select coalesce(jsonb_agg(to_jsonb(claimed)),'[]'::jsonb) into jobs from claimed;
   return jsonb_build_object('state','CLAIMED','jobs',jobs,'publication_allowed',false);
 else
   select * into j from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.job_id=(p_args->>'job_id')::uuid and e.ticket=(p_args->>'ticket')::uuid and e.state='CLAIMED' and e.claimed_at>=now()-interval '30 minutes' for update;
   if not found then return jsonb_build_object('state','CLAIM_REJECTED');end if;
   if p_op='fail' then update ttv2_planb_pilot.v3_editorial set state='FAILED' where job_id=j.job_id;return jsonb_build_object('state','FAILED');end if;
   r:=p_args->'receipt';
   if jsonb_typeof(r) is distinct from 'object' or octet_length(r::text)>40000 or r->>'trend_id' is distinct from j.trend_id or r->>'revision' is distinct from j.revision::text or r->>'identity' is distinct from j.identity or r->'publication_allowed' is distinct from 'false'::jsonb
    or jsonb_typeof(r->'summary') is distinct from 'string' or length(btrim(r->>'summary')) not between 1 and 155
    or jsonb_typeof(r->'x_text') is distinct from 'string' or length(btrim(r->>'x_text')) not between 1 and 280
    or jsonb_typeof(r->'v1_text') is distinct from 'string' or length(btrim(r->>'v1_text')) not between 1 and 5000
    or jsonb_typeof(r->'extended_text') is distinct from 'string' or length(btrim(r->>'extended_text')) not between 1 and 10000
    or coalesce(r->>'cause_status','') not in ('CONFIRMADA','PROBABLE','NO_CONFIRMADA')
    or jsonb_typeof(r->'sources') is distinct from 'array' or jsonb_array_length(r->'sources') not between 0 and 20
    or (r->>'cause_status'<>'NO_CONFIRMADA' and jsonb_array_length(r->'sources')=0)
    or exists(select 1 from jsonb_array_elements(r->'sources') a where jsonb_typeof(a) is distinct from 'object' or coalesce(a->>'url','') !~ '^https://[^[:space:]]+$' or length(a->>'url')>2048 or coalesce(a->>'publisher','')='' )
    then return jsonb_build_object('state','INVALID_RECEIPT');end if;
   update ttv2_planb_pilot.v3_editorial set state='RECEIVED',receipt=r,received_at=now() where job_id=j.job_id;
   return jsonb_build_object('state','RECEIVED','job_id',j.job_id,'publication_allowed',false);
 end if;
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_editorial_prepared(p_user_id uuid, p_op text, p_args jsonb DEFAULT '{}'::jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
DECLARE s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; j ttv2_planb_pilot.v3_editorial%rowtype; a jsonb; item jsonb; r jsonb; out_rows jsonb:='[]'::jsonb; projection jsonb; c jsonb; result_state text; scoped_id uuid; scope_items jsonb; bs jsonb;
BEGIN
 IF public.ttv2_bench_is_allowed(p_user_id) IS DISTINCT FROM true THEN RAISE EXCEPTION 'not_allowed'; END IF;
 IF jsonb_typeof(p_args) IS DISTINCT FROM 'object' OR p_op NOT IN ('candidates','submit') THEN RAISE EXCEPTION 'invalid_op'; END IF;
 IF p_args ? 'batch_id' THEN
  IF coalesce(p_args->>'batch_id','') !~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$' THEN RETURN jsonb_build_object('state','INVALID_BATCH_ID');END IF;
  scoped_id:=(p_args->>'batch_id')::uuid;
  PERFORM pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
  bs:=public.ttv3_editorial_batch(p_user_id,'status',scoped_id,null);
  IF bs->>'active' IS DISTINCT FROM 'true' THEN RETURN jsonb_build_object('state','BATCH_NOT_ACTIVE','batch_id',scoped_id);END IF;
  SELECT candidates INTO scope_items FROM ttv2_planb_pilot.v3_editorial_batches WHERE owner_id=p_user_id AND batch_id=scoped_id AND finished_at IS NULL;
 END IF;
 IF p_op='submit' THEN
  PERFORM pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
  SELECT * INTO s FROM ttv2_planb_pilot.v3_cloud_snapshot WHERE owner_id=p_user_id FOR SHARE;
 ELSE SELECT * INTO s FROM ttv2_planb_pilot.v3_cloud_snapshot WHERE owner_id=p_user_id; END IF;
 IF NOT FOUND THEN RETURN jsonb_build_object('state','EMPTY'); END IF;
 IF s.captured_at>now()+interval '60 seconds' THEN RETURN jsonb_build_object('state','INVALID_CAPTURE'); END IF;
 IF p_op='candidates' THEN
  SELECT coalesce(jsonb_agg(jsonb_build_object('rank',(i->>'rank')::int,'name',i->>'name','trend_id',i->>'trend_id','revision',(i->>'revision')::int,'identity',i->>'identity','entered_top30_at',i->>'entered_top30_at','job_id',p.job_id,'mode',coalesce(p.mode,'normal'),'hints',coalesce(p.hints,''),'requested_manually',coalesce(p.requested_manually,false)) ORDER BY coalesce(p.requested_manually,false) DESC,(i->>'rank')::int),'[]'::jsonb)
  INTO out_rows FROM jsonb_array_elements(s.items) i
  LEFT JOIN LATERAL (SELECT e.* FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.trend_id=i->>'trend_id' AND e.revision=(i->>'revision')::int AND e.identity=i->>'identity' AND e.entered_top30_at=(i->>'entered_top30_at')::timestamptz AND e.state='PENDING' LIMIT 1) p ON true
  WHERE i->>'status'<>'desestimada' AND NOT ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz)
   AND ((not ttv2_planb_pilot.ttv3_is_marked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,i->>'trend_id',i->>'identity',(i->>'entered_top30_at')::timestamptz)) OR (scoped_id is not null and exists(select 1 from ttv2_planb_pilot.v3_editorial_batches bx where bx.owner_id=p_user_id and bx.batch_id=scoped_id and bx.taken_at is not null and bx.finished_at is null)))
    AND NOT EXISTS(SELECT 1 FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.trend_id=i->>'trend_id' AND e.revision=(i->>'revision')::int AND e.identity=i->>'identity' AND e.entered_top30_at=(i->>'entered_top30_at')::timestamptz AND ((e.state='CLAIMED' AND e.claimed_at>=now()-interval '30 minutes') OR (p.job_id IS NULL AND (e.state='RECEIVED' OR (e.state='FAILED' AND coalesce(e.claimed_at,e.created_at)>now()-interval '30 minutes')))));
  IF scoped_id IS NOT NULL THEN
   SELECT coalesce(jsonb_agg(x.value order by x.ord),'[]'::jsonb) INTO out_rows FROM jsonb_array_elements(out_rows) WITH ORDINALITY x(value,ord) WHERE EXISTS(SELECT 1 FROM jsonb_array_elements(scope_items) y WHERE y->>'trend_id'=x.value->>'trend_id' AND y->>'identity'=x.value->>'identity' AND y->>'revision'=x.value->>'revision' AND y->>'entered_top30_at'=x.value->>'entered_top30_at' AND y->>'job_id' IS NOT DISTINCT FROM x.value->>'job_id' AND y->>'mode'=x.value->>'mode' AND y->>'hints'=x.value->>'hints');
  END IF;
  RETURN jsonb_build_object('state','READY','captured_at',s.captured_at,'items',out_rows,'publication_allowed',false);
 END IF;
 IF jsonb_typeof(p_args->'items') IS DISTINCT FROM 'array' OR jsonb_array_length(p_args->'items') NOT BETWEEN 1 AND 10 OR octet_length(p_args::text)>450000 THEN RAISE EXCEPTION 'invalid_batch'; END IF;
 -- Same invalidation/expiry as the existing consumer. No work outside the current ranking.
 UPDATE ttv2_planb_pilot.v3_editorial e SET state='STALE' WHERE e.owner_id=p_user_id AND e.state IN ('PENDING','CLAIMED') AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(s.items) i WHERE i->>'trend_id'=e.trend_id AND (i->>'revision')::int=e.revision AND i->>'identity'=e.identity AND (i->>'entered_top30_at')::timestamptz=e.entered_top30_at AND i->>'status'<>'desestimada');
 UPDATE ttv2_planb_pilot.v3_editorial e SET state='FAILED' WHERE e.owner_id=p_user_id AND e.state='CLAIMED' AND e.claimed_at<now()-interval '30 minutes';
 FOR a IN SELECT value FROM jsonb_array_elements(p_args->'items') LOOP
  result_state:='INVALID_INPUT';
  BEGIN
   IF jsonb_typeof(a) IS DISTINCT FROM 'object' OR jsonb_typeof(a->'receipt') IS DISTINCT FROM 'object' THEN RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
   IF scoped_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(scope_items) y WHERE y->>'trend_id'=a->>'trend_id' AND y->>'identity'=a->>'identity' AND y->>'revision'=a->>'revision' AND (y->>'entered_top30_at')::timestamptz=(a->>'entered_top30_at')::timestamptz AND y->>'job_id' IS NOT DISTINCT FROM a->>'job_id' AND y->>'mode'=a->>'mode' AND coalesce(y->>'hints','')=coalesce(a->>'hints','')) THEN result_state:='OUTSIDE_BATCH';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item';END IF;
   SELECT i INTO item FROM jsonb_array_elements(s.items) i WHERE i->>'trend_id'=a->>'trend_id' AND i->>'revision'=a->>'revision' AND i->>'identity'=a->>'identity' AND (i->>'entered_top30_at')::timestamptz=(a->>'entered_top30_at')::timestamptz AND i->>'status'<>'desestimada';
   IF NOT FOUND THEN result_state:='IDENTITY_MISMATCH';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
   IF ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,item->>'trend_id',item->>'identity',(item->>'entered_top30_at')::timestamptz) THEN result_state:='DELAYED';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
   IF ttv2_planb_pilot.ttv3_is_marked(p_user_id,item->>'trend_id',item->>'identity',(item->>'entered_top30_at')::timestamptz) AND NOT EXISTS(select 1 from ttv2_planb_pilot.v3_editorial_batches bx cross join lateral jsonb_array_elements(bx.candidates) cc where bx.owner_id=p_user_id and bx.taken_at is not null and bx.finished_at is null and (scoped_id is null or bx.batch_id=scoped_id) and cc->>'trend_id'=item->>'trend_id' and cc->>'identity'=item->>'identity' and cc->>'revision'=item->>'revision' and (cc->>'entered_top30_at')::timestamptz=(item->>'entered_top30_at')::timestamptz) THEN result_state:='MARKED_R';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item';END IF;
   -- Idempotent receipt recovery: a retry of the exact same payload returns the original persisted receipt.
   SELECT * INTO j FROM ttv2_planb_pilot.v3_editorial e
    WHERE e.owner_id=p_user_id AND e.trend_id=item->>'trend_id'
      AND e.revision=(item->>'revision')::int AND e.identity=item->>'identity'
      AND e.entered_top30_at=(item->>'entered_top30_at')::timestamptz
      AND e.state='RECEIVED' AND e.receipt=a->'receipt'
    ORDER BY e.received_at DESC LIMIT 1;
   IF FOUND THEN
    out_rows:=out_rows||jsonb_build_array(jsonb_build_object('trend_id',j.trend_id,'name',j.name,'job_id',j.job_id,'state','RECEIVED','idempotent',true));
    CONTINUE;
   END IF;
   SELECT * INTO j FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.trend_id=item->>'trend_id' AND e.state IN ('PENDING','CLAIMED') FOR UPDATE;
   IF FOUND THEN
    IF j.state<>'PENDING' OR j.job_id::text IS DISTINCT FROM a->>'job_id' OR j.mode IS DISTINCT FROM a->>'mode' OR j.hints IS DISTINCT FROM coalesce(a->>'hints','') OR j.revision<>(item->>'revision')::int OR j.identity<>item->>'identity' OR j.entered_top30_at<>(item->>'entered_top30_at')::timestamptz THEN result_state:='ACTIVE_OR_CHANGED';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
    UPDATE ttv2_planb_pilot.v3_editorial SET state='CLAIMED',ticket=gen_random_uuid(),claimed_at=now() WHERE job_id=j.job_id AND state='PENDING' RETURNING * INTO j;
   ELSE
    IF a->>'job_id' IS NOT NULL OR a->>'mode' IS DISTINCT FROM 'normal' OR coalesce(a->>'hints','')<>'' THEN result_state:='ACTIVE_OR_CHANGED';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
    IF EXISTS(SELECT 1 FROM ttv2_planb_pilot.v3_editorial e WHERE e.owner_id=p_user_id AND e.trend_id=item->>'trend_id' AND e.revision=(item->>'revision')::int AND e.identity=item->>'identity' AND e.entered_top30_at=(item->>'entered_top30_at')::timestamptz AND (e.state='RECEIVED' OR (e.state='FAILED' AND coalesce(e.claimed_at,e.created_at)>now()-interval '30 minutes'))) THEN result_state:='DONE_OR_COOLDOWN';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
    INSERT INTO ttv2_planb_pilot.v3_editorial(owner_id,trend_id,revision,identity,entered_top30_at,captured_at,name,mode,state,ticket,claimed_at) VALUES(p_user_id,item->>'trend_id',(item->>'revision')::int,item->>'identity',(item->>'entered_top30_at')::timestamptz,s.captured_at,item->>'name','normal','CLAIMED',gen_random_uuid(),now()) ON CONFLICT DO NOTHING RETURNING * INTO j;
   END IF;
   IF NOT FOUND THEN result_state:='ACTIVE_OR_CHANGED';RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
   r:=public.ttv3_editorial(p_user_id,'receive',jsonb_build_object('job_id',j.job_id,'ticket',j.ticket,'receipt',a->'receipt'));
   result_state:=coalesce(r->>'state','UNKNOWN');
   IF result_state<>'RECEIVED' OR NOT EXISTS(SELECT 1 FROM ttv2_planb_pilot.v3_editorial e WHERE e.job_id=j.job_id AND e.owner_id=p_user_id AND e.state='RECEIVED' AND e.receipt=a->'receipt') THEN RAISE EXCEPTION USING ERRCODE='ZX001',MESSAGE='reject_item'; END IF;
   out_rows:=out_rows||jsonb_build_array(jsonb_build_object('trend_id',j.trend_id,'name',j.name,'job_id',j.job_id,'state','RECEIVED'));
  EXCEPTION WHEN SQLSTATE 'ZX001' OR data_exception OR unique_violation THEN
   IF SQLSTATE<>'ZX001' THEN result_state:='INVALID_INPUT_OR_CONFLICT'; END IF;
   out_rows:=out_rows||jsonb_build_array(jsonb_build_object('trend_id',a->>'trend_id','state',result_state));
  END;
 END LOOP;
 projection:=public.ttv3_editorial(p_user_id,'read');
 SELECT coalesce(jsonb_agg(x||jsonb_build_object('visible',EXISTS(SELECT 1 FROM jsonb_array_elements(projection->'items') i WHERE i->>'editorial_job_id'=x->>'job_id' AND i->>'status'='explicada'))),'[]'::jsonb) INTO out_rows FROM jsonb_array_elements(out_rows) x;
 SELECT jsonb_object_agg(status,n) INTO c FROM (SELECT i->>'status' status,count(*) n FROM jsonb_array_elements(projection->'items') i GROUP BY 1) z;
 RETURN jsonb_build_object('state','COMPLETE','captured_at',s.captured_at,'results',out_rows,'counts',c,'publication_allowed',false);
END $function$;

CREATE OR REPLACE FUNCTION public.ttv3_image_asset(p_user_id uuid, p_image_job_id uuid, p_kind text)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE
 SET search_path TO ''
AS $function$
declare j ttv2_planb_pilot.v3_image_jobs%rowtype; k text; sh text; sz integer; mt text;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if p_kind not in ('display','archive') then raise exception 'invalid_kind';end if;
 select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=p_image_job_id and state in ('ORIGINAL_STORED','STORED');
 if not found then return jsonb_build_object('state','NOT_FOUND');end if;
 if p_kind='display' and not ttv2_planb_pilot.ttv3_delay_previous_image(p_user_id,p_image_job_id) and not exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=j.owner_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256) then return jsonb_build_object('state','STALE');end if;
 k:=j.owner_id::text||'/'||j.image_job_id::text||'/';
 if p_kind='display' and j.state='STORED' and j.preview_removed_at is null then
  k:=k||'preview.jpg';sh:=j.preview_sha256;sz:=j.preview_bytes;mt:=j.preview_mime;
 elsif j.original_removed_at is null then
  k:=k||'original';sh:=j.original_sha256;sz:=j.original_bytes;mt:=j.original_mime;
 else return jsonb_build_object('state','ARCHIVED_ONLY');end if;
 if not exists(select 1 from storage.objects where bucket_id='ttv3-images' and name=k and metadata->>'size'=sz::text and metadata->>'mimetype'=mt) then return jsonb_build_object('state','OBJECT_NOT_VERIFIED');end if;
 return jsonb_build_object('state','READY','key',k,'sha256',sh,'bytes',sz,'mime',mt,'image_job_id',j.image_job_id,'stored_at',j.stored_at,'trend_id',j.trend_id,'revision',j.revision);
end;
$function$;

CREATE OR REPLACE FUNCTION public.ttv3_image_dispatch(p_user_id uuid, p_op text, p_request_id uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare d ttv2_planb_pilot.v3_image_dispatches%rowtype; j ttv2_planb_pilot.v3_image_jobs%rowtype; e ttv2_planb_pilot.v3_image_eligible%rowtype; t timestamptz:=clock_timestamp(); n int; inflight int;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if p_op not in ('prepare','take','status') or (p_op<>'status' and p_request_id is null) then return jsonb_build_object('state','INVALID_REQUEST');end if;

 -- Recover only abandoned dispatch claims with no upload or storage evidence.
 -- Acquire locks in the same order as image intake and release.
 if exists(select 1 from ttv2_planb_pilot.v3_image_jobs q where q.owner_id=p_user_id and q.state='CLAIMED' and q.claimed_at<=t-interval '10 minutes' and q.upload_started_at is null and q.source_file_id is null and exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=q.owner_id and z.image_job_id=q.image_job_id and z.taken_at=q.claimed_at))
 and pg_try_advisory_xact_lock(hashtextextended('ttv3_image_intake_budget',0)) then
  perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
  for j in select q.* from ttv2_planb_pilot.v3_image_jobs q where q.owner_id=p_user_id and q.state='CLAIMED' and q.claimed_at<=t-interval '10 minutes' and q.upload_started_at is null and q.source_file_id is null and exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=q.owner_id and z.image_job_id=q.image_job_id and z.taken_at=q.claimed_at) for update loop
   perform public.ttv3_image_release(p_user_id,j.image_job_id,j.ticket,'claim_abandoned');
  end loop;
 end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));

 if p_op='status' then
  select count(*) into n from ttv2_planb_pilot.v3_image_eligible v left join ttv2_planb_pilot.v3_image_jobs q on q.editorial_job_id=v.editorial_job_id where v.owner_id=p_user_id and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,v.trend_id,v.identity,v.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,v.trend_id,v.identity,v.entered_top30_at)) and (q.image_job_id is null or (q.state='PENDING' and not exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=q.image_job_id and z.taken_at is null and z.expires_at>t)));
  select count(*) into inflight from ttv2_planb_pilot.v3_image_jobs q join ttv2_planb_pilot.v3_image_eligible v on v.editorial_job_id=q.editorial_job_id and v.owner_id=q.owner_id where q.owner_id=p_user_id and (q.state in ('CLAIMED','UPLOADING') or (q.state='PENDING' and exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=q.image_job_id and z.taken_at is null and z.expires_at>t)));
  return jsonb_build_object('state','READY','available',n,'in_flight',inflight);
 end if;
 select * into d from ttv2_planb_pilot.v3_image_dispatches where owner_id=p_user_id and request_id=p_request_id for update;
 if found then
  if d.taken_at is not null then return jsonb_build_object('state','ALREADY_TAKEN','image_job_id',d.image_job_id);end if;
  if d.expires_at<=t then return jsonb_build_object('state','EXPIRED');end if;
  select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=d.image_job_id and state='PENDING' for update;
  if not found then return jsonb_build_object('state','NO_LONGER_PENDING');end if;
  select * into e from ttv2_planb_pilot.v3_image_eligible where owner_id=p_user_id and editorial_job_id=j.editorial_job_id and editorial_sha256=j.editorial_sha256;
  if not found then return jsonb_build_object('state','STALE');end if;
  if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
 elsif p_op='take' then return jsonb_build_object('state','NOT_FOUND');
 else
  select v.* into e from ttv2_planb_pilot.v3_image_eligible v left join ttv2_planb_pilot.v3_image_jobs q on q.editorial_job_id=v.editorial_job_id where v.owner_id=p_user_id and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,v.trend_id,v.identity,v.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,v.trend_id,v.identity,v.entered_top30_at)) and (q.image_job_id is null or (q.state='PENDING' and q.editorial_sha256=v.editorial_sha256 and not exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=q.image_job_id and z.taken_at is null and z.expires_at>t))) order by v.rank limit 1;
  if not found then return jsonb_build_object('state','IDLE');end if;
  insert into ttv2_planb_pilot.v3_image_jobs(editorial_job_id,owner_id,trend_id,revision,identity,entered_top30_at,editorial_sha256,requested_manually) values(e.editorial_job_id,p_user_id,e.trend_id,e.revision,e.identity,e.entered_top30_at,e.editorial_sha256,true) on conflict(editorial_job_id) do nothing;
  select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and editorial_job_id=e.editorial_job_id and state='PENDING' for update;
  if not found then return jsonb_build_object('state','NO_LONGER_PENDING');end if;
  insert into ttv2_planb_pilot.v3_image_dispatches(owner_id,request_id,image_job_id,expires_at) values(p_user_id,p_request_id,j.image_job_id,t+interval '10 minutes') returning * into d;
 end if;
 if p_op='prepare' then return jsonb_build_object('state','PREPARED','request_id',d.request_id,'image_job_id',j.image_job_id,'editorial_job_id',j.editorial_job_id,'trend_id',j.trend_id,'identity',j.identity,'revision',j.revision,'name',e.name,'expires_at',d.expires_at,'publication_allowed',false,'editorial_sha256',j.editorial_sha256,'visual_prompt_version','V3_ORIGINAL_GAG_20261201','visual_prompt',ttv2_planb_pilot.ttv3_image_visual_prompt_v2(e.name,e.explanation,e.cause_status),'visual_prompt_compact_version','V3_GAG_COMPACT_20261202','visual_prompt_compact',ttv2_planb_pilot.ttv3_image_visual_prompt_compact(e.name,e.explanation,e.cause_status));end if;
 update ttv2_planb_pilot.v3_image_jobs set state='CLAIMED',ticket=gen_random_uuid(),claimed_at=t,requested_manually=true where image_job_id=j.image_job_id and state='PENDING' returning * into j;
 if not found then return jsonb_build_object('state','CLAIM_REJECTED');end if;
 update ttv2_planb_pilot.v3_image_dispatches set taken_at=t where owner_id=p_user_id and request_id=p_request_id;
 return to_jsonb(j)||jsonb_build_object('name',e.name,'explanation',e.explanation,'cause_status',e.cause_status,'publication_allowed',false,'visual_prompt_version','V3_ORIGINAL_GAG_20261201','visual_prompt',ttv2_planb_pilot.ttv3_image_visual_prompt_v2(e.name,e.explanation,e.cause_status),'visual_prompt_compact_version','V3_GAG_COMPACT_20261202','visual_prompt_compact',ttv2_planb_pilot.ttv3_image_visual_prompt_compact(e.name,e.explanation,e.cause_status));
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_image_dispatch_exact(p_user_id uuid, p_request_id uuid, p_image_job_id uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare d ttv2_planb_pilot.v3_image_dispatches%rowtype; j ttv2_planb_pilot.v3_image_jobs%rowtype; e ttv2_planb_pilot.v3_image_eligible%rowtype; t timestamptz:=clock_timestamp();
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if p_request_id is null or p_image_job_id is null then return jsonb_build_object('state','INVALID_REQUEST');end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into d from ttv2_planb_pilot.v3_image_dispatches where owner_id=p_user_id and request_id=p_request_id for update;
 if found then
  if d.image_job_id<>p_image_job_id then return jsonb_build_object('state','REQUEST_CONFLICT');end if;
  if d.taken_at is not null then return jsonb_build_object('state','ALREADY_TAKEN','image_job_id',d.image_job_id);end if;
  if d.expires_at<=t then return jsonb_build_object('state','EXPIRED');end if;
 end if;
 select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=p_image_job_id and state='PENDING' for update;
 if not found then return jsonb_build_object('state','NO_LONGER_PENDING');end if;
 select * into e from ttv2_planb_pilot.v3_image_eligible where owner_id=p_user_id and editorial_job_id=j.editorial_job_id and editorial_sha256=j.editorial_sha256;
 if not found then return jsonb_build_object('state','STALE');end if;
 if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
 if d.request_id is null then
  if exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=p_image_job_id and z.taken_at is null and z.expires_at>t) then return jsonb_build_object('state','BUSY');end if;
  insert into ttv2_planb_pilot.v3_image_dispatches(owner_id,request_id,image_job_id,expires_at) values(p_user_id,p_request_id,p_image_job_id,t+interval '10 minutes') returning * into d;
 end if;
 return jsonb_build_object('state','PREPARED','request_id',d.request_id,'image_job_id',j.image_job_id,'editorial_job_id',j.editorial_job_id,'trend_id',j.trend_id,'identity',j.identity,'revision',j.revision,'name',e.name,'expires_at',d.expires_at,'publication_allowed',false,'editorial_sha256',j.editorial_sha256,'visual_prompt_version','V3_ORIGINAL_GAG_20261201','visual_prompt',ttv2_planb_pilot.ttv3_image_visual_prompt_v2(e.name,e.explanation,e.cause_status),'visual_prompt_compact_version','V3_GAG_COMPACT_20261202','visual_prompt_compact',ttv2_planb_pilot.ttv3_image_visual_prompt_compact(e.name,e.explanation,e.cause_status));
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_image_manual_action(p_user_id uuid, p_image_job_id uuid, p_request_id uuid, p_action text, p_phase text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare j ttv2_planb_pilot.v3_image_jobs%rowtype; a ttv2_planb_pilot.v3_image_manual_actions%rowtype; new_id uuid; r jsonb; k text; eligible boolean; t timestamptz;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if p_image_job_id is null or p_request_id is null or p_action is null or p_action not in ('suppress','regenerate') or p_phase is null or p_phase not in ('prepare','complete') then return jsonb_build_object('state','INVALID_REQUEST');end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_image_intake_budget',0));
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into a from ttv2_planb_pilot.v3_image_manual_actions where owner_id=p_user_id and request_id=p_request_id for update;
 if found then
  if a.old_image_job_id<>p_image_job_id or a.action<>p_action then return jsonb_build_object('state','REQUEST_CONFLICT');end if;
  if a.finished_at is not null then return a.result;end if;
 elsif p_phase='prepare' then
  select * into a from ttv2_planb_pilot.v3_image_manual_actions where owner_id=p_user_id and old_image_job_id=p_image_job_id and finished_at is null for update;
  if found then
   if a.action<>p_action then return jsonb_build_object('state','ACTION_IN_PROGRESS');end if;
  else
   select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=p_image_job_id for update;
   if not found then return jsonb_build_object('state','NOT_FOUND');end if;
   if p_action='regenerate' and ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
   if p_action='regenerate' and ttv2_planb_pilot.ttv3_is_marked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
   if j.state='SUPPRESSED' and p_action='suppress' then return jsonb_build_object('state','SUPPRESSED','image_job_id',j.image_job_id);end if;
   if j.state not in ('ORIGINAL_STORED','STORED','SUPPRESSED') then return jsonb_build_object('state','NOT_ACTIONABLE','image_state',j.state);end if;
   if not exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=j.owner_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256 and v.identity=j.identity and v.revision=j.revision and v.entered_top30_at=j.entered_top30_at) then return jsonb_build_object('state','STALE');end if;
   insert into ttv2_planb_pilot.v3_image_manual_actions(owner_id,request_id,old_image_job_id,editorial_job_id,action,old_record)
   values(p_user_id,p_request_id,j.image_job_id,j.editorial_job_id,p_action,to_jsonb(j)-'ticket') returning * into a;
   update ttv2_planb_pilot.v3_image_jobs set state='DELETING',ticket=null where image_job_id=j.image_job_id;
  end if;
 else return jsonb_build_object('state','NOT_PREPARED');end if;
 select * into j from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=a.old_image_job_id and editorial_job_id=a.editorial_job_id and state='DELETING' for update;
 if not found then return jsonb_build_object('state','ACTION_CONFLICT');end if;
 k:=p_user_id::text||'/'||j.image_job_id::text||'/';
 if p_phase='prepare' then return jsonb_build_object('state','DELETE_READY','request_id',a.request_id,'image_job_id',j.image_job_id,'paths',jsonb_build_array(k||'original',k||'preview.jpg'));end if;
 if exists(select 1 from storage.objects where bucket_id='ttv3-images' and name in (k||'original',k||'preview.jpg')) then return jsonb_build_object('state','DELETE_PENDING','request_id',a.request_id,'image_job_id',j.image_job_id);end if;
 t:=clock_timestamp();
 eligible:=exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=j.owner_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256 and v.identity=j.identity and v.revision=j.revision and v.entered_top30_at=j.entered_top30_at);
 if p_action='regenerate' and eligible then
  new_id:=gen_random_uuid();
  update ttv2_planb_pilot.v3_image_jobs set image_job_id=new_id,state='PENDING',requested_manually=true,created_at=t,claimed_at=null,ticket=null,stored_at=null,original_sha256=null,preview_sha256=null,original_bytes=null,preview_bytes=null,original_mime=null,preview_mime=null,archived_at=null,archived_sha256=null,original_removed_at=null,preview_removed_at=null,upload_started_at=null,source_file_id=null,left_top30_at=null,retention_purged_at=null,retention_test_original_left_at=null,manual_removed_at=null,generation_failure_count=0,last_generation_failure_at=null,last_generation_failure_reason=null where image_job_id=j.image_job_id;
  r:=jsonb_build_object('state','PENDING','image_job_id',new_id,'editorial_job_id',j.editorial_job_id,'old_image_job_id',j.image_job_id,'physical_deleted',true,'publication_allowed',false);
 else
  update ttv2_planb_pilot.v3_image_jobs set state='SUPPRESSED',ticket=null,manual_removed_at=t,original_removed_at=coalesce(original_removed_at,t),preview_removed_at=case when preview_bytes is not null then coalesce(preview_removed_at,t) else preview_removed_at end where image_job_id=j.image_job_id;
  r:=jsonb_build_object('state',case when p_action='regenerate' then 'STALE' else 'SUPPRESSED' end,'image_job_id',j.image_job_id,'editorial_job_id',j.editorial_job_id,'physical_deleted',true,'publication_allowed',false);
 end if;
 update ttv2_planb_pilot.v3_image_manual_actions set finished_at=t,result=r where owner_id=p_user_id and request_id=a.request_id;
 return r;
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_image_queue(p_user_id uuid, p_op text, p_args jsonb DEFAULT '{}'::jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare q ttv2_planb_pilot.v3_image_jobs%rowtype; e ttv2_planb_pilot.v3_image_eligible%rowtype; out_rows jsonb; s ttv2_planb_pilot.v3_cloud_snapshot%rowtype;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if jsonb_typeof(p_args) is distinct from 'object' or p_op not in ('list','enqueue','claim','claim_exact','status','retry_failed') then raise exception 'invalid_op';end if;
 if p_op='status' then
  select * into q from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=(p_args->>'image_job_id')::uuid;
  if not found then return jsonb_build_object('state','NOT_FOUND');end if;
  return to_jsonb(q)-'ticket';
 end if;
 if p_op='list' then
  select coalesce(jsonb_agg(jsonb_build_object('editorial_job_id',v.editorial_job_id,'trend_id',v.trend_id,'revision',v.revision,'name',v.name,'rank',v.rank,'delayed',ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,v.trend_id,v.identity,v.entered_top30_at),'marked_r',ttv2_planb_pilot.ttv3_is_marked(p_user_id,v.trend_id,v.identity,v.entered_top30_at),'image_job_id',j.image_job_id,'image_state',coalesce(j.state,'MISSING'),'preview_available',coalesce(j.state='STORED' and j.preview_removed_at is null,false),'original_available',coalesce(j.state in ('ORIGINAL_STORED','STORED') and j.original_removed_at is null,false),'archived',j.archived_at is not null,'last_generation_failure_reason',j.last_generation_failure_reason,'generation_failure_count',coalesce(j.generation_failure_count,0),'retry_allowed',coalesce(j.state='FAILED' and j.last_generation_failure_reason in ('generation_error','visual_mismatch','claim_abandoned') and j.ticket is null and j.claimed_at is null and j.upload_started_at is null and j.source_file_id is null and j.stored_at is null and j.original_sha256 is null and j.original_bytes is null and j.preview_sha256 is null and j.preview_bytes is null and j.original_removed_at is null and j.retention_purged_at is null and not exists(select 1 from storage.objects so where so.bucket_id='ttv3-images' and so.name like j.owner_id::text||'/'||j.image_job_id::text||'/%'),false)) order by v.rank),'[]'::jsonb) into out_rows
  from ttv2_planb_pilot.v3_image_eligible v left join ttv2_planb_pilot.v3_image_jobs j on j.editorial_job_id=v.editorial_job_id and j.owner_id=v.owner_id and j.editorial_sha256=v.editorial_sha256 where v.owner_id=p_user_id;
  return jsonb_build_object('state','READY','items',out_rows,'publication_allowed',false);
 end if;
 if p_op='retry_failed' then
  perform pg_advisory_xact_lock(hashtextextended('ttv3_image_intake_budget',0));
  perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
  select * into q from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and image_job_id=(p_args->>'image_job_id')::uuid for update;
  if not found then return jsonb_build_object('state','NOT_FOUND');end if;
  if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,q.trend_id,q.identity,q.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,q.trend_id,q.identity,q.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
  if q.last_generation_failure_reason='policy_refusal' then return jsonb_build_object('state','POLICY_REFUSAL');end if;
  if q.state not in ('FAILED','PENDING') or q.last_generation_failure_reason is null or q.last_generation_failure_reason not in ('generation_error','visual_mismatch','claim_abandoned') or q.ticket is not null or q.claimed_at is not null or q.upload_started_at is not null or q.source_file_id is not null or q.stored_at is not null or q.original_sha256 is not null or q.original_bytes is not null or q.preview_sha256 is not null or q.preview_bytes is not null or q.original_removed_at is not null or q.retention_purged_at is not null then return jsonb_build_object('state','RETRY_REJECTED');end if;
  if exists(select 1 from storage.objects so where so.bucket_id='ttv3-images' and so.name like q.owner_id::text||'/'||q.image_job_id::text||'/%') then return jsonb_build_object('state','UPLOAD_UNCERTAIN');end if;
  if not exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=p_user_id and v.editorial_job_id=q.editorial_job_id and v.editorial_sha256=q.editorial_sha256) then return jsonb_build_object('state','STALE');end if;
  if q.state='PENDING' then return jsonb_build_object('state','PENDING','image_job_id',q.image_job_id,'idempotent',true,'publication_allowed',false);end if;
  if exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=q.image_job_id and z.taken_at is null and z.expires_at>clock_timestamp()) then return jsonb_build_object('state','BUSY');end if;
  update ttv2_planb_pilot.v3_image_jobs set state='PENDING',requested_manually=true where image_job_id=q.image_job_id;
  return jsonb_build_object('state','PENDING','image_job_id',q.image_job_id,'generation_failure_count',q.generation_failure_count,'publication_allowed',false);
 end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for share;
 if not found then return jsonb_build_object('state','EMPTY');end if;
 if s.captured_at>now()+interval '60 seconds' then return jsonb_build_object('state','INVALID_CAPTURE');end if;
 update ttv2_planb_pilot.v3_image_jobs j set state='STALE' where j.owner_id=p_user_id and j.state='PENDING' and not exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=j.owner_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256);
 -- Expired claims are retained as FAILED, not automatically resent while binary intake is uncertain.
 update ttv2_planb_pilot.v3_image_jobs j set state='FAILED' where j.owner_id=p_user_id and j.state='CLAIMED' and j.claimed_at<now()-interval '30 minutes';
 if p_op='enqueue' then
  select * into e from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=p_user_id and v.editorial_job_id=(p_args->>'editorial_job_id')::uuid;
  if not found then return jsonb_build_object('state','IDENTITY_MISMATCH');end if;
  if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
  insert into ttv2_planb_pilot.v3_image_jobs(editorial_job_id,owner_id,trend_id,revision,identity,entered_top30_at,editorial_sha256,requested_manually) values(e.editorial_job_id,e.owner_id,e.trend_id,e.revision,e.identity,e.entered_top30_at,e.editorial_sha256,true) on conflict(editorial_job_id) do nothing returning * into q;
  if not found then
   update ttv2_planb_pilot.v3_image_jobs set requested_manually=true where editorial_job_id=e.editorial_job_id and owner_id=p_user_id and state='PENDING' and not requested_manually returning * into q;
   if not found then return jsonb_build_object('state','DUPLICATE');end if;
  end if;
  return jsonb_build_object('state','PENDING','image_job_id',q.image_job_id,'publication_allowed',false);
 end if;
 if p_op='claim' then
  if not exists(select 1 from ttv2_planb_pilot.v3_image_jobs where owner_id=p_user_id and state='PENDING') then
   insert into ttv2_planb_pilot.v3_image_jobs(editorial_job_id,owner_id,trend_id,revision,identity,entered_top30_at,editorial_sha256)
   select v.editorial_job_id,v.owner_id,v.trend_id,v.revision,v.identity,v.entered_top30_at,v.editorial_sha256 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=p_user_id and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,v.trend_id,v.identity,v.entered_top30_at) and not exists(select 1 from ttv2_planb_pilot.v3_image_jobs j where j.editorial_job_id=v.editorial_job_id) order by v.rank limit 1 on conflict do nothing;
  end if;
 end if;
 select j.* into q from ttv2_planb_pilot.v3_image_jobs j where j.owner_id=p_user_id and j.state='PENDING' and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,j.trend_id,j.identity,j.entered_top30_at)) and not exists(select 1 from ttv2_planb_pilot.v3_image_dispatches z where z.owner_id=p_user_id and z.image_job_id=j.image_job_id and z.taken_at is null and z.expires_at>clock_timestamp()) and (p_op='claim' or (p_op='claim_exact' and j.requested_manually and j.image_job_id=(p_args->>'image_job_id')::uuid)) and exists(select 1 from ttv2_planb_pilot.v3_image_eligible v where v.owner_id=p_user_id and v.editorial_job_id=j.editorial_job_id and v.editorial_sha256=j.editorial_sha256) order by j.requested_manually desc,j.created_at,j.image_job_id limit 1 for update skip locked;
 if not found then return jsonb_build_object('state',case when p_op='claim' then 'IDLE' else 'CLAIM_REJECTED' end);end if;
 update ttv2_planb_pilot.v3_image_jobs set state='CLAIMED',ticket=gen_random_uuid(),claimed_at=now() where image_job_id=q.image_job_id and state='PENDING' returning * into q;
 if not found then return jsonb_build_object('state','CLAIM_REJECTED');end if;
 select * into strict e from ttv2_planb_pilot.v3_image_eligible where owner_id=p_user_id and editorial_job_id=q.editorial_job_id and editorial_sha256=q.editorial_sha256;
 return to_jsonb(q)||jsonb_build_object('name',e.name,'explanation',e.explanation,'cause_status',e.cause_status,'publication_allowed',false);
end;
$function$;

CREATE OR REPLACE FUNCTION public.ttv3_manual_chat_link(p_user_id uuid, p_op text, p_request_id uuid, p_job_id uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare d ttv2_planb_pilot.v3_manual_chat_links%rowtype; j ttv2_planb_pilot.v3_editorial%rowtype; s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; t timestamptz:=clock_timestamp(); r jsonb; q record;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if p_op not in ('prepare','take') or p_request_id is null or p_job_id is null then return jsonb_build_object('state','INVALID_REQUEST');end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into d from ttv2_planb_pilot.v3_manual_chat_links where owner_id=p_user_id and request_id=p_request_id for update;
 if found then
  if d.job_id<>p_job_id then return jsonb_build_object('state','REQUEST_CONFLICT');end if;
  if d.taken_at is not null then return jsonb_build_object('state','ALREADY_TAKEN');end if;
  if d.expires_at<=t then return jsonb_build_object('state','EXPIRED');end if;
 elsif p_op='take' then return jsonb_build_object('state','NOT_FOUND');end if;
 select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for share;
 if not found or s.captured_at not between t-interval '20 minutes' and t+interval '60 seconds' then return jsonb_build_object('state','STALE_CAPTURE');end if;
 select * into j from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.job_id=p_job_id and e.requested_manually and e.state='PENDING' and exists(select 1 from jsonb_array_elements(s.items)i where i->>'trend_id'=e.trend_id and i->>'identity'=e.identity and (i->>'revision')::int=e.revision and (i->>'entered_top30_at')::timestamptz=e.entered_top30_at and i->>'status'<>'desestimada') for update;
 if not found then return jsonb_build_object('state','NO_LONGER_PENDING');end if;
 if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,j.trend_id,j.identity,j.entered_top30_at) then return jsonb_build_object('state','MARKED_R');end if;
 -- Individual requests cannot claim a trend reserved in a live batch.
 for q in select b.batch_id from ttv2_planb_pilot.v3_editorial_batches b cross join lateral jsonb_array_elements(b.candidates)c where b.owner_id=p_user_id and b.finished_at is null and c->>'trend_id'=j.trend_id loop
  r:=public.ttv3_editorial_batch(p_user_id,'status',q.batch_id,null);
  if r->>'active'='true' then return jsonb_build_object('state','BUSY','batch_id',q.batch_id);end if;
 end loop;
 if d.request_id is null then
  if exists(select 1 from ttv2_planb_pilot.v3_manual_chat_links z where z.owner_id=p_user_id and z.job_id=p_job_id and z.taken_at is null and z.expires_at>t) then return jsonb_build_object('state','BUSY');end if;
  insert into ttv2_planb_pilot.v3_manual_chat_links(owner_id,request_id,job_id,created_at,expires_at) values(p_user_id,p_request_id,p_job_id,t,t+interval '10 minutes') returning * into d;
 end if;
 if p_op='prepare' then return jsonb_build_object('state','PREPARED','request_id',d.request_id,'job_id',j.job_id,'name',j.name,'mode',j.mode,'trend_id',j.trend_id,'identity',j.identity,'revision',j.revision,'expires_at',d.expires_at,'publication_allowed',false);end if;
 r:=public.ttv3_manual_dispatch(p_user_id,'claim_exact',p_job_id);
 if r->>'state'='CLAIMED' then update ttv2_planb_pilot.v3_manual_chat_links set taken_at=(select claimed_at from ttv2_planb_pilot.v3_editorial where owner_id=p_user_id and job_id=p_job_id) where owner_id=p_user_id and request_id=p_request_id;end if;
 return r;
end;$function$;

CREATE OR REPLACE FUNCTION public.ttv3_manual_dispatch(p_user_id uuid, p_op text, p_job_id uuid DEFAULT NULL::uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; j ttv2_planb_pilot.v3_editorial%rowtype;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed'; end if;
 if p_op not in ('next','claim_exact') then raise exception 'invalid_op'; end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for share;
 if not found then return jsonb_build_object('state','EMPTY'); end if;
 if s.captured_at not between now()-interval '20 minutes' and now()+interval '60 seconds' then return jsonb_build_object('state','STALE_CAPTURE');end if;
 select e.* into j from ttv2_planb_pilot.v3_editorial e
 where e.owner_id=p_user_id and e.state='PENDING' and e.requested_manually and (not ttv2_planb_pilot.ttv3_is_marked(p_user_id,e.trend_id,e.identity,e.entered_top30_at) and not ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,e.trend_id,e.identity,e.entered_top30_at))
 and ((p_op='next' and e.manual_dispatch_at is null) or (p_op='claim_exact' and e.job_id=p_job_id))
 and exists(select 1 from jsonb_array_elements(s.items) i where i->>'trend_id'=e.trend_id and (i->>'revision')::int=e.revision and i->>'identity'=e.identity and (i->>'entered_top30_at')::timestamptz=e.entered_top30_at and i->>'status'<>'desestimada')
 order by e.created_at,e.job_id limit 1 for update skip locked;
 if not found then return jsonb_build_object('state',case when p_op='next' then 'IDLE' else 'CLAIM_REJECTED' end);end if;
 if p_op='next' then
   update ttv2_planb_pilot.v3_editorial set manual_dispatch_at=now() where job_id=j.job_id;
   return jsonb_build_object('state','DISPATCH','job_id',j.job_id,'publication_allowed',false);
 end if;
 update ttv2_planb_pilot.v3_editorial set state='CLAIMED',ticket=gen_random_uuid(),claimed_at=now(),manual_dispatch_at=coalesce(manual_dispatch_at,now()) where job_id=j.job_id and state='PENDING' returning * into j;
 if not found then return jsonb_build_object('state','CLAIM_REJECTED');end if;
 return jsonb_build_object('state','CLAIMED','jobs',jsonb_build_array(to_jsonb(j)),'publication_allowed',false);
end;
$function$;

CREATE OR REPLACE FUNCTION public.ttv3_revise(p_user_id uuid, p_args jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare s ttv2_planb_pilot.v3_cloud_snapshot%rowtype; item jsonb; j ttv2_planb_pilot.v3_editorial%rowtype; r jsonb; changed jsonb; mode text;
begin
 if public.ttv2_bench_is_allowed(p_user_id) is distinct from true then raise exception 'not_allowed';end if;
 if jsonb_typeof(p_args) is distinct from 'object' or (select count(*) from jsonb_object_keys(p_args))<>6 or p_args->>'trend_id' !~ '^trv2-[a-f0-9]{24}$' or p_args->>'identity' !~ '^[a-f0-9]{64}$' or p_args->>'revision' !~ '^[1-9][0-9]*$' or p_args->>'entered_top30_at' is null or coalesce(length(p_args->>'hints'),2001)>2000 then return jsonb_build_object('state','INVALID_REQUEST');end if;
 mode:=p_args->>'mode';if mode not in ('rei_t','re_x') then return jsonb_build_object('state','INVALID_REQUEST');end if;
 perform pg_advisory_xact_lock(hashtextextended('ttv3_editorial:'||p_user_id::text,0));
 select * into s from ttv2_planb_pilot.v3_cloud_snapshot where owner_id=p_user_id for update;
 if not found or s.captured_at<now()-interval '20 minutes' then return jsonb_build_object('state','STALE_CAPTURE');end if;
 select value into item from jsonb_array_elements(s.items) where value->>'trend_id'=p_args->>'trend_id' and value->>'identity'=p_args->>'identity' and value->>'revision'=p_args->>'revision' and (value->>'entered_top30_at')::timestamptz=(p_args->>'entered_top30_at')::timestamptz and value->>'status'<>'desestimada';
 if not found then return jsonb_build_object('state','IDENTITY_MISMATCH');end if;
 if ttv2_planb_pilot.ttv3_delay_blocked(p_user_id,item->>'trend_id',item->>'identity',(item->>'entered_top30_at')::timestamptz) then return jsonb_build_object('state','DELAYED');end if;
 if ttv2_planb_pilot.ttv3_is_marked(p_user_id,item->>'trend_id',item->>'identity',(item->>'entered_top30_at')::timestamptz) then return jsonb_build_object('state','MARKED_R');end if;
 if exists(select 1 from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=item->>'trend_id' and e.state in ('PENDING','CLAIMED')) then return jsonb_build_object('state','EDITORIAL_IN_PROGRESS');end if;
 if exists(select 1 from ttv2_planb_pilot.v3_image_jobs k where k.owner_id=p_user_id and k.trend_id=item->>'trend_id' and k.state in ('CLAIMED','UPLOADING')) then return jsonb_build_object('state','IMAGE_IN_PROGRESS');end if;
 select * into j from ttv2_planb_pilot.v3_editorial e where e.owner_id=p_user_id and e.trend_id=item->>'trend_id' and e.identity=item->>'identity' and e.revision=(item->>'revision')::int and e.entered_top30_at=(item->>'entered_top30_at')::timestamptz and e.state in ('RECEIVED','FAILED') order by e.created_at desc,e.job_id desc limit 1;
 if not found then return jsonb_build_object('state','EDITORIAL_NOT_READY');end if;
 if (item->>'revision')::int>=999999 then return jsonb_build_object('state','REVISION_LIMIT');end if;
 select jsonb_agg(case when v.value->>'trend_id'=item->>'trend_id' then v.value||jsonb_build_object('revision',(item->>'revision')::int+1,'status','pendiente','summary','','text','') else v.value end order by v.ordinality) into changed from jsonb_array_elements(s.items) with ordinality v(value,ordinality);
 update ttv2_planb_pilot.v3_cloud_snapshot set items=changed,updated_at=now(),generation=gen_random_uuid() where owner_id=p_user_id;
 if mode='rei_t' then delete from ttv2_planb_pilot.v3_trend_marks where owner_id=p_user_id and trend_id=item->>'trend_id' and identity=item->>'identity' and entered_top30_at=(item->>'entered_top30_at')::timestamptz;end if;
 r:=public.ttv3_manual_enqueue(p_user_id,jsonb_build_object('trend_id',item->>'trend_id','revision',(item->>'revision')::int+1,'identity',item->>'identity','entered_top30_at',item->>'entered_top30_at','mode',mode,'hints',p_args->>'hints'));
 if r->>'state'<>'PENDING' then raise exception 'REVISE_ENQUEUE_FAILED';end if;
 return r||jsonb_build_object('revision',(item->>'revision')::int+1,'identity',item->>'identity','entered_top30_at',item->>'entered_top30_at');
end $function$;
