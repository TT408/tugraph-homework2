// Executed in an admin session before selecting gnutella_homework2.
CALL dbms.graph.createGraph('gnutella_homework2','SNAP directed Gnutella homework 2',10);
// Execute in gnutella_homework2 only when these labels do not already exist.
CALL db.createVertexLabel('Host','id','id','INT64',false);
CALL db.createEdgeLabel('CONNECTS','[["Host","Host"]]');
CALL dbms.graph.getGraphSchema();
