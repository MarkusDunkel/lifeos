import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";
import type { Cells } from "./grid";

export type NotesData = Schemas["NotesList"];

export const notesQuery = queryOptions({
  queryKey: ["notes"],
  queryFn: () => unwrap(client.GET("/api/notes")),
});

export const createNote = (cells: Cells) => unwrap(client.POST("/api/notes", { body: { cells } }));

export const updateNote = (id: string, cells: Cells, revision: string) =>
  unwrap(
    client.PUT("/api/notes/{note_id}", { params: { path: { note_id: id } }, body: { cells, revision } }),
  );

export const deleteNote = (id: string, revision: string) =>
  unwrap(
    client.POST("/api/notes/{note_id}/delete", { params: { path: { note_id: id } }, body: { revision } }),
  );
