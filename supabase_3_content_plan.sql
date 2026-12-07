-- =====================================================================
-- supabase_3_content_plan.sql
-- Контент төлөвлөгөөг (Excel) самбараас оруулахад хэрэгтэй 4 шинэ багана.
-- Supabase -> SQL Editor дээр бүхлээр нь хуулж тавиад "Run" дарна.
-- Хэдэн удаа ажиллуулсан ч аюулгүй (байгаа зүйлийг дахин үүсгэхгүй).
-- =====================================================================

-- 1. Шинэ баганууд
alter table public.content_drafts
  add column if not exists content_id     text,   -- постын дугаар, ж: TT-20261201-01
  add column if not exists publish_date   date,   -- нийтлэх огноо
  add column if not exists format         text,   -- хэлбэр, ж: Static Post, Carousel
  add column if not exists visual_concept text;   -- зургийн санаа

-- 2. Ижил дугаартай пост давхар орохгүй
create unique index if not exists content_drafts_content_id_key
  on public.content_drafts (content_id);

-- 3. Самбар шинэ пост НЭМЭХ эрхтэй болно (зөвхөн эдгээр баганад)
grant insert (content_id, publish_date, platform, format, title, body, visual_concept, status)
  on public.content_drafts to service_role;

-- 4. Supabase шинэ багануудыг шууд танина
notify pgrst, 'reload schema';
