from ai_assistant_shared.db import get_db_connection, get_settings

settings = get_settings()
with get_db_connection(settings.knowledge_brain_db_path) as conn:
    # Check current schema
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'chunk_embeddings'").fetchone()
    print('Current schema:', row['sql'] if row else 'Not found')
    
    # Drop and recreate with nullable embedding
    conn.execute('DROP TABLE IF EXISTS chunk_embeddings')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS chunk_embeddings (
            chunk_id TEXT PRIMARY KEY,
            embedding BLOB
        )
    ''')
    print('Table recreated with nullable embedding')
    
    # Verify
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'chunk_embeddings'").fetchone()
    print('New schema:', row['sql'] if row else 'Not found')
