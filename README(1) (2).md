# 专业综合实践作业2：Gnutella 网络图查询与图算法

## 一、数据集介绍

本次实验选择的是 Stanford SNAP 发布的 [p2p-Gnutella08](https://snap.stanford.edu/data/p2p-Gnutella08.html) 数据集，记录了 2002 年 8 月 8 日 Gnutella 点对点文件共享网络中主机之间的连接关系。图中的节点表示主机，有向边表示主机间的连接。

该数据集包含 20,777 条连接记录，满足本次作业对公开数据集规模的要求。由于不同主机的连接情况存在差异，可以利用图算法进一步分析哪些节点在网络中比较重要，以及哪些节点具有相近的连接结构。本次实验选择 PageRank 和 Node2Vec 两种算法，后者用于学习节点的向量表示。

原始数据：[p2p-Gnutella08.txt.gz](https://snap.stanford.edu/data/p2p-Gnutella08.txt.gz)

### 1. 数据处理

原始文件每行记录一条边的起点和终点，没有单独的节点表。去掉注释和空行后，提取所有端点并去重，分别生成节点表 `hosts.csv`（字段为 `id`）和边表 `connects.csv`（字段为 `source_id,target_id`）。在处理过程中保留边的方向，不额外添加反向边。

| 统计指标 | 结果 |
|---|---:|
| 节点数 | 6,301 |
| 有向边数 | 20,777 |
| 重复边数 / 自环数 | 0 / 0 |
| 平均入度 / 平均出度 | 3.30 / 3.30 |
| 零入度节点数 | 80 |
| 零出度节点数 | 3,836 |
| 弱连通分量数 | 2 |
| 强连通分量数 | 4,234 |
| 最大弱连通分量节点数 | 6,299 |
| 最大强连通分量节点数 | 2,068 |

从统计结果看，Gnutella 网络整体比较稀疏。若忽略边的方向，约 99.97% 的节点都位于同一个连通分量中；而最大强连通分量只包含约 32.8% 的节点，说明边的方向对网络中节点之间的可达性有较大影响。此外，零出度节点占比约为 60.9%，这一特点在后面的 PageRank 计算和 Node2Vec 随机游走中都需要考虑。

数据处理代码：[prepare_data.py](scripts/prepare_data.py)；完整统计结果：[data_statistics.json](results/data_statistics.json)。

## 二、TuGraph 建模与数据导入

实验沿用作业1中部署在阿里云上的 TuGraph 社区版，在 Windows 下使用 Python 3.10.4 连接数据库，并新建独立图项目 `gnutella_homework2`。

### 1. 图模型设计

根据数据结构建立顶点标签 `Host` 和边标签 `CONNECTS`：

| 类型 | 标签 | 属性及约束 |
|---|---|---|
| 顶点 | Host | id，INT64，主键 |
| 边 | CONNECTS | 起点和终点均为 Host，不设其他属性 |

建模使用的 Cypher 语句如下：

```cypher
CALL dbms.graph.createGraph('gnutella_homework2','SNAP directed Gnutella homework 2',10);
CALL db.createVertexLabel('Host','id','id','INT64',false);
CALL db.createEdgeLabel('CONNECTS','[["Host","Host"]]');
```

![TuGraph 图模型](screenshots/03_model.png)

### 2. 数据导入与结果检查

先导入主机节点，再根据主键匹配边的两个端点，建立 CONNECTS 关系。节点每批最多导入 250 个，边每批最多导入 50 条。

第一次尝试批量导入时，`UNWIND ... CREATE` 未能按预期执行，只创建了 26 个节点，边端点的索引表达式也出现报错。后来将批量创建语句改为显式的多模式 CREATE，并通过 MATCH 分别绑定边的起点和终点。从已经导入的 26 个节点继续补齐数据，避免了重复导入。

最终使用以下语句检查数据库：

```cypher
MATCH (h:Host) RETURN count(h) AS host_count;
MATCH ()-[r:CONNECTS]->() RETURN count(r) AS edge_count;
```

![TuGraph 数据导入结果](screenshots/02_home.png)

导入完成后，数据库中共有 6,301 个节点、20,777 条边。进一步将数据库导出的节点 ID 和有向边端点与 CSV 文件逐一比较，确认导入的数据没有遗漏或重复。作业1的电影图谱也未受到影响。

导入脚本：[database.py](scripts/database.py)；执行记录：[database.json](logs/database.json)。

### 3. 基础图查询

分别查询入度和出度最高的节点：

```cypher
MATCH ()-[r:CONNECTS]->(h:Host)
RETURN h.id AS id,count(r) AS degree
ORDER BY degree DESC LIMIT 10;

MATCH (h:Host)-[r:CONNECTS]->()
RETURN h.id AS id,count(r) AS degree
ORDER BY degree DESC LIMIT 10;
```

查询结果显示，节点 266 的入度最高，为 91；节点 5831 的出度最高，为 48，二者都远高于网络的平均度数 3.30。可以看出，连接较多的主机只是网络中的一部分，而且入度较高和出度较高并非同一个概念。

![Gnutella 局部有向图](figures/local_directed_graph.png)

上图根据 TuGraph 导出的数据绘制，只展示局部连接关系。完整节点度数见 [degrees.csv](results/degrees.csv)。

## 三、图算法一：PageRank

### 1. 算法原理及实现

PageRank 用于衡量节点在有向图中的相对重要性。一个节点的得分不仅与指向它的节点数量有关，也取决于这些来源节点的重要性及其出度。来源节点的得分越高、分给其他节点的连接越少，通过对应边传递的分数就越大。

标准 PageRank 迭代公式为：

$$
PR_{k+1}(v)=\frac{1-d}{N}
+d\left[\sum_{u\to v}\frac{PR_k(u)}{d^+(u)}
+\frac{\sum_{d^+(u)=0}PR_k(u)}{N}\right].
$$

其中，$N$ 为节点数，$d$ 为阻尼系数，$d^+(u)$ 为节点 $u$ 的出度。最后一项用于重新分配零出度节点的分数。

本次实验直接调用 TuGraph 的内置 PageRank 算法，分别设置 20 次和 100 次迭代，以 100 次迭代的结果作为主要分析对象。

```cypher
CALL algo.pagerank(100) YIELD node,pr
RETURN node.id AS id,pr AS score ORDER BY score DESC;
```

运行时发现 TuGraph 返回的全部 PageRank 得分之和约为 0.236687，并不等于 1。使用 Python 复算后发现，本实例的结果与阻尼系数为 0.85、均匀初始化且不重新分配零出度节点分数的计算方式一致，最大绝对误差仅为 $1.63\times10^{-19}$。对服务端得分归一化后，与标准 PageRank 的最大误差约为 $1.73\times10^{-11}$。因此，本次实验保留数据库实际返回的原始得分进行排名。

20 次和 100 次迭代得到的前十名节点及其顺序完全一致，全部得分的 L1 差为 $5.51\times10^{-5}$，头部排名已经比较稳定。

### 2. 实验结果及分析

PageRank 得分最高的十个节点如下：

| 排名 | 节点 ID | PageRank 原始得分 | 入度 | 出度 |
|---:|---:|---:|---:|---:|
| 1 | 367 | 0.0005651870 | 86 | 8 |
| 2 | 249 | 0.0005170414 | 82 | 8 |
| 3 | 145 | 0.0004864187 | 81 | 9 |
| 4 | 264 | 0.0004731345 | 81 | 10 |
| 5 | 266 | 0.0004647614 | 91 | 0 |
| 6 | 123 | 0.0004410868 | 87 | 10 |
| 7 | 127 | 0.0004403842 | 85 | 10 |
| 8 | 122 | 0.0004386758 | 69 | 10 |
| 9 | 1317 | 0.0004363860 | 79 | 10 |
| 10 | 5 | 0.0004334384 | 73 | 10 |

![PageRank 排名前十的节点](figures/pagerank_top10.png)

从结果来看，PageRank 排名前十的节点入度普遍较高，全图 PageRank 得分与入度的 Spearman 相关系数约为 0.867。但二者的排名并不完全一致。例如，节点 266 的入度为 91，是全图入度最高的节点，PageRank 却仅排第五；节点 367 的入度为 86，PageRank 排名第一。这与 PageRank 的计算方式有关：连接来源的得分及出度同样会影响目标节点的排名，而不是简单地对入边计数。

另外，节点 266 虽然没有出边，但仍能获得较高的 PageRank；出度最大的节点 5831 反而未进入前十。对于这个网络，仅依据出度或入度判断主机的重要性存在一定局限，PageRank 可以提供一个考虑连接关系的补充指标。

运行代码：[pagerank_db.py](scripts/pagerank_db.py)；实际输出：[100 次迭代](results/pagerank/tugraph_100.csv)、[20 次迭代](results/pagerank/tugraph_20.csv)；[执行记录](results/pagerank/execution.json)及[复算结果](results/pagerank/audit.json)。

## 四、图算法二：Node2Vec（节点嵌入）

### 1. 算法原理及实现

与 PageRank 不同，Node2Vec 将每个节点表示为一个固定维数的向量，使在随机游走中经常出现在相近上下文的节点具有相似的向量表示。

当前 TuGraph 实例没有找到可直接调用的 Node2Vec 接口，因此本实验从 TuGraph 导出已核验的图数据，再通过 Python 进行随机游走和 Skip-gram 训练。

前面统计发现，原始网络中有超过 60% 的节点出度为零，若完全沿有向边游走，较多序列会提前终止。为获得较充分的邻域信息，本次采用无向简单图进行 Node2Vec 采样，仍包含 6,301 个节点和 20,777 条边；TuGraph 中的有向原图保持不变。因此，学习到的向量主要反映节点的无向邻域结构，不能直接用于判断原图中的有向可达性。

设上一个节点为 $t$、当前节点为 $v$，候选下一节点为 $x$，Node2Vec 的游走权重为：

$$
\alpha_{pq}(t,x)=
\begin{cases}
1/p,&x=t\\
1,&x\text{ 与 }t\text{ 相邻}\\
1/q,&\text{其他情况}
\end{cases}
$$

本次取 $p=1$、$q=0.5$，三类候选节点的权重分别为 1、1 和 2，使游走有更大的倾向向外探索。生成节点序列后，使用 Gensim 的 Word2Vec（Skip-gram）模型进行负采样训练。

### 2. 参数与训练结果

| 参数 | 设置 |
|---|---:|
| p / q | 1 / 0.5 |
| 每个节点的游走次数 | 10 |
| 游走长度 | 40 |
| 嵌入维数 | 32 |
| 上下文窗口 | 5 |
| 负采样数 | 5 |
| 训练轮数 | 5 |
| 随机种子 / workers | 42 / 1 |

实际生成 63,010 条随机游走序列，共包含 2,520,400 个节点 token。最终得到一个 $6301\times32$ 的节点嵌入矩阵，每个节点对应一个 32 维向量。

| 训练轮次 | 训练损失 |
|---:|---:|
| 1 | 21,045,978 |
| 2 | 13,809,758 |
| 3 | 10,633,512 |
| 4 | 10,646,084 |
| 5 | 10,659,888 |

训练损失在前三轮明显下降，后两轮略有回升。这里的损失为逐轮累计负采样损失，并非验证集误差，因此还不能仅根据这一结果判断模型是否过拟合。本次未设置节点分类或链路预测任务，主要通过降维可视化与相似节点查询观察嵌入效果。

[完整参数](results/node2vec/parameters.json)、[采样进度](results/node2vec/sampling_progress.json)、[游走样例](results/node2vec/walk_samples.json)、[逐轮损失](results/node2vec/training_epochs.json)、[训练日志](logs/node2vec_training.log)。

### 3. 节点嵌入可视化

使用 PCA 将 32 维节点向量降至二维，并按原始 PageRank 得分的对数着色：

![Node2Vec 节点嵌入的 PCA 二维投影](figures/node2vec_pca.png)

图中大部分节点集中在中间区域，部分高 PageRank 节点在下方聚集，但与其他节点仍有重叠。由于两个主成分合计只解释了 8.082% 的方差，二维投影只能反映部分向量信息，尚不足以据此划分网络社区。因此，下面的相似节点分析仍使用原始的 32 维向量。

### 4. 相似节点查询与分析

采用余弦相似度衡量两个节点在嵌入空间中的接近程度：

$$
\operatorname{sim}(u,v)=\frac{z_u^Tz_v}{\lVert z_u\rVert\lVert z_v\rVert}.
$$

部分查询结果如下：

| 查询节点 | 相似节点 | 余弦相似度 | 在无向图中直接相邻 |
|---:|---:|---:|:---:|
| 367 | 366 | 0.894740 | 是 |
| 367 | 368 | 0.833205 | 否 |
| 367 | 5090 | 0.833192 | 是 |
| 0 | 1 | 0.963801 | 是 |
| 0 | 6 | 0.957299 | 是 |
| 5831 | 6014 | 0.983156 | 是 |

节点 0 的相似节点 1 和 6 均与其直接相邻，相似度也较高，说明随机游走学习到了部分邻接关系。更值得关注的是节点 367：节点 368 与其并不直接相邻，但相似度仍达到 0.833205。这表明 Node2Vec 不只反映一阶邻接关系，还可能通过多步游走捕捉节点之间的共同上下文。

出度最大的节点 5831 与节点 6014 的向量相似度为 0.983156。这里的高相似度表示二者的嵌入向量方向接近，并不意味着它们在网络中具有同样的重要性，也不能由此判断它们的实际功能相同。

实现代码：[analyze_graph.py](scripts/analyze_graph.py)；结果文件：[节点向量 CSV](results/node2vec/embeddings.csv)、[NumPy 向量](results/node2vec/embeddings.npy)、[训练模型](results/node2vec/node2vec.model)、[完整相似节点查询](results/node2vec/similar_nodes.csv)、[PCA 坐标](results/node2vec/pca_coordinates.csv)。

## 五、实验总结

本次实验完成了 Gnutella 网络的建模、数据导入和基础图查询，并在同一份图数据上进行了 PageRank 与 Node2Vec 分析。

PageRank 主要回答网络中哪些节点具有较高的相对重要性。实验发现节点的重要性与入度密切相关，但并不能完全用入度替代。Node2Vec 则从邻域结构出发学习节点的向量表示，能够检索出部分并不直接相邻、但在嵌入空间中比较接近的节点。

两种算法的结果可以相互补充。不过，本次 Node2Vec 使用无向投影，且没有进一步进行下游任务评价。若继续研究，可以比较不同游走参数下的节点表示，并结合链路预测评价其效果。

## 六、代码运行说明

在 Windows PowerShell 中进入项目根目录后运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\prepare_data.py

$env:TUGRAPH_BOLT_URI='bolt://你的实例地址:端口'
.\.venv\Scripts\python.exe scripts\database.py
.\.venv\Scripts\python.exe scripts\pagerank_db.py

$env:PYTHONHASHSEED='42'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
.\.venv\Scripts\python.exe scripts\analyze_graph.py
```

`database.py` 按本次实验环境编写，要求使用管理员账户且已有作业1的 `movie_homework` 图（5 个人物、8 部电影、12 条关系）。未设置 `TUGRAPH_PASSWORD` 时，程序采用隐藏输入方式获取密码。重复运行前需注意备份已有结果和日志。

原数据的再分发许可未明确，因此仓库仅提供下载处理脚本、可公开的结果及实验代码，原始图数据和完整游走语料保留在本地。

## 参考资料

1. [Stanford SNAP：Gnutella 文件共享网络数据集](https://snap.stanford.edu/data/p2p-Gnutella08.html)
2. [TuGraph Cypher 查询与存储过程文档](https://tugraph-db.readthedocs.io/en/latest/8.query/1.cypher.html)
3. [TuGraph OlapOnDB PageRank 实现示例](https://tugraph-db.readthedocs.io/en/stable/9.olap%26procedure/2.olap/3.olap-on-db-api.html)
4. [Grover and Leskovec, node2vec: Scalable Feature Learning for Networks](https://snap.stanford.edu/node2vec/)
