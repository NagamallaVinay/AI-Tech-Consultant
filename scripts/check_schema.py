from ai_assistant_shared.db import get_db_connection, get_settings

settings = get_settings()
with get_db_connection(settings.knowledge_brain_db_path) as conn:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'chunk_embeddings'").fetchone()
    print('chunk_embeddings schema:', row['sql'] if row else 'Not found')
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'crawl_checkpoints'").fetchone()
    print('crawl_checkpoints schema:', row['sql'] if row else 'Not found')
