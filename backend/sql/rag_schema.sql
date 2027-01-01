-- Called It RAG schema foundation.
-- Creates no seed knowledge.

-- Do not relocate an existing vector extension implicitly. The rest of this
-- script expects the Supabase-standard "extensions" schema.
DO $$
DECLARE
    installed_schema name;
BEGIN
    SELECT n.nspname
      INTO installed_schema
      FROM pg_catalog.pg_extension AS e
      JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace
     WHERE e.extname = 'vector';

    IF installed_schema IS NOT NULL AND installed_schema <> 'extensions' THEN
        RAISE EXCEPTION
            'The vector extension is already installed in schema "%". Review its use and adapt this script before proceeding.',
            installed_schema;
    END IF;
END;
$$;

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

GRANT USAGE ON SCHEMA extensions TO service_role;

CREATE TABLE IF NOT EXISTS public.knowledge_sources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_title TEXT NOT NULL
        CONSTRAINT knowledge_sources_title_not_blank
        CHECK (source_title ~ '[^[:space:]]'),
    source_url TEXT NOT NULL
        CONSTRAINT knowledge_sources_url_format
        CHECK (source_url ~* '^https?://[^[:space:]]+$'),
    source_type TEXT NOT NULL
        CONSTRAINT knowledge_sources_type_format
        CHECK (source_type ~ '^[a-z][a-z0-9_-]{0,63}$'),
    description TEXT
        CONSTRAINT knowledge_sources_description_not_blank
        CHECK (description IS NULL OR description ~ '[^[:space:]]'),
    -- SHA-256 in lowercase hexadecimal; NULL until content is ingested.
    content_hash TEXT
        CONSTRAINT knowledge_sources_hash_format
        CHECK (content_hash IS NULL OR content_hash ~ '^[0-9a-f]{64}$'),
    ingestion_status TEXT NOT NULL DEFAULT 'pending'
        CONSTRAINT knowledge_sources_status_allowed
        CHECK (ingestion_status IN ('pending', 'ingesting', 'complete', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT pg_catalog.now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT knowledge_sources_url_unique UNIQUE (source_url),
    CONSTRAINT knowledge_sources_complete_has_hash
        CHECK (ingestion_status <> 'complete' OR content_hash IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS public.knowledge_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID NOT NULL
        REFERENCES public.knowledge_sources (id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL
        CONSTRAINT knowledge_chunks_index_nonnegative CHECK (chunk_index >= 0),
    chunk_text TEXT NOT NULL
        CONSTRAINT knowledge_chunks_text_not_blank
        CHECK (chunk_text ~ '[^[:space:]]'),
    -- Optional filters use top-level string keys: "game" and "topic".
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
        CONSTRAINT knowledge_chunks_metadata_object
        CHECK (pg_catalog.jsonb_typeof(metadata) = 'object'),
    embedding_model TEXT NOT NULL DEFAULT 'gemini-embedding-001'
        CONSTRAINT knowledge_chunks_embedding_model_fixed
        CHECK (embedding_model = 'gemini-embedding-001'),
    embedding extensions.vector(768) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT pg_catalog.now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT knowledge_chunks_source_index_unique UNIQUE (source_id, chunk_index),
    CONSTRAINT knowledge_chunks_game_metadata_string CHECK (
        NOT (metadata ? 'game')
        OR (
            pg_catalog.jsonb_typeof(metadata -> 'game') = 'string'
            AND pg_catalog.btrim(metadata ->> 'game') <> ''
        )
    ),
    CONSTRAINT knowledge_chunks_topic_metadata_string CHECK (
        NOT (metadata ? 'topic')
        OR (
            pg_catalog.jsonb_typeof(metadata -> 'topic') = 'string'
            AND pg_catalog.btrim(metadata ->> 'topic') <> ''
        )
    )
);

CREATE INDEX IF NOT EXISTS knowledge_sources_status_idx
    ON public.knowledge_sources (ingestion_status);

CREATE INDEX IF NOT EXISTS knowledge_chunks_game_idx
    ON public.knowledge_chunks ((pg_catalog.lower(metadata ->> 'game')))
    WHERE metadata ? 'game';

CREATE INDEX IF NOT EXISTS knowledge_chunks_topic_idx
    ON public.knowledge_chunks ((pg_catalog.lower(metadata ->> 'topic')))
    WHERE metadata ? 'topic';

-- HNSW is available in supported pgvector versions. Keep exact search available
-- on older versions rather than failing the entire schema installation.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM pg_catalog.pg_opclass AS opc
          JOIN pg_catalog.pg_am AS am ON am.oid = opc.opcmethod
          JOIN pg_catalog.pg_namespace AS ns ON ns.oid = opc.opcnamespace
         WHERE am.amname = 'hnsw'
           AND opc.opcname = 'vector_cosine_ops'
           AND ns.nspname = 'extensions'
    ) THEN
        EXECUTE '
            CREATE INDEX IF NOT EXISTS knowledge_chunks_embedding_hnsw_idx
            ON public.knowledge_chunks
            USING hnsw (embedding extensions.vector_cosine_ops)
        ';
    ELSE
        RAISE NOTICE
            'Skipping the HNSW index: this vector extension does not expose HNSW cosine operators. Exact vector search remains available.';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.touch_knowledge_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
    NEW.updated_at := pg_catalog.now();
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.touch_knowledge_updated_at()
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.touch_knowledge_updated_at() TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_trigger
         WHERE tgname = 'knowledge_sources_touch_updated_at'
           AND tgrelid = 'public.knowledge_sources'::regclass
           AND NOT tgisinternal
    ) THEN
        EXECUTE '
            CREATE TRIGGER knowledge_sources_touch_updated_at
            BEFORE UPDATE ON public.knowledge_sources
            FOR EACH ROW EXECUTE FUNCTION public.touch_knowledge_updated_at()
        ';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_trigger
         WHERE tgname = 'knowledge_chunks_touch_updated_at'
           AND tgrelid = 'public.knowledge_chunks'::regclass
           AND NOT tgisinternal
    ) THEN
        EXECUTE '
            CREATE TRIGGER knowledge_chunks_touch_updated_at
            BEFORE UPDATE ON public.knowledge_chunks
            FOR EACH ROW EXECUTE FUNCTION public.touch_knowledge_updated_at()
        ';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.match_knowledge_chunks(
    p_query_embedding extensions.vector(768),
    p_match_count INTEGER DEFAULT 5,
    p_min_similarity DOUBLE PRECISION DEFAULT 0.0,
    p_game TEXT DEFAULT NULL,
    p_topic TEXT DEFAULT NULL
)
RETURNS TABLE (
    chunk_id UUID,
    source_id UUID,
    chunk_text TEXT,
    source_title TEXT,
    source_url TEXT,
    source_type TEXT,
    source_description TEXT,
    metadata JSONB,
    similarity DOUBLE PRECISION
)
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = pg_catalog, extensions, public
AS $$
BEGIN
    IF p_query_embedding IS NULL THEN
        RAISE EXCEPTION 'A query embedding is required.'
            USING ERRCODE = '22023';
    END IF;

    IF p_match_count IS NULL OR p_match_count NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'p_match_count must be between 1 and 100.'
            USING ERRCODE = '22023';
    END IF;

    IF p_min_similarity IS NULL
       OR p_min_similarity < -1.0
       OR p_min_similarity > 1.0 THEN
        RAISE EXCEPTION 'p_min_similarity must be between -1 and 1.'
            USING ERRCODE = '22023';
    END IF;

    RETURN QUERY
    SELECT
        kc.id,
        kc.source_id,
        kc.chunk_text,
        ks.source_title,
        ks.source_url,
        ks.source_type,
        ks.description,
        kc.metadata,
        (
            1.0::DOUBLE PRECISION
            - (kc.embedding OPERATOR(extensions.<=>) p_query_embedding)
        )::DOUBLE PRECISION
    FROM public.knowledge_chunks AS kc
    JOIN public.knowledge_sources AS ks ON ks.id = kc.source_id
    WHERE ks.ingestion_status = 'complete'
      AND (
          NULLIF(pg_catalog.btrim(p_game), '') IS NULL
          OR pg_catalog.lower(kc.metadata ->> 'game')
             = pg_catalog.lower(pg_catalog.btrim(p_game))
      )
      AND (
          NULLIF(pg_catalog.btrim(p_topic), '') IS NULL
          OR pg_catalog.lower(kc.metadata ->> 'topic')
             = pg_catalog.lower(pg_catalog.btrim(p_topic))
      )
      AND (
          1.0::DOUBLE PRECISION
          - (kc.embedding OPERATOR(extensions.<=>) p_query_embedding)
      ) >= p_min_similarity
    ORDER BY kc.embedding OPERATOR(extensions.<=>) p_query_embedding
    LIMIT p_match_count;
