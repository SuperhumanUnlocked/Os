import sqlite3, uuid, hashlib
from pathlib import Path
from datetime import datetime

# Import our modules
import sys
sys.path.insert(0, r'D:\ai\Gepetto\CORDIS')
from tools.file_scanner import normalize_text
from tools.header_parser import extract_header, validate_header
from tools.snippet_extractor import extract_snippets
from tools.db_writer import upsert_source

db_path = r'D:\ai\Gepetto\CORDIS\data\cordis.db'
conn = sqlite3.connect(db_path)
conn.execute('PRAGMA foreign_keys = ON;')

# Read Phase2_Detailed_Spec.md
file_path = Path(r'D:\ai\workspace\Phase2_Detailed_Spec.md')
raw = file_path.read_bytes()
text, meta = normalize_text(raw)

# Extract & validate header
hdr, span = extract_header(text)
valid, violations = validate_header(hdr)
assert valid, f'Invalid header: {violations}'

# Prepare data
node_id = hdr['DocID']
file_path_str = str(file_path).replace('\\', '/')
sha_norm = hashlib.sha1(text.encode('utf-8')).hexdigest()
sha_raw = hashlib.sha1(raw).hexdigest()
mtime_utc = datetime.utcnow().isoformat() + 'Z'

# Snippets (not fulltext)
excerpts = extract_snippets(text, 'md')
excerpt = '\n\n'.join(excerpts) if excerpts else None

# Metadata
metadata = {
    'encoding': meta.get('encoding'),
    'bom': meta.get('bom', False),
    'sha1_raw': sha_raw,
    'truncated': False,
    'binary_detected': meta.get('binary', False),
    'normalization_applied': ['crlf_to_lf', 'nfc'],
    'extractor_version': '1.0.0',
    'ingested_at': datetime.utcnow().isoformat() + 'Z'
}

# First upsert
action, details = upsert_source(
    conn,
    node_id=node_id,
    file_path=file_path_str,
    sha1_normalized=sha_norm,
    sha1_raw=sha_raw,
    mtime_utc=mtime_utc,
    excerpt=excerpt,
    full_text=None,
    metadata=metadata
)

print(f'Action #1: {action}')
print(f'Details: {details}')

conn.close()
