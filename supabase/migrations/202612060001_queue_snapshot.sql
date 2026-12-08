-- US-34: public queue size and estimated wait without exposing anyone's order.
-- Received and Preparing orders still need kitchen time. Ready, Collected and Cancelled
-- orders no longer contribute. The first release uses a deliberately simple five-minute
-- estimate per active order; this is an estimate, not a promised pickup time.

create index if not exists orders_active_status_idx
  on public.orders (status)
  where status in ('Received', 'Preparing');

create or replace function public.queue_snapshot()
returns table (orders_in_queue bigint, estimated_wait_minutes integer)
language sql
stable
security definer
set search_path = ''
as $$
  select
    count(*)::bigint as orders_in_queue,
    (count(*) * 5)::integer as estimated_wait_minutes
  from public.orders
  where status in ('Received', 'Preparing');
$$;

revoke all on function public.queue_snapshot() from public;
grant execute on function public.queue_snapshot() to anon, authenticated;
