-- Minimal stand-in for the Supabase-provided objects our migrations reference, so 001-009 can be
-- applied to a plain PostgreSQL 16 + pgvector for verification. NOT shipped to Supabase.
create extension if not exists vector;
create schema if not exists auth;
create schema if not exists storage;
create table if not exists auth.users (id uuid primary key default gen_random_uuid(), email text);
create or replace function auth.uid() returns uuid language sql stable
  as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create table if not exists storage.buckets (
  id text primary key, name text not null, public boolean default false,
  file_size_limit bigint, allowed_mime_types text[]);
