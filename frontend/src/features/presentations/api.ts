import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type DeviceCode = Schemas["DeviceCodeOut"];

export const presentationsStatusQuery = queryOptions({
  queryKey: ["presentations", "status"],
  queryFn: () => unwrap(client.GET("/api/presentations/status")),
});

export const startConnect = () => unwrap(client.POST("/api/presentations/connect"));
export const pollConnect = () => unwrap(client.POST("/api/presentations/connect/poll"));
export const disconnect = () => unwrap(client.POST("/api/presentations/disconnect"));
export const syncPresentations = () => unwrap(client.POST("/api/presentations/sync"));
