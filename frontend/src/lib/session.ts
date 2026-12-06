import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../api/client";

export type Session = Schemas["SessionInfo"];

export const sessionQuery = queryOptions({
  queryKey: ["session"],
  queryFn: () => unwrap(client.GET("/api/auth/session")),
  staleTime: 60_000,
});

export const login = (password: string) =>
  unwrap(client.POST("/api/auth/login", { body: { password } }));

export const logout = () => unwrap(client.POST("/api/auth/logout"));
