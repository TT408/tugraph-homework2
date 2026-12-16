// Execute separately in gnutella_homework2.
MATCH (h:Host) RETURN count(h) AS host_count;
MATCH ()-[r:CONNECTS]->() RETURN count(r) AS edge_count;
MATCH (s:Host)-[:CONNECTS]->(t:Host) RETURN s.id AS source,t.id AS target LIMIT 10;
MATCH (h:Host)-[r:CONNECTS]->() RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10;
MATCH ()-[r:CONNECTS]->(h:Host) RETURN h.id AS id,count(r) AS degree ORDER BY degree DESC LIMIT 10;
MATCH p=(s:Host {id:367})-[:CONNECTS]->(t:Host) RETURN p LIMIT 30;
