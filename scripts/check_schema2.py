from ai_assistant_shared.db import get_db_connection, get_settings

settings = get_settings()
print('DB path:', settings.knowledge_brain_db_path)

with get_db_connection(settings.knowledge_brain_db_path) as conn:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'documents'").fetchone()
    print('Documents table schema:', row['sql'] if row else 'Not found')
    
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'crawl_checkpoints'").fetchone()
    print('Crawl checkpoints schema:', row['sql'] if row else 'Not found')
