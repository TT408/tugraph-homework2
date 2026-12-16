// Built-in procedure discovered from the deployed server's dbms.procedures().
CALL algo.pagerank(20) YIELD node,pr RETURN node.id AS id,pr AS score ORDER BY score DESC;
CALL algo.pagerank(100) YIELD node,pr RETURN node.id AS id,pr AS score ORDER BY score DESC;
// Top 10 display; full ranks are saved separately from actual native execution.
CALL algo.pagerank(100) YIELD node,pr RETURN node.id AS id,pr AS score ORDER BY score DESC LIMIT 10;