END;
$$;

REVOKE ALL ON FUNCTION public.match_knowledge_chunks(
    extensions.vector, INTEGER, DOUBLE PRECISION, TEXT, TEXT
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.match_knowledge_chunks(
    extensions.vector, INTEGER, DOUBLE PRECISION, TEXT, TEXT
) TO service_role;

ALTER TABLE public.knowledge_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.knowledge_chunks ENABLE ROW LEVEL SECURITY;

-- Explicit service_role policies. Other client roles receive no table grants.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'knowledge_sources'
           AND policyname = 'knowledge_sources_service_role_all'
    ) THEN
        EXECUTE '
            CREATE POLICY knowledge_sources_service_role_all
            ON public.knowledge_sources
            FOR ALL TO service_role
            USING (true) WITH CHECK (true)
        ';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'knowledge_chunks'
           AND policyname = 'knowledge_chunks_service_role_all'
    ) THEN
        EXECUTE '
            CREATE POLICY knowledge_chunks_service_role_all
            ON public.knowledge_chunks
            FOR ALL TO service_role
            USING (true) WITH CHECK (true)
        ';
    END IF;
END;
$$;

REVOKE ALL PRIVILEGES ON TABLE
    public.knowledge_sources,
    public.knowledge_chunks
FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.knowledge_sources,
    public.knowledge_chunks
TO service_role;

COMMENT ON COLUMN public.knowledge_chunks.metadata IS
    'Optional top-level string keys game and topic are used for exact case-insensitive RPC filters.';

NOTIFY pgrst, 'reload schema';
