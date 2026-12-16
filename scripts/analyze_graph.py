"""Analyze actual TuGraph export; native PageRank audit and Python Node2Vec."""
import csv
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import time
import zlib
import numpy as np
import networkx as nx
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.sparse import csr_matrix
from scipy.stats import spearmanr
from sklearn.decomposition import PCA
from gensim.models import Word2Vec
from gensim.models.callbacks import CallbackAny2Vec

ROOT=Path(__file__).resolve().parents[1]
SEED=42


def stable_hash(text):
    return zlib.crc32(text.encode('utf-8'))


def write_csv(path,header,rows):
    with path.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(header);writer.writerows(rows)


class EpochLog(CallbackAny2Vec):
    def __init__(self):
        self.epoch=0
        self.previous=0
        self.records=[]
    def on_epoch_end(self,model):
        loss=float(model.get_latest_training_loss())
        self.epoch+=1
        event=dict(epoch=self.epoch,cumulative_loss=loss,epoch_loss=loss-self.previous)
        self.previous=loss
        self.records.append(event)
        (ROOT/'results/node2vec/training_epochs.json').write_text(json.dumps(self.records,indent=2),encoding='utf-8')
        print('TRAIN '+json.dumps(event),flush=True)


def main():
    assert os.environ.get('PYTHONHASHSEED')=='42', 'Set PYTHONHASHSEED=42 before launching'
    logging.basicConfig(filename=ROOT/'logs/node2vec_training.log',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    random.seed(SEED);np.random.seed(SEED)
    exported=ROOT/'data/processed/db_graph.json'
    raw=json.loads(exported.read_text(encoding='utf-8'))
    nodes=sorted(raw['nodes']);edges=sorted(map(tuple,raw['edges']))
    graph=nx.DiGraph();graph.add_nodes_from(nodes);graph.add_edges_from(edges)
    assert len(nodes)==6301 and len(edges)==20777 and graph.number_of_edges()==20777
    indegree=dict(graph.in_degree());outdegree=dict(graph.out_degree())
    write_csv(ROOT/'results/degrees.csv',['id','in_degree','out_degree'],[(n,indegree[n],outdegree[n]) for n in nodes])
    topology=dict(weak_components=nx.number_weakly_connected_components(graph),
                  strong_components=nx.number_strongly_connected_components(graph),
                  largest_wcc=max(map(len,nx.weakly_connected_components(graph))),
                  largest_scc=max(map(len,nx.strongly_connected_components(graph))))
    # Audit native output without relabeling a Python computation as the native result.
    with (ROOT/'results/pagerank/tugraph_100.csv').open() as f:
        native={int(r['id']):float(r['score']) for r in csv.DictReader(f)}
    with (ROOT/'results/pagerank/tugraph_20.csv').open() as f:
        native20={int(r['id']):float(r['score']) for r in csv.DictReader(f)}
    n=len(nodes);index={node:i for i,node in enumerate(nodes)}
    matrix=csr_matrix(([1/outdegree[s] for s,t in edges],([index[t] for s,t in edges],[index[s] for s,t in edges])),shape=(n,n))
    leakage=np.full(n,1/n)
    for _ in range(100):
        leakage=0.15/n+0.85*(matrix@leakage)
    canonical=nx.pagerank(graph,alpha=0.85,max_iter=1000,tol=1e-12)
    native_values=np.array([native[node] for node in nodes])
    audit=dict(topology=topology,native_iterations=100,native_score_sum=float(native_values.sum()),
               python_no_dangling_redistribution_max_error=float(np.max(np.abs(leakage-native_values))),
               native_20_to_100_L1=float(sum(abs(native[n]-native20[n]) for n in nodes)),
               canonical_python_score_sum=sum(canonical.values()),
               canonical_vs_normalized_native_max_error=max(abs(canonical[node]-native[node]/native_values.sum()) for node in nodes),
               native_rank_vs_indegree_spearman=float(spearmanr(native_values,[indegree[node] for node in nodes]).statistic))
    (ROOT/'results/pagerank/audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    top=sorted(nodes,key=lambda node:(-native[node],node))[:10]
    write_csv(ROOT/'results/pagerank/top10.csv',['rank','id','native_score','in_degree','out_degree'],[(i+1,node,native[node],indegree[node],outdegree[node]) for i,node in enumerate(top)])
    write_csv(ROOT/'results/pagerank/python_canonical_comparison.csv',['id','canonical_score'],[(node,canonical[node]) for node in nodes])
    plt.figure(figsize=(10,5));plt.bar([str(node) for node in top],[native[node] for node in top],color='#276fbf')
    plt.xlabel('Host ID');plt.ylabel('Native TuGraph PageRank (raw score)');plt.title('TuGraph PageRank Top 10 | 100 iterations');plt.tight_layout();plt.savefig(ROOT/'figures/pagerank_top10.png',dpi=180);plt.close()
    # Preserve original directed DB; Node2Vec alone uses a documented undirected projection.
    undirected=graph.to_undirected()
    adjacency={node:sorted(undirected.neighbors(node)) for node in nodes}
    neighbors={node:set(adjacency[node]) for node in nodes}
    params=dict(seed=SEED,p=1.0,q=0.5,walks_per_node=10,walk_length=40,dimensions=32,window=5,
                epochs=5,workers=1,sg=1,negative=5,min_count=1,sample=0.001,
                alpha=0.025,min_alpha=0.0001,ns_exponent=0.75,hs=0,shrink_windows=True,
                pythonhashseed=os.environ['PYTHONHASHSEED'],sorted_vocab=1,
                graph_source='TuGraph exported nodes and directed edges, exact equality verified against SNAP',
                projection='Undirected simple projection for Node2Vec only',
                directed_edges=len(edges),undirected_edges=undirected.number_of_edges(),
                db_export_sha256=hashlib.sha256(exported.read_bytes()).hexdigest())
    folder=ROOT/'results/node2vec'
    (folder/'parameters.json').write_text(json.dumps(params,indent=2),encoding='utf-8')
    rng=random.Random(SEED);walks=[];progress=[]
    start=time.perf_counter()
    for epoch in range(params['walks_per_node']):
        order=nodes.copy();rng.shuffle(order)
        for source in order:
            walk=[source]
            while len(walk)<params['walk_length']:
                current=walk[-1];candidates=adjacency[current]
                if not candidates:
                    break
                if len(walk)==1:
                    nxt=rng.choice(candidates)
                else:
                    previous=walk[-2]
                    weights=[1/params['p'] if x==previous else (1.0 if x in neighbors[previous] else 1/params['q']) for x in candidates]
                    nxt=rng.choices(candidates,weights=weights,k=1)[0]
                walk.append(nxt)
            # Validate every sampled transition against the actual DB-derived projection.
            assert all(b in neighbors[a] for a,b in zip(walk,walk[1:]))
            walks.append(list(map(str,walk)))
        event=dict(round=epoch+1,walks=len(walks),elapsed_seconds=time.perf_counter()-start)
        progress.append(event);print('WALKS '+json.dumps(event),flush=True)
        (folder/'sampling_progress.json').write_text(json.dumps(progress,indent=2),encoding='utf-8')
    with (folder/'walks.txt').open('w',encoding='utf-8') as f:
        for walk in walks:
            f.write(' '.join(walk)+'\n')
    (folder/'walk_samples.json').write_text(json.dumps(walks[:5],indent=2),encoding='utf-8')
    callback=EpochLog()
    model=Word2Vec(vector_size=32,window=5,min_count=1,workers=1,sg=1,negative=5,seed=SEED,
                   hashfxn=stable_hash,sample=0.001,alpha=0.025,min_alpha=0.0001,ns_exponent=0.75,hs=0,sorted_vocab=1,shrink_windows=True)
    model.build_vocab(walks)
    model.train(walks,total_examples=len(walks),epochs=5,compute_loss=True,callbacks=[callback])
    model.save(str(folder/'node2vec.model'))
    vectors=np.array([model.wv[str(node)] for node in nodes])
    assert vectors.shape==(6301,32) and np.isfinite(vectors).all()
    write_csv(folder/'embeddings.csv',['id']+[f'd{i}' for i in range(32)],[(node,*vectors[i]) for i,node in enumerate(nodes)])
    np.save(folder/'embeddings.npy',vectors)
    pca=PCA(n_components=2,svd_solver='full');coords=pca.fit_transform(vectors)
    write_csv(folder/'pca_coordinates.csv',['id','pc1','pc2','pagerank','degree'],[(node,*coords[i],native[node],undirected.degree(node)) for i,node in enumerate(nodes)])
    plt.figure(figsize=(10,7));points=plt.scatter(coords[:,0],coords[:,1],s=7,c=np.log10(native_values),cmap='viridis',alpha=0.65)
    plt.colorbar(points,label='log10(native PageRank)');plt.xlabel('PC1');plt.ylabel('PC2');plt.title('Node2Vec on undirected TuGraph export | PCA');plt.tight_layout();plt.savefig(ROOT/'figures/node2vec_pca.png',dpi=180);plt.close()
    similarities=[]
    for target in (top[0],0,5831):
        for other,cosine in model.wv.most_similar(str(target),topn=5):
            similarities.append(dict(query_id=target,similar_id=int(other),cosine=float(cosine),
                                     adjacent_in_projection=undirected.has_edge(target,int(other))))
    write_csv(folder/'similar_nodes.csv',list(similarities[0]),[list(row.values()) for row in similarities])
    local_nodes=sorted({top[0]}|neighbors[top[0]])[:45]
    local=graph.subgraph(local_nodes)
    plt.figure(figsize=(12,9));pos=nx.spring_layout(local,seed=SEED)
    nx.draw_networkx(local,pos,node_size=220,font_size=7,node_color=[native[node] for node in local],cmap='viridis',arrows=True,width=0.5,arrowsize=8)
    plt.title('Local directed graph from TuGraph export (up to 45 nodes)');plt.axis('off');plt.tight_layout();plt.savefig(ROOT/'figures/local_directed_graph.png',dpi=180);plt.close()
    summary=dict(walks=len(walks),tokens=sum(map(len,walks)),embedding_shape=list(vectors.shape),
                 pca_variance_ratio=pca.explained_variance_ratio_.tolist(),
                 sampling_seconds=progress[-1]['elapsed_seconds'],total_seconds=time.perf_counter()-start,
                 pearson_pc1_log_degree=float(np.corrcoef(coords[:,0],np.log1p([undirected.degree(node) for node in nodes]))[0,1]),
                 pearson_pc2_log_degree=float(np.corrcoef(coords[:,1],np.log1p([undirected.degree(node) for node in nodes]))[0,1]))
    (folder/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print('PAGERANK_AUDIT '+json.dumps(audit),flush=True)
    print('NODE2VEC_SUMMARY '+json.dumps(summary),flush=True)
    print('SIMILARITIES '+json.dumps(similarities),flush=True)


if __name__=='__main__':
    main()
