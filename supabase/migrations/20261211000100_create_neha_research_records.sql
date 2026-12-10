-- Dedicated research history. Never mix these records with neha_memories.
-- The backend uses the Supabase service-role key; it must never be sent to mobile.
create table if not exists public.neha_research_records (
    id uuid primary key,
    user_id uuid not null,
    question text not null check (char_length(question) between 1 and 4000),
    mode text not null check (mode in ('quick', 'deep', 'current', 'official_sources', 'user_url')),
    status text not null check (status in ('completed', 'partial', 'failed')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    payload jsonb not null default '{}'::jsonb
        check (jsonb_typeof(payload) = 'object'),
    report_json jsonb
        check (report_json is null or jsonb_typeof(report_json) = 'object'),
    report_markdown text
        check (report_markdown is null or char_length(report_markdown) <= 100000)
);

create index if not exists neha_research_records_user_created_idx
    on public.neha_research_records (user_id, created_at desc);

create index if not exists neha_research_records_user_id_id_idx
    on public.neha_research_records (user_id, id);

alter table public.neha_research_records enable row level security;

-- No direct client access: local owner sessions are verified by Neha's backend,
-- not by Supabase Auth JWTs. The trusted backend service-role key bypasses RLS.
revoke all on table public.neha_research_records from anon, authenticated;
grant select, insert, update, delete on table public.neha_research_records to service_role;

comment on table public.neha_research_records is
    'Owner-scoped research history and reports; separate from personal memory. Backend service-role access only.';
comment on column public.neha_research_records.payload is
    'Bounded research source metadata, evidence passages, claims, assessments, and limitations; not chat history or personal memories.';
