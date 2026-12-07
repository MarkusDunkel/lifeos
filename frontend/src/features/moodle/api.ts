import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type MoodleReport = Schemas["MoodleSyncReportOut"];
export type Course = Schemas["MoodleCourseOut"];

export const moodleStatusQuery = queryOptions({
  queryKey: ["moodle", "status"],
  queryFn: () => unwrap(client.GET("/api/moodle/status")),
});

export const coursesQuery = queryOptions({
  queryKey: ["moodle", "courses"],
  queryFn: () => unwrap(client.GET("/api/moodle/courses")),
});

export const connectMoodle = (body: Schemas["ConnectRequest"]) => unwrap(client.POST("/api/moodle/connect", { body }));

export const disconnectMoodle = () => unwrap(client.POST("/api/moodle/disconnect"));

export const selectCourses = (ids: number[]) => unwrap(client.PUT("/api/moodle/courses", { body: { ids } }));

export const syncMoodle = () => unwrap(client.POST("/api/moodle/sync"));
