-- =====================================================================
-- supabase_5_publish.sql
-- content_drafts: «published» (нийтэлсэн) төлөвийг зөвшөөрөх,
-- Facebook-ийн постын дугаар болон нийтэлсэн цагийг хадгалах баганууд.
-- Supabase -> SQL Editor дээр бүхлээр нь хуулж тавиад "Run" дарна.
-- Хэдэн удаа ажиллуулсан ч аюулгүй: байгаа зүйлийг дахин үүсгэхгүй, өгөгдөл устгахгүй.
-- =====================================================================

-- 1. Баганууд (байхгүй бол л нэмнэ)
alter table public.content_drafts
  add column if not exists status       text not null default 'draft',  -- supabase.sql-тэй ижил
  add column if not exists fb_post_id   text,                           -- Facebook-ийн постын дугаар
  add column if not exists published_at timestamptz;                    -- нийтэлсэн цаг

-- 2. status-д ямар утга бичиж болохыг заана
--    Хуучин дүрэм байвал (published-ийг хориглож байж магадгүй) эхлээд арилгана.
do $$
declare c record;
begin
  for c in
    select conname from pg_constraint
    where conrelid = 'public.content_drafts'::regclass
      and contype = 'c'
      and pg_get_constraintdef(oid) ilike '%status%'
  loop
    execute format('alter table public.content_drafts drop constraint %I', c.conname);
  end loop;
end $$;

alter table public.content_drafts
  add constraint content_drafts_status_check
  check (status in ('draft', 'ready', 'pending', 'approved', 'rejected', 'published'));

-- 3. Supabase шинэ багануудыг шууд танина
notify pgrst, 'reload schema';
