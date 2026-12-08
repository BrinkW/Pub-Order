-- US-35: let a student schedule pickup instead of always ordering for immediate preparation.
-- The existing place_order function remains the single meal-validation path. This wrapper
-- adds the schedule in the same transaction and keeps retries idempotent.

alter table public.orders
  add column if not exists scheduled_for timestamptz;

alter table public.orders
  drop constraint if exists orders_scheduled_after_created;
alter table public.orders
  add constraint orders_scheduled_after_created
  check (scheduled_for is null or scheduled_for > created_at);

create index if not exists orders_scheduled_idx
  on public.orders (scheduled_for)
  where scheduled_for is not null;

create or replace function public.place_scheduled_order(
  p_idempotency_key uuid,
  p_swipes integer,
  p_items jsonb,
  p_scheduled_for timestamptz default null
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_user uuid := auth.uid();
  v_order uuid;
begin
  if v_user is null then
    raise exception 'place_scheduled_order: sign in required' using errcode = '42501';
  end if;
  if p_idempotency_key is null then
    raise exception 'place_scheduled_order: missing idempotency key' using errcode = '22023';
  end if;

  -- Match place_order's per-student lock. A retry waits for the first request, then returns
  -- the original order without changing its pickup time.
  perform pg_advisory_xact_lock(hashtextextended('place_order:' || v_user::text, 0));
  select o.id into v_order
  from public.orders o
  where o.user_id = v_user and o.idempotency_key = p_idempotency_key;
  if found then
    return v_order;
  end if;

  -- PT422 (not 22023, which means the meal changed) so the API can name the pickup time.
  if p_scheduled_for is not null and p_scheduled_for < now() + interval '10 minutes' then
    raise exception 'place_scheduled_order: pickup time is too soon'
      using errcode = 'PT422', detail = 'pickup_too_soon';
  end if;
  if p_scheduled_for is not null and p_scheduled_for > now() + interval '7 days' then
    raise exception 'place_scheduled_order: pickup time is too far away'
      using errcode = 'PT422', detail = 'pickup_too_far';
  end if;

  v_order := public.place_order(p_idempotency_key, p_swipes, p_items);
  update public.orders
  set scheduled_for = p_scheduled_for
  where id = v_order;
  return v_order;
end;
$$;

revoke all on function public.place_scheduled_order(uuid, integer, jsonb, timestamptz)
  from public, anon;
grant execute on function public.place_scheduled_order(uuid, integer, jsonb, timestamptz)
  to authenticated;
