"""Write uploaded photo urls into the batch's item files, and print the db_write_files writes.

Input: a JSON map {"<photo path as uploaded>": "<asset url or opaque id>"} built from the upload_asset result
(each file's url, e.g. /_blob/<id>; a bare opaque id also works).
Usage: python3 attach_images.py out/seed/assets.json > out/seed/writes.json
The output is a list of {"op": "set", "path": "items/<id>", "file_path": <absolute path>} entries: send it to
db_write_files in chunks of at most 50, skipping any id already in items.
"""
import json
import os
import sys

assets = json.load(open(sys.argv[1]))
manifest = json.load(open('out/seed/manifest.json'))
writes = []
for it in manifest['items']:
    doc = json.load(open(it['item_file']))
    aid = assets.get(it['photo'])
    if aid:
        url = aid if aid.startswith('/') or aid.startswith('http') else '/_blob/' + aid
        doc['image'] = url
        doc['image_id'] = url.rsplit('/', 1)[-1]
    json.dump(doc, open(it['item_file'], 'w'), ensure_ascii=False)
    writes.append({'op': 'set', 'path': f"items/{it['doc_id']}", 'file_path': os.path.abspath(it['item_file'])})
print(json.dumps(writes))
