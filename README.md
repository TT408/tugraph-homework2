# 专业综合实践作业2：Gnutella 网络的图查询与图算法

本次实验复用作业1的阿里云计算巢 TuGraph 服务，在独立图项目 `gnutella_homework2` 中导入 SNAP 的 p2p-Gnutella08 网络，完成图查询、PageRank 和 Node2Vec 实验。实验日期为 2026 年 12 月 16 日。下面的数据和图表来自实际运行，过程日志与完整结果一并保存。

## 1. 实验目的与环境

本次希望通过一个比电影图谱更大的真实网络，检查图数据库导入、查询和算法分析之间如何衔接。PageRank 用于观察节点重要性，Node2Vec 用于将节点的结构邻域表示成向量，两者回答的问题不同。

| 环境 | 本次配置 |
|---|---|
| 数据库 | 已部署的阿里云计算巢 TuGraph 社区版 |
| 独立图项目 | gnutella_homework2 |
| 客户端 | Windows、Python 3.10.4、neo4j 4.4.13 |
| 计算依赖 | NumPy 1.26.4、SciPy 1.12.0、Gensim 4.3.3、NetworkX 3.4.2 |
| 绘图与降维 | Matplotlib 3.8.4、scikit-learn 1.5.2 |
| 认证 | 环境变量或 getpass 隐藏输入，不写入代码 |

PageRank 在 TuGraph 服务端运行。Node2Vec 没有找到可直接调用的已安装接口，因此采用 Python 辅助：先从 TuGraph 导出实际节点和有向边，核对与导入数据完全一致，再在 Python 中采样和训练。本文不把这部分称为 TuGraph 内置 Node2Vec。

![实际登录主页与两个作业的图项目](screenshots/02_home.png)

主页截图能看到作业2的 6,301 个点、20,777 条边，以及仍保留的电影图谱。本次没有覆盖或清空作业1。

## 2. 数据集介绍与预处理

