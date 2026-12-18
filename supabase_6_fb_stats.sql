-- =====================================================================
-- supabase_6_fb_stats.sql
-- Facebook хуудасны статистик хадгалах 2 хүснэгт.
-- Supabase -> SQL Editor дээр бүхлээр нь хуулж тавиад "Run" дарна.
-- Хэдэн удаа ажиллуулсан ч аюулгүй (байгаа хүснэгтийг дахин үүсгэхгүй, өгөгдөл устгахгүй).
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. fb_page_stats — хуудасны дагагчдын тоо (авсан цаг бүрээр нэг мөр)
-- ---------------------------------------------------------------------
create table if not exists public.fb_page_stats (
  id               uuid primary key default gen_random_uuid(),
  followers_count  integer not null,                     -- дагагчдын тоо
  captured_at      timestamptz not null default now()    -- хэзээ авсан
);


-- ---------------------------------------------------------------------
-- 2. fb_post_stats — пост бүрийн үзүүлэлт (авсан цаг бүрээр нэг мөр)
-- ---------------------------------------------------------------------
create table if not exists public.fb_post_stats (
  id             uuid primary key default gen_random_uuid(),
  post_id        text not null,                          -- Facebook-ийн постын дугаар
  message        text,                                   -- постын текст
  created_time   timestamptz,                            -- пост нийтлэгдсэн цаг
  permalink_url  text,                                   -- пост руу орох линк
  reactions      integer not null default 0,             -- like, love гэх мэт
  comments       integer not null default 0,             -- сэтгэгдэл
  shares         integer not null default 0,             -- хуваалцсан тоо
  captured_at    timestamptz not null default now()      -- хэзээ авсан
);


-- ---------------------------------------------------------------------
-- Гадны хүнээс хамгаалах (supabase.sql-тэй ижил)
-- RLS асаалттай, зөвшөөрөл (policy) байхгүй тул вэбээс нэвтэрсэн
-- хэн ч (anon, authenticated) эдгээр хүснэгтийг уншиж, бичиж чадахгүй.
-- Зөвхөн Supabase самбар болон service_role түлхүүр хандана.
-- ---------------------------------------------------------------------
alter table public.fb_page_stats enable row level security;
alter table public.fb_post_stats enable row level security;

revoke all on public.fb_page_stats from anon, authenticated;
revoke all on public.fb_post_stats from anon, authenticated;

-- service_role (n8n, самбар): унших болон шинэ мөр нэмэх эрх. Засах, устгах эрхгүй.
grant select, insert on public.fb_page_stats to service_role;
grant select, insert on public.fb_post_stats to service_role;


-- Supabase шинэ хүснэгтүүдийг шууд танина
notify pgrst, 'reload schema';
