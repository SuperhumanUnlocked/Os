import sqlite3, uuid

db = r'D:\ai\Gepetto\CORDIS\data\cordis.db'

conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row
conn.execute('PRAGMA foreign_keys = ON;')

# test node
node_id = str(uuid.uuid4())
conn.execute('INSERT INTO nodes (id, kind, system, title, status) VALUES (?, ?, ?, ?, ?)', 
             (node_id, 'doc', 'TEST', 'Trigger Test', 'active'))
conn.commit()

# INSERT test
conn.execute('BEGIN IMMEDIATE')
conn.execute('''INSERT INTO sources (id,node_id,file_path,sha1,mtime_utc,excerpt,full_text,metadata_json)
           VALUES (?,?,?,?,?,?,?,?)''',
  (str(uuid.uuid4()), node_id, '/test/trigger.md', 'a'*40, '2025-01-01T00:00:00Z', 'test excerpt', None, '{}'))
sdoc = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
conn.commit()

cnt = conn.execute('SELECT COUNT(*) FROM fts_docs WHERE rowid = ?', (sdoc,)).fetchone()[0]
assert cnt == 1, f'FTS INSERT failed: expected 1, got {cnt}'

# UPDATE test
conn.execute('BEGIN IMMEDIATE')
conn.execute('UPDATE sources SET excerpt=? WHERE sdoc=?', ('updated excerpt', sdoc))
conn.commit()

row = conn.execute('SELECT excerpt FROM fts_docs WHERE rowid=?', (sdoc,)).fetchone()
assert row and row[0] == 'updated excerpt', f'FTS UPDATE failed: got {row}'

# DELETE test
conn.execute('BEGIN IMMEDIATE')
conn.execute('DELETE FROM sources WHERE sdoc=?', (sdoc,))
conn.commit()

cnt = conn.execute('SELECT COUNT(*) FROM fts_docs WHERE rowid = ?', (sdoc,)).fetchone()[0]
assert cnt == 0, f'FTS DELETE failed: expected 0, got {cnt}'

# cleanup
conn.execute('DELETE FROM nodes WHERE id=?', (node_id,))
conn.commit()
conn.close()
print('✅ Trigger validation: PASSED')