数据来自 [Stanford SNAP 官方介绍](https://snap.stanford.edu/data/p2p-Gnutella08.html)，下载文件为 [p2p-Gnutella08.txt.gz](https://snap.stanford.edu/data/p2p-Gnutella08.txt.gz)。它是 2002 年 8 月 8 日 Gnutella 点对点文件共享网络的快照，节点表示主机，有向边表示主机间的连接。该数据适合分析网络连接结构和节点重要性，不包含主机的真实身份或内容语义。

程序保存原始压缩文件和解压文本，忽略以 `#` 开头的注释与空行，将每行解析成两个非负整数。节点表来自所有端点的并集；边按有序端点对检查重复，保留原始方向，不补反向边。

```python
nodes = sorted({node for edge in edges for node in edge})
unique = sorted(set(edges))
```

实际处理结果见 [data_statistics.json](results/data_statistics.json)：

| 项目 | 实际值 |
|---|---:|
| 节点数 | 6,301 |
| 原始边数 / 唯一有向边数 | 20,777 / 20,777 |
| 删除的重复边 / 自环数 | 0 / 0 |
| 节点 ID 范围 | 0–6300 |
| 平均入度 / 平均出度 | 3.297413 / 3.297413 |
| 零出度节点 / 零入度节点 | 3,836 / 80 |
| 弱连通分量 / 强连通分量 | 2 / 4,234 |
| 最大弱连通分量 / 最大强连通分量节点数 | 6,299 / 2,068 |

节点 CSV 为 `hosts.csv`，列名 `id`；边 CSV 为 `connects.csv`，列名 `source_id,target_id`。所有端点均来自节点集合。原始压缩文件的 SHA-256 为 `cb3019062be21e55b03f19a73e88edf34693bafb68ae581621cc7a037fa604a9`，便于核对下载是否一致。

**数据发布范围：**检查数据页面和 SNAP 数据集索引后，未发现明确的原始数据再分发许可声明。因此原始数据、完整边表、数据库完整图导出和完整游走语料仅保留在本地，未推送到公开仓库。仓库提供来源、引用和 [下载处理脚本](scripts/prepare_data.py)，复现时从 SNAP 直接获取。完整算法得分、嵌入向量、参数、少量游走样例与分析图表保留在仓库中。

## 3. TuGraph 模型与导入

创建独立图 `gnutella_homework2`，设置 `Host.id` 为 INT64 主键，建立 `Host → CONNECTS → Host` 有向边类型，边不设置额外属性。模型中的同类型起终点约束表示主机之间可连接，不表示数据中一定存在节点自身指向自身的自环。

```cypher
CALL dbms.graph.createGraph('gnutella_homework2','SNAP directed Gnutella homework 2',10);
CALL db.createVertexLabel('Host','id','id','INT64',false);
CALL db.createEdgeLabel('CONNECTS','[["Host","Host"]]');
```

![实际 Host 与 CONNECTS 模型](screenshots/03_model.png)

导入采用先节点、后关系的顺序。脚本每次读取现有 ID 和关系端点集合，仅补充缺失部分。节点每批最多 250 个，边每批最多 50 条，利用主键匹配起终点。出现不在源数据中的已有 ID、额外关系或重复关系时会停止，避免覆盖未知内容。

一次尝试中，当前服务器对 `UNWIND ... CREATE` 的执行没有按预期为每项创建顶点，边端点索引表达式也报错。实际只创建了 26 个节点，失败记录保留在本地。随后改成显式多模式 `CREATE` 以及逐别名绑定的 `MATCH`，从这 26 个已有节点继续补齐，没有删除重建。

最终通过两层核验：一是实际计数为 6,301 个节点、20,777 条边；二是从数据库导出的全部节点 ID 与有向边端点集合分别等于处理后的 CSV 集合，且边条数等于唯一端点对数。作业1在导入前后均为 5 个人物、8 部电影、12 条关系。

完整导入过程和验证在 [database.json](logs/database.json)。批量查询仅记录语句散列和实际返回摘要，避免在公开日志中再次完整分发原始边表。实际生成查询的逻辑保留在 [database.py](scripts/database.py)。

## 4. 基础图查询

```cypher
MATCH (h:Host) RETURN count(h) AS host_count;
MATCH ()-[r:CONNECTS]->() RETURN count(r) AS edge_count;
MATCH (h:Host)-[r:CONNECTS]->()
RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10;
MATCH ()-[r:CONNECTS]->(h:Host)
RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10;
```

实际最大出度节点为 5831，出度 48；最大入度节点为 266，入度 91。完整节点出入度见 [degrees.csv](results/degrees.csv)。上述按边分组的查询只返回相应方向至少有一条边的节点；完整度数表另外包含零度节点，不能把分组结果误认为所有节点都有出入边。

![数据库导出图的局部有向网络](figures/local_directed_graph.png)

这张局部图由 Python 对 TuGraph 实际导出图绘制，最多显示 45 个节点，保留方向。它用于展示局部连接，不能据此判断整个网络的空间结构，也不是 TuGraph 网页可视化截图。

## 5. PageRank：服务端内置算法

PageRank 将节点的重要性理解为沿有向边传播的分数：收到较多重要节点指向的主机，往往有较高分数。标准形式可写为：

$$
PR_{k+1}(v)=\frac{1-d}{N}+d\left[\sum_{u\to v}\frac{PR_k(u)}{d^+(u)}+\frac{\sum_{d^+(u)=0}PR_k(u)}{N}\right].
$$

其中 $N$ 为节点数，$d$ 为阻尼系数，$d^+(u)$ 为出度，方括号第二项用于重新分配零出度节点的分数。

实际通过 `CALL dbms.procedures()` 发现服务器提供 `algo.pagerank(num_iterations)`，分别执行 20 次和 100 次迭代，保存了两次全部 6,301 个节点的得分与排名顺序。

```cypher
CALL algo.pagerank(100) YIELD node,pr
RETURN node.id AS id,pr AS score ORDER BY score DESC;
```

参数接口仅暴露迭代次数；没有把 Python 的可调参数冒充服务端可配置项。本次实际结果与 $d=0.85$、均匀初始分数且**不重新分配零出度质量**的迭代式吻合：

$$
r_{k+1}(v)=\frac{0.15}{N}+0.85\sum_{u\to v}\frac{r_k(u)}{d^+(u)}.
$$

Python 辅助复算 100 次后，与服务端原始输出的最大绝对误差为 $1.63\times10^{-19}$。原始得分之和为 **0.236686978454**，没有直接写成概率分布。20 次与 100 次结果的 L1 差为 $5.51\times10^{-5}$。额外使用带零出度分数重分配的标准 PageRank 比较后，服务端原始得分归一化所得结果与其最大误差约为 $1.73\times10^{-11}$。因此本报告展示原始得分和实际实现差异，而不是修改数据库结果。

实际 Top10 如下：

| 排名 | Host ID | 原始 PageRank | 入度 | 出度 |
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

![TuGraph 内置 PageRank 前十](figures/pagerank_top10.png)

高排名节点大多具有较高入度。全图得分与入度的 Spearman 相关系数约 0.867，但二者并不等价：266 的入度最高，却排在第五，367 入度稍低而排第一，说明指向来源及其出度也影响分数。266 的出度为零，也说明一个节点可以受到很多连接却没有向外连接。

证据：[内置算法实际执行记录](results/pagerank/execution.json)、[全部原始得分](results/pagerank/tugraph_100.csv)、[20 次迭代结果](results/pagerank/tugraph_20.csv)、[复算核对](results/pagerank/audit.json)。

## 6. Node2Vec：Python 辅助采样和训练

### 6.1 图投影与原理

Node2Vec 用有偏随机游走产生节点序列，再用 Skip-gram 学习“哪些节点经常出现在彼此的上下文中”。本次数据库保留有向原图；考虑到 3,836 个节点出度为零，若严格沿出边游走会频繁提前结束，因此**只在 Node2Vec 计算阶段建立无向简单投影**。投影包含 6,301 个节点、20,777 条无向边，未修改数据库，也未把它当成原始有向图的结果。

从上一节点 $t$ 到当前节点 $v$ 后，候选下一节点 $x$ 的未归一化权重为：

$$
\alpha_{pq}(t,x)=\begin{cases}1/p,&x=t\\1,&x\text{ 与 }t\text{ 相邻}\\1/q,&\text{其他情况}\end{cases}.
$$

$p$ 控制立即返回的倾向，$q$ 控制向外探索的倾向。本次 $p=1,q=0.5$，使远离上一节点的候选获得更高权重。每个节点的第一步在邻居中均匀选择。采样时逐条核对所有相邻转移确实来自数据库导出的投影，防止序列中出现不存在的连接。

Skip-gram 通过序列中的上下文学习节点向量。本次使用负采样训练：提高实际上下文节点对的预测分数，同时压低采样负例的分数；这种相似性反映结构邻域，不代表主机有相同业务功能。

### 6.2 参数与实际训练

| 参数 | 值 |
|---|---:|
| seed / PYTHONHASHSEED | 42 / 42 |
| p / q | 1 / 0.5 |
| 每节点游走次数 / 每条长度 | 10 / 40 |
| 向量维数 / 窗口 | 32 / 5 |
| Skip-gram / 负采样数 | sg=1 / 5 |
| epochs / workers | 5 / 1 |
| min_count / sample | 1 / 0.001 |
| 初始 / 最小学习率 | 0.025 / 0.0001 |

实际生成 **63,010** 条序列、**2,520,400** 个节点 token，采样约 18.59 秒；包括训练和分析图表在内的计算阶段约 70.54 秒。完整向量形状为 **6301×32**，数值均有限。完整参数、图导出散列、单线程和稳定哈希设置见 [parameters.json](results/node2vec/parameters.json)。固定环境下按给定种子复现；不同版本、CPU 浮点实现仍可能造成细微数值差异，本次没有声称做过跨平台一致性测试。

| 训练轮次 | 实际 epoch loss |
|---:|---:|
| 1 | 21,045,978 |
| 2 | 13,809,758 |
| 3 | 10,633,512 |
| 4 | 10,646,084 |
| 5 | 10,659,888 |

损失在前几轮下降，后两轮略有上升。这是 Gensim 记录的负采样训练损失差分，不是经过标注任务验证的准确率，也不能单凭损失判断向量质量。本次完成了训练和结构相似性演示，没有链路预测或分类标签，因此不报告这类任务的准确率。

保存内容包括：[采样进度](results/node2vec/sampling_progress.json)、[游走样例](results/node2vec/walk_samples.json)、[逐轮损失](results/node2vec/training_epochs.json)、[训练日志](logs/node2vec_training.log)、[完整嵌入 CSV](results/node2vec/embeddings.csv)、[NumPy 向量](results/node2vec/embeddings.npy)、[模型文件](results/node2vec/node2vec.model)。完整语料 `walks.txt` 保留本地，因再分发范围未明确而不公开。

### 6.3 二维降维与相似节点

![Node2Vec 向量 PCA 二维投影](figures/node2vec_pca.png)

PCA 前两个主成分解释方差分别约为 **4.064%** 和 **4.018%**，合计约 **8.082%**。因此二维散点只能展示向量变化的一部分，不宜将图上的距离等同于完整 32 维空间的相似性。颜色表示有向图的原始 PageRank 对数，较高得分的节点在图下方有一定集中，但仍有明显重叠。PC1、PC2 与无向投影度数对数的相关系数分别约为 -0.066 和 -0.227，不能据此声称形成了清晰的高低度类别。

相似节点直接使用原始 32 维向量的余弦相似度，未使用二维坐标计算：

$$\mathrm{sim}(u,v)=\frac{z_u^Tz_v}{\lVert z_u\rVert\lVert z_v\rVert}.$$

| 查询节点 | 相似节点 | 余弦相似度 | 无向投影直接相邻 |
|---:|---:|---:|---|
| 367 | 366 | 0.894740 | 是 |
| 367 | 368 | 0.833205 | 否 |
| 367 | 5090 | 0.833192 | 是 |
| 0 | 1 | 0.963801 | 是 |
| 0 | 6 | 0.957299 | 是 |
| 5831 | 6014 | 0.983156 | 是 |

367 与 368 并不直接相邻但向量相近，说明训练结果不只是直接连接的编码，也可能捕捉共享邻域。这里的“可能”是结构解释，未进一步证明对应某种真实网络角色。完整 3 个查询节点各前 5 个结果见 [similar_nodes.csv](results/node2vec/similar_nodes.csv)，二维坐标见 [pca_coordinates.csv](results/node2vec/pca_coordinates.csv)。

## 7. 实验过程与总结

本次完成了原始下载、CSV 转换、独立图导入、实际集合核验、基础查询、TuGraph 内置 PageRank，以及基于数据库导出图的 Node2Vec。批量导入兼容性问题通过显式匹配和补齐缺失集合解决，未依赖清空重导。算法部分最需要区分的是有向原图与 Node2Vec 无向投影，以及服务端 PageRank 原始得分与标准概率形式。

原始数据、中间数据、失败尝试和完整游走语料保留本地；可公开的代码、日志、参数、得分、向量和图表上传 GitHub。保留了真实主页和模型截图，浏览器扩展连接曾反复超时，后改用原生窗口取得这两张图。根据后续要求不再专门补截图，因此报告不将截图数量视为完成标准，也没有伪造终端或算法过程截图。

## 8. 复现说明

从仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\prepare_data.py
$env:TUGRAPH_BOLT_URI='bolt://你的实例地址:端口'
# 不设置 TUGRAPH_PASSWORD 时，下面两个程序会隐藏输入密码。
.\.venv\Scripts\python.exe scripts\database.py
.\.venv\Scripts\python.exe scripts\pagerank_db.py
$env:PYTHONHASHSEED='42'
$env:OMP_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
.\.venv\Scripts\python.exe scripts\analyze_graph.py
```

`database.py` 使用管理员创建图项目，要求现有 `movie_homework` 计数为 5/8/12，按本次作业环境设计；会验证既有数据是否为源数据子集并补齐缺失项，不删除数据。请勿在有其他客户端并发导入时运行。算法不会把 PageRank 或向量写回 Host 属性。重新运行会更新同名结果和日志，需保留首次记录时应先另存。

完整嵌入可直接用 NumPy 加载 `embeddings.npy`，行顺序与 CSV 中按 ID 升序一致。Gensim 模型保留了自定义稳定哈希函数；加载模型时可先将该函数放入当前主模块：

```python
import sys
sys.path.insert(0, 'scripts')
from analyze_graph import stable_hash
from gensim.models import Word2Vec
model = Word2Vec.load('results/node2vec/node2vec.model')
```

项目按 `data/raw`、`data/processed`、`scripts`、`queries`、`screenshots`、`results/pagerank`、`results/node2vec`、`figures`、`logs` 组织。实际过程证据索引：[数据库日志](logs/database.json)、[算法控制台日志](logs/analysis_console.log)、[训练日志](logs/node2vec_training.log)。未生成额外测试脚本。

## 9. 参考资料

- [Stanford SNAP p2p-Gnutella08 数据介绍与推荐引用](https://snap.stanford.edu/data/p2p-Gnutella08.html)。来源文献包括 Leskovec、Kleinberg、Faloutsos 的 *Graph Evolution: Densification and Shrinking Diameters*，以及 Ripeanu 等关于 Gnutella 拓扑的研究。
- [TuGraph Cypher 与存储过程文档](https://tugraph-db.readthedocs.io/en/latest/8.query/1.cypher.html)。实际可调用接口以本实例 `dbms.procedures()` 为准。
- [TuGraph OlapOnDB PageRank 实现示例](https://tugraph-db.readthedocs.io/en/stable/9.olap%26procedure/2.olap/3.olap-on-db-api.html)。
- [Grover 与 Leskovec：node2vec 原论文及实现入口](https://snap.stanford.edu/node2vec/)。
