create table public.square_vendors (
    id text primary key,
    name text not null,
    status text not null check(status in ('ACTIVE','INACTIVE')),
    version bigint,
    updated_at timestamptz,
    synced_at timestamptz not null default now()
);
alter table public.square_vendors enable row level security;
revoke all on public.square_vendors from public, anon, authenticated;
grant select, insert, update on public.square_vendors to service_role;
create view public.square_variation_vendors with (security_invoker=true) as
select v.id variation_id, v.item_id, i.name item_name, v.name variation_name,
       coalesce((i.raw_json#>>'{item_data,is_archived}')::boolean,false) is_archived,
       v.raw_json#>>'{item_variation_data,stockable}'='true' as stockable,
       v.raw_json#>'{item_variation_data,stockable_conversion}' as stockable_conversion,
       e.ordinality=1 as is_default,
       e.info->>'vendor_id' as vendor_id,
       sv.name vendor_name, sv.status vendor_status,
       e.info->>'vendor_code' as vendor_code,
       (e.info#>>'{unit_cost_money,amount}')::bigint as unit_cost_amount,
       e.info#>>'{unit_cost_money,currency}' as unit_cost_currency
from public.square_catalogue_variations v
join public.square_catalogue_items i on i.id=v.item_id
left join lateral jsonb_array_elements(coalesce(v.raw_json#>'{item_variation_data,vendor_information}','[]'::jsonb)) with ordinality e(info,ordinality) on true
left join public.square_vendors sv on sv.id=e.info->>'vendor_id'
where not coalesce(v.is_deleted,false) and not coalesce(i.is_deleted,false);
revoke all on public.square_variation_vendors from public, anon, authenticated;
grant select on public.square_variation_vendors to service_role;
