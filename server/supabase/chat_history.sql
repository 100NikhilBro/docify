begin;

create table if not exists public.user_documents (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    filename text not null,
    parsed_path text not null,
    pdf_hash text not null,
    created_at timestamptz not null default now()
);

create table if not exists public.chat_sessions (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    title text not null,
    filename text,
    created_at timestamptz not null default now(),
    unique (id, user_id)
);

create table if not exists public.chat_messages (
    id uuid primary key default gen_random_uuid(),
    session_id uuid not null,
    user_id text not null,
    role text not null check (role in ('user', 'assistant')),
    content text not null,
    created_at timestamptz not null default now(),
    foreign key (session_id, user_id)
        references public.chat_sessions (id, user_id) on delete cascade
);

create index if not exists chat_sessions_owner_created_idx
    on public.chat_sessions (user_id, created_at desc);

create index if not exists chat_messages_session_owner_created_idx
    on public.chat_messages (session_id, user_id, created_at);

create index if not exists user_documents_owner_filename_idx
    on public.user_documents (user_id, filename);

alter table public.user_documents enable row level security;
alter table public.chat_sessions enable row level security;
alter table public.chat_messages enable row level security;

revoke all on public.user_documents, public.chat_sessions, public.chat_messages from public, anon, authenticated;
grant select, insert, delete on public.user_documents, public.chat_sessions, public.chat_messages to service_role;
grant update (title) on public.chat_sessions to service_role;

commit;
