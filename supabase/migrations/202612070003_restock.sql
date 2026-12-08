-- US-37: replace the manual sold-out switch with counted stock. Each menu item starts at 10,
-- successful orders consume their quantities atomically, and kitchen staff can reset an item
-- to the default. Apply after 202612070002_stock_race.sql so place_order locks every selected row.

alter table public.menu_items
  add column if not exists stock_count integer;

update public.menu_items
set stock_count = case when available then 10 else 0 end
where stock_count is null;

alter table public.menu_items
  alter column stock_count set default 10,
  alter column stock_count set not null;

alter table public.menu_items
  drop constraint if exists menu_items_stock_count_check;
alter table public.menu_items
  add constraint menu_items_stock_count_check check (stock_count between 0 and 10);

create or replace function public.sync_menu_stock()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if tg_op = 'INSERT' or new.stock_count is distinct from old.stock_count then
    new.available := new.stock_count > 0;
  elsif new.available is distinct from old.available then
    new.stock_count := case when new.available then 10 else 0 end;
  end if;
  return new;
end;
$$;

drop trigger if exists sync_menu_stock on public.menu_items;
create trigger sync_menu_stock
before insert or update of stock_count, available on public.menu_items
for each row execute function public.sync_menu_stock();

create or replace function public.consume_order_item_stock()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  update public.menu_items
  set stock_count = stock_count - new.quantity
  where id = new.menu_item_id and stock_count >= new.quantity;
  if not found then
    raise exception 'place_order: an item does not have enough stock' using errcode = '22023';
  end if;
  return new;
end;
$$;

drop trigger if exists consume_order_item_stock on public.order_items;
create trigger consume_order_item_stock
before insert on public.order_items
for each row execute function public.consume_order_item_stock();

create or replace function public.restore_cancelled_order_stock()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  -- Lock the rows in id order first, as place_order does, so a cancel and an order that
  -- share items can't deadlock.
  perform 1
  from public.menu_items m
  where m.id in (select i.menu_item_id from public.order_items i where i.order_id = new.id)
  order by m.id
  for update;

  update public.menu_items m
  set stock_count = least(10, m.stock_count + i.quantity)
  from public.order_items i
  where i.order_id = new.id and i.menu_item_id = m.id;
  return new;
end;
$$;

drop trigger if exists restore_cancelled_order_stock on public.orders;
create trigger restore_cancelled_order_stock
after update of status on public.orders
for each row
when (new.status = 'Cancelled' and old.status is distinct from new.status)
execute function public.restore_cancelled_order_stock();

create or replace function public.restock_item(p_id text)
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_stock integer;
begin
  if not public.is_kitchen() then
    raise exception 'restock_item: kitchen access required' using errcode = '42501';
  end if;
  if p_id is null then
    raise exception 'restock_item: item is required' using errcode = '22023';
  end if;
  update public.menu_items
  set stock_count = 10
  where id = p_id
  returning stock_count into v_stock;
  if not found then
    raise exception 'restock_item: item not found' using errcode = 'P0002';
  end if;
  return v_stock;
end;
$$;

revoke all on function public.restock_item(text) from public, anon;
grant execute on function public.restock_item(text) to authenticated;

-- Keep the old RPC safe for older clients while the UI switches to restocking.
create or replace function public.set_item_availability(p_id text, p_available boolean)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not public.is_kitchen() then
    raise exception 'set_item_availability: kitchen access required' using errcode = '42501';
  end if;
  if p_id is null or p_available is null then
    raise exception 'set_item_availability: item and availability are required' using errcode = '22023';
  end if;
  update public.menu_items
  set stock_count = case when p_available then 10 else 0 end
  where id = p_id;
  if not found then
    raise exception 'set_item_availability: item not found' using errcode = 'P0002';
  end if;
end;
$$;

revoke all on function public.sync_menu_stock() from public, anon, authenticated;
revoke all on function public.consume_order_item_stock() from public, anon, authenticated;
revoke all on function public.restore_cancelled_order_stock() from public, anon, authenticated;
