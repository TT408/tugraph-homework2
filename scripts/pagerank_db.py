"""Execute the live TuGraph native PageRank procedure and retain all scores."""
import argparse
import csv
import getpass
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from neo4j import GraphDatabase

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uri',default=os.getenv('TUGRAPH_BOLT_URI'))
    args=parser.parse_args()
    if not args.uri:
        parser.error('Provide --uri or TUGRAPH_BOLT_URI')
    password=os.getenv('TUGRAPH_PASSWORD') or getpass.getpass('TuGraph password: ')
    folder=ROOT/'results/pagerank'
    executions=[]
    with GraphDatabase.driver(args.uri,auth=('admin',password),connection_timeout=10) as driver:
        with driver.session(database='gnutella_homework2',fetch_size=-1) as session:
            for iterations in (20,100):
                cypher=f'CALL algo.pagerank({iterations}) YIELD node,pr RETURN node.id AS id,pr AS score ORDER BY score DESC'
                start=time.perf_counter()
                rows=[r.data() for r in session.run(cypher)]
                assert len(rows)==6301 and len({r['id'] for r in rows})==6301
                with (folder/f'tugraph_{iterations}.csv').open('w',newline='',encoding='utf-8') as stream:
                    writer=csv.DictWriter(stream,fieldnames=['id','score'])
                    writer.writeheader();writer.writerows(rows)
                executions.append(dict(time=datetime.now(timezone.utc).isoformat(),cypher=cypher,
                                       iterations=iterations,rows=len(rows),score_sum=sum(r['score'] for r in rows),
                                       elapsed_seconds=time.perf_counter()-start,top10=rows[:10]))
                (folder/'execution.json').write_text(json.dumps(executions,indent=2),encoding='utf-8')
                print(json.dumps(executions[-1],indent=2),flush=True)


if __name__=='__main__':
    main()
