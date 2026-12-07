-- =====================================================================
-- supabase.sql
-- Supabase -> SQL Editor дээр бүхлээр нь хуулж тавиад "Run" дарна.
-- АНХААР: доорх [таны и-мэйл], [нууц үг] хоёрыг өөрийнхөөрөө солиорой.
-- =====================================================================

-- Нууц үгийг нууцлах хэрэгсэл (Supabase-д ихэвчлэн аль хэдийн асаалттай байдаг)
create extension if not exists pgcrypto with schema extensions;


-- ---------------------------------------------------------------------
-- 1. content_drafts — ноорог пост
-- ---------------------------------------------------------------------
create table if not exists public.content_drafts (
  id          uuid primary key default gen_random_uuid(),
  title       text not null,
  body        text not null,
  platform    text,                                   -- Facebook, Instagram гэх мэт
  status      text not null default 'draft',          -- draft / ready / published
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 2. bookings — захиалга
-- ---------------------------------------------------------------------
create table if not exists public.bookings (
  id             uuid primary key default gen_random_uuid(),
  customer_name  text not null,
  phone          text not null,
  email          text,
  service        text not null,
  booking_time   timestamptz not null,
  status         text not null default 'pending',     -- pending / confirmed / cancelled
  note           text,
  created_at     timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 3. users — самбарт нэвтрэх хүмүүс
-- ---------------------------------------------------------------------
create table if not exists public.users (
  id             uuid primary key default gen_random_uuid(),
  email          text not null unique,
  password_hash  text not null,                       -- нууц үг биш, зөвхөн нууцалсан хувилбар
  created_at     timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- Гадны хүнээс хамгаалах
-- RLS асаахад, зөвшөөрөл (policy) байхгүй тул вэбээс нэвтэрсэн
-- хэн ч (anon, authenticated) эдгээр хүснэгтийг уншиж, бичиж чадахгүй.
-- Зөвхөн Supabase самбар болон service_role түлхүүр хандана.
-- ---------------------------------------------------------------------
alter table public.content_drafts enable row level security;
alter table public.bookings       enable row level security;
alter table public.users          enable row level security;

revoke all on public.content_drafts from anon, authenticated;
revoke all on public.bookings       from anon, authenticated;
revoke all on public.users          from anon, authenticated;

-- Самбар (secret түлхүүр = service_role) зөвхөн унших эрхтэй
grant select on public.users          to service_role;
grant select on public.content_drafts to service_role;
grant select on public.bookings       to service_role;

-- «Батлах» / «Татгалзах» товч: зөвхөн төлөв, шинэчилсэн огноог өөрчилнө
grant update (status, updated_at) on public.content_drafts to service_role;


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл: content_drafts (3 мөр)
-- ---------------------------------------------------------------------
insert into public.content_drafts (title, body, platform, status) values
  ('Шинэ жилийн урамшуулал',  'Арванхоёрдугаар сарын 20-ноос бүх үйлчилгээнд 20% хөнгөлөлт!', 'Facebook',  'draft'),
  ('Хэрэглэгчийн сэтгэгдэл',  'Манай үйлчлүүлэгч Сараа: "Маш хурдан, чанартай үйлчилгээ байлаа."', 'Instagram', 'ready'),
  ('Ажлын цагийн өөрчлөлт',   'Баярын өдрүүдэд 10:00–16:00 цагийн хооронд ажиллана.',           'Facebook',  'published');


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл: bookings (3 мөр)
-- ---------------------------------------------------------------------
insert into public.bookings (customer_name, phone, email, service, booking_time, status, note) values
  ('Бат-Эрдэнэ', '99112233', 'bat@example.com',    'Зөвлөгөө',     '2026-12-10 10:00:00+08', 'confirmed', null),
  ('Оюунчимэг',  '88445566', 'oyuna@example.com',  'Сургалт',      '2026-12-12 14:30:00+08', 'pending',   'Үдээс хойш тохиромжтой'),
  ('Ганзориг',   '95778899', null,                 'Үзлэг',        '2026-12-15 09:00:00+08', 'cancelled', 'Өөр өдөр шилжүүлэх');


-- ---------------------------------------------------------------------
-- users: таныг нэмэх (нууц үг bcrypt-ээр нууцлагдаж хадгалагдана)
-- ---------------------------------------------------------------------
insert into public.users (email, password_hash) values
  ('[таны и-мэйл]', extensions.crypt('[нууц үг]', extensions.gen_salt('bf')));
-- АНХААР: и-мэйлийг жижиг үсгээр бичнэ. Ажиллуулсны дараа нууц үгээ энэ файлаас устгаж, [нууц үг] болгож хадгална.
