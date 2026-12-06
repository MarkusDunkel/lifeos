import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

// Shapes of the knowledge API, taken from the backend contract (`openapi.json`).
export type Doc = Schemas["DocumentOut"];
export type SearchHit = Schemas["SearchHitOut"];
export type Backlink = Schemas["BacklinkOut"];

export const treeQuery = queryOptions({
  queryKey: ["knowledge", "tree"],
  queryFn: () => unwrap(client.GET("/api/knowledge/tree")),
});

export const docQuery = (path: string) =>
  queryOptions({
    queryKey: ["knowledge", "file", path],
    queryFn: () => unwrap(client.GET("/api/knowledge/file", { params: { query: { path } } })),
  });

export const searchQuery = (q: string) =>
  queryOptions({
    queryKey: ["knowledge", "search", q],
    queryFn: () => unwrap(client.GET("/api/knowledge/search", { params: { query: { q } } })),
    enabled: q.trim().length > 0,
  });

export const backlinksQuery = (path: string) =>
  queryOptions({
    queryKey: ["knowledge", "backlinks", path],
    queryFn: () => unwrap(client.GET("/api/knowledge/backlinks", { params: { query: { path } } })),
  });

export const saveDoc = (path: string, content: string, revision: string | null) =>
  unwrap(client.PUT("/api/knowledge/file", { body: { path, content, revision } }));

export const deleteDoc = (path: string, revision: string) =>
  unwrap(client.POST("/api/knowledge/delete", { body: { path, revision } }));
