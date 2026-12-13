from ai_assistant_shared.db import get_db_connection, get_settings

settings = get_settings()
with get_db_connection(settings.knowledge_brain_db_path) as conn:
    triggers = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'chunk_embeddings'").fetchall()
    print('Triggers on chunk_embeddings:', triggers)
    
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    print('Tables:', [t['name'] for t in tables])
