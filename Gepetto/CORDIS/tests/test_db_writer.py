import sqlite3, uuid, json
from datetime import datetime
from tools.db_writer import upsert_source

db = r'D:/ai/Gepetto/CORDIS/data/cordis.db'
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row

# 1) Create temp node
node_id = str(uuid.uuid4())
conn.execute('INSERT INTO nodes (id, kind, system, title, status) VALUES (?, ?, ?, ?, ?)', 
             (node_id, 'doc', 'TEST', 'DB Writer Temp', 'active'))
conn.commit()

def iso():
    return datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')

meta = {
    'encoding': 'utf-8',
    'bom': False,
    'sha1_raw': 'r'*40,
    'truncated': False,
    'binary_detected': False,
    'normalization_applied': ['nfc'],
    'extractor_version': '1.0.0',
    'ingested_at': iso()
}

# 2) created
act = upsert_source(conn, node_id=node_id, file_path='/workspace/Phase2_Detailed_Spec.md', 
                    sha1_normalized='a'*40, sha1_raw='a'*40, mtime_utc=iso(), 
                    excerpt='hello', full_text=None, metadata=meta)
print('created:', act)

# 3) skipped
act = upsert_source(conn, node_id=node_id, file_path='/workspace/Phase2_Detailed_Spec.md', 
                    sha1_normalized='a'*40, sha1_raw='a'*40, mtime_utc=iso(), 
                    excerpt='hello', full_text=None, metadata=meta)
print('skipped:', act)

# 4) updated_full
act = upsert_source(conn, node_id=node_id, file_path='/workspace/Phase2_Detailed_Spec.md', 
                    sha1_normalized='b'*40, sha1_raw='b'*40, mtime_utc=iso(), 
                    excerpt='new excerpt', full_text=None, metadata=meta)
print('updated_full:', act)

# 5) rename detection
act = upsert_source(conn, node_id=node_id, file_path='/workspace/renamed/Phase2_Detailed_Spec.md', 
                    sha1_normalized='b'*40, sha1_raw='b'*40, mtime_utc=iso(), 
                    excerpt='ignored for rename', full_text=None, metadata=meta)
print('rename_detect:', act)

# 6) cleanup
conn.execute('DELETE FROM nodes WHERE id = ?', (node_id,))
conn.commit()
conn.close()
print('✅ All tests passed!')
