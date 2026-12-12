insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('docify-staging-documents', 'docify-staging-documents', false, 50000000, array['application/zip'])
on conflict (id) do nothing;

do $$
begin
    if not exists (
        select 1 from storage.buckets
        where id = 'docify-staging-documents' and not public
    ) then
        raise exception 'Docify requires a private bucket';
    end if;

    if not exists (
        select 1 from pg_publication_tables
        where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'chat_sessions'
    ) then
        alter publication supabase_realtime add table public.chat_sessions;
    end if;

    if not exists (
        select 1 from pg_publication_tables
        where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'chat_messages'
    ) then
        alter publication supabase_realtime add table public.chat_messages;
    end if;
end
$$;
