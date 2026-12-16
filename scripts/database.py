"""Create independent homework graph, import missing data and export actual DB graph."""
import argparse
import csv
import getpass
import json
import os
import time
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
GRAPH = 'gnutella_homework2'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uri', default=os.getenv('TUGRAPH_BOLT_URI'))
    parser.add_argument('--probe', action='store_true')
    args = parser.parse_args()
    if not args.uri:
        parser.error('Provide --uri or TUGRAPH_BOLT_URI')
    password = os.getenv('TUGRAPH_PASSWORD') or getpass.getpass('TuGraph password: ')
    events = []
    log = ROOT / 'logs' / ('probe.json' if args.probe else 'database.json')
    with GraphDatabase.driver(args.uri, auth=('admin', password), connection_timeout=10) as driver:
        def run(session, stage, cypher, optional=False, **params):
            start = time.perf_counter()
            try:
                rows = [r.data() for r in session.run(cypher, **params)]
                event = dict(time=datetime.now(timezone.utc).isoformat(),stage=stage,cypher=cypher,
                             elapsed_seconds=time.perf_counter()-start, rows=rows)
                if stage.startswith('import_'):
                    event['cypher'] = 'Batch CREATE; sha256=' + hashlib.sha256(cypher.encode()).hexdigest()
                # Avoid logging full graph redundantly or sensitive connection fields.
                if stage.startswith('export_'):
                    event['rows'] = {'count':len(rows), 'preview':rows[:5]}
                events.append(event)
                log.write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf-8')
                print(stage + ': ' + json.dumps(event['rows'],ensure_ascii=False),flush=True)
                return rows
            except Exception as exc:
                if not optional:
                    raise
                events.append(dict(stage=stage,cypher=cypher,error=str(exc).replace(password,'[REDACTED]')))
                log.write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf-8')
                return []
        with driver.session(database='movie_homework',fetch_size=-1) as session:
            baseline = []
            for label, query in [('person','MATCH (n:person) RETURN count(n) AS n'),('movie','MATCH (n:movie) RETURN count(n) AS n'),('produce','MATCH ()-[r:produce]->() RETURN count(r) AS n')]:
                baseline.append(run(session,'homework1_before_'+label,query)[0]['n'])
            assert baseline == [5,8,12]
            graphs = run(session,'graphs','CALL dbms.graph.listGraphs()')
            run(session,'procedures','CALL dbms.procedures()',optional=True)
            for kind in ('CPP','PY'):
                for version in ('v1','v2'):
                    run(session,'plugins_'+kind+'_'+version,
                        "CALL db.plugin.listPlugin('"+kind+"','"+version+"')",optional=True)
            if args.probe:
                return
            if not any(row.get('graph_name') == GRAPH for row in graphs):
                run(session,'create_graph',"CALL dbms.graph.createGraph('gnutella_homework2','SNAP directed Gnutella homework 2',10)")
        with driver.session(database=GRAPH,fetch_size=-1) as session:
            vertex_labels = run(session,'vertex_labels','CALL db.vertexLabels()')
            edge_labels = run(session,'edge_labels','CALL db.edgeLabels()')
            if not any('Host' in row.values() for row in vertex_labels):
                run(session,'create_Host',"CALL db.createVertexLabel('Host','id','id','INT64',false)")
            if not any('CONNECTS' in row.values() for row in edge_labels):
                run(session,'create_CONNECTS',"CALL db.createEdgeLabel('CONNECTS','[[\"Host\",\"Host\"]]')")
            schema = run(session,'schema','CALL dbms.graph.getGraphSchema()')
            models = json.loads(schema[0]['schema'])['schema']
            host = next(x for x in models if x['label']=='Host')
            assert host['primary'] == 'id'
            assert next(x for x in host['properties'] if x['name']=='id')['type']=='INT64'
            with (ROOT/'data/processed/hosts.csv').open(encoding='utf-8') as f:
                nodes = {int(r['id']) for r in csv.DictReader(f)}
            with (ROOT/'data/processed/connects.csv').open(encoding='utf-8') as f:
                edges = {(int(r['source_id']),int(r['target_id'])) for r in csv.DictReader(f)}
            existing = {r['id'] for r in run(session,'export_existing_hosts','MATCH (h:Host) RETURN h.id AS id')}
            assert existing <= nodes
            missing = sorted(nodes-existing)
            for offset in range(0,len(missing),250):
                run(session,f'import_hosts_{offset}', 'CREATE '+','.join('(:Host {id:'+str(n)+'})' for n in missing[offset:offset+250]))
            old_edges = run(session,'export_existing_edges','MATCH (s:Host)-[:CONNECTS]->(t:Host) RETURN s.id AS source,t.id AS target')
            seen = {(r['source'],r['target']) for r in old_edges}
            assert len(seen)==len(old_edges) and seen <= edges
            missing = sorted(edges-seen)
            for offset in range(0,len(missing),50):
                chunk = missing[offset:offset+50]
                match = ','.join(f'(s{i}:Host {{id:{s}}}),(t{i}:Host {{id:{t}}})' for i,(s,t) in enumerate(chunk))
                create = ','.join(f'(s{i})-[:CONNECTS]->(t{i})' for i in range(len(chunk)))
                run(session,f'import_edges_{offset}', 'MATCH '+match+' CREATE '+create)
            count_nodes = run(session,'verify_nodes','MATCH (h:Host) RETURN count(h) AS n')[0]['n']
            count_edges = run(session,'verify_edges','MATCH ()-[r:CONNECTS]->() RETURN count(r) AS n')[0]['n']
            assert (count_nodes,count_edges)==(6301,20777)
            export_nodes=run(session,'export_hosts','MATCH (h:Host) RETURN h.id AS id ORDER BY id')
            export_edges=run(session,'export_edges','MATCH (s:Host)-[:CONNECTS]->(t:Host) RETURN s.id AS source,t.id AS target')
            assert {r['id'] for r in export_nodes}==nodes
            assert len(export_edges)==len(edges) and {(r['source'],r['target']) for r in export_edges}==edges
            (ROOT/'data/processed/db_graph.json').write_text(json.dumps(dict(nodes=[r['id'] for r in export_nodes],edges=[[r['source'],r['target']] for r in export_edges])),encoding='utf-8')
            run(session,'sample_edges','MATCH (s:Host)-[:CONNECTS]->(t:Host) RETURN s.id AS source,t.id AS target LIMIT 10')
            run(session,'out_degree_top10','MATCH (h:Host)-[r:CONNECTS]->() RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10')
            run(session,'in_degree_top10','MATCH ()-[r:CONNECTS]->(h:Host) RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10')
        with driver.session(database='movie_homework',fetch_size=-1) as session:
            final=[]
            for label,query in [('person','MATCH (n:person) RETURN count(n) AS n'),('movie','MATCH (n:movie) RETURN count(n) AS n'),('produce','MATCH ()-[r:produce]->() RETURN count(r) AS n')]:
                final.append(run(session,'homework1_after_'+label,query)[0]['n'])
            assert final == baseline
    print('Import, exact graph export and homework1 preservation checks passed.',flush=True)


if __name__=='__main__':
    main()
