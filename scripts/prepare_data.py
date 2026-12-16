"""Download original SNAP data locally; validate and convert without reversing edges."""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import urllib.request
from datetime import datetime, timezone
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://snap.stanford.edu/data/p2p-Gnutella08.txt.gz'


def main():
    raw = ROOT / 'data/raw'
    processed = ROOT / 'data/processed'
    raw.mkdir(parents=True, exist_ok=True)
    processed.mkdir(parents=True, exist_ok=True)
    path = raw / 'p2p-Gnutella08.txt.gz'
    if not path.exists():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL, timeout=60) as response:
            path.write_bytes(response.read())
    text = gzip.decompress(path.read_bytes()).decode('utf-8')
    (raw / 'p2p-Gnutella08.txt').write_text(text, encoding='utf-8')
    edges = []
    comments = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('#'):
            comments.append(line)
            continue
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 2:
            raise ValueError(f'Invalid input line {number}')
        source, target = map(int, fields)
        assert source >= 0 and target >= 0
        edges.append((source, target))
    nodes = sorted({node for edge in edges for node in edge})
    unique = sorted(set(edges))
    assert len(nodes) == 6301 and len(unique) == 20777
    for name, header, rows in [('hosts.csv', ['id'], [(n,) for n in nodes]),
                               ('connects.csv', ['source_id', 'target_id'], unique)]:
        with (processed / name).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)
    incoming = Counter(t for s, t in unique)
    outgoing = Counter(s for s, t in unique)
    stats = dict(source=URL, retrieved_utc=datetime.now(timezone.utc).isoformat(),
                 gzip_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                 nodes=len(nodes), raw_edges=len(edges), unique_directed_edges=len(unique),
                 duplicate_edges_removed=len(edges)-len(unique), self_loops=sum(s == t for s,t in unique),
                 min_id=min(nodes), max_id=max(nodes), mean_in_degree=len(unique)/len(nodes),
                 mean_out_degree=len(unique)/len(nodes), zero_out_degree=sum(outgoing[n] == 0 for n in nodes),
                 zero_in_degree=sum(incoming[n] == 0 for n in nodes), comments=comments,
                 direction='Original directed graph retained; ordered endpoint pairs deduplicated only',
                 redistribution='No explicit redistribution license found on dataset page or index; raw, edge CSV, graph exports and full walk corpus excluded from Git')
    (ROOT / 'results/data_statistics.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
