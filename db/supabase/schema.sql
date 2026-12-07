-- AIR 백엔드용 테이블 2개 (스키마 air). Supabase SQL Editor에서 한 번 실행한다.
-- 이미 있는 테이블(watchlists 등)은 건드리지 않는다.

-- 사용자 설정: 알람 시간, 설명 방식, 목소리, 속도, 관심 종목 (JSON 한 덩어리)
create table if not exists air.user_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  data jsonb not null,
  updated_at timestamptz not null default now()
);

-- 이미 전달한 정보 기록 (24시간 안 중복 발송 방지)
create table if not exists air.delivered_items (
  user_id uuid not null references auth.users(id) on delete cascade,
  item_key text not null,
  delivered_at timestamptz not null default now(),
  primary key (user_id, item_key)
);

-- 서버는 secret 키(service_role)로 접속하므로 RLS를 우회한다.
-- 앱이 직접 접근하지 못하도록 RLS는 켜 두고, 정책은 만들지 않는다.
alter table air.user_settings enable row level security;
alter table air.delivered_items enable row level security;

grant usage on schema air to service_role;
grant select, insert, update, delete on air.user_settings, air.delivered_items to service_role;
