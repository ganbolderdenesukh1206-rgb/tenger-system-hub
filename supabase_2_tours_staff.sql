-- =====================================================================
-- supabase_2_tours_staff.sql
-- Аялал (tours), Ажилтан (staff) хүснэгт + жишээ мэдээлэл.
-- Supabase -> SQL Editor дээр бүхлээр нь хуулж тавиад "Run" дарна.
-- ЗӨВХӨН НЭГ УДАА ажиллуулна (дахин ажиллуулбал жишээ мөрүүд давхардана).
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. tours — аялал
-- ---------------------------------------------------------------------
create table if not exists public.tours (
  id           uuid primary key default gen_random_uuid(),
  name         text not null,
  destination  text not null,
  days         integer not null check (days > 0),
  price        bigint  not null check (price >= 0),        -- төгрөгөөр
  start_date   date,
  seats        integer check (seats >= 0),
  description  text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 2. staff — ажилтан
-- ---------------------------------------------------------------------
create table if not exists public.staff (
  id           uuid primary key default gen_random_uuid(),
  full_name    text not null,
  position     text not null,
  phone        text not null,
  email        text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- Гадны хүнээс хамгаалах
-- Вэбээс орж ирсэн хэн ч (anon, authenticated) хандаж чадахгүй.
-- Зөвхөн самбар (secret түлхүүр = service_role) унших, нэмэх, засах, устгах эрхтэй.
-- ---------------------------------------------------------------------
alter table public.tours enable row level security;
alter table public.staff enable row level security;

revoke all on public.tours from anon, authenticated;
revoke all on public.staff from anon, authenticated;

grant select, insert, update, delete on public.tours to service_role;
grant select, insert, update, delete on public.staff to service_role;


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл: tours (3 мөр)
-- ---------------------------------------------------------------------
insert into public.tours (name, destination, days, price, start_date, seats, description) values
  ('Хөвсгөлийн аялал',    'Хөвсгөл нуур',     5, 1250000, '2027-06-15', 20, 'Нуурын эрэг дээр майханд хоноглож, морь унаж, завиар аялна.'),
  ('Говийн адал явдал',   'Хонгорын элс',     7, 1890000, '2027-07-05', 15, 'Элсэн манхан, тэмээ унах, Баянзагын хад.'),
  ('Тэрэлжийн амралт',    'Горхи-Тэрэлж',     2,  390000, '2027-05-20', 30, 'Гэр буудалд амарч, Мэлхий хад, Арьяабал хийд үзнэ.');


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл: staff (3 мөр)
-- ---------------------------------------------------------------------
insert into public.staff (full_name, position, phone, email) values
  ('Батболд Ганбаатар',  'Аяллын хөтөч',         '99001122', 'batbold@example.com'),
  ('Сарангэрэл Дорж',    'Борлуулалтын менежер', '88003344', 'sarangerel@example.com'),
  ('Тэмүүлэн Бат',       'Жолооч',               '95005566', null);
