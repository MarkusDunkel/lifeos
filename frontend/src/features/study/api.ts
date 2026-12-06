import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type Exam = Schemas["ExamOut"];
export type TopicProgress = Schemas["TopicProgressOut"];
export type Progress = Schemas["ProgressOut"];
export type BankSummary = Schemas["BankSummaryOut"];
export type SubjectSummary = Schemas["SubjectSummaryOut"];
export type StudyCard = Schemas["StudyCardOut"];
export type CardStatus = StudyCard["status"];
export type Bank = Schemas["BankOut"];
export type Material = Schemas["MaterialOut"];
/** `script`: the chapters ("… - Lesen.md"), the textbook-like text, in reading order. */
export type SubjectDetail = Schemas["SubjectDetailOut"];
export type Grade = Schemas["GradeBody"]["result"];
export type GradeResult = Schemas["GradeResultOut"];

export const subjectsQuery = queryOptions({
  queryKey: ["study", "subjects"],
  queryFn: () => unwrap(client.GET("/api/study/subjects")),
});

export const subjectQuery = (key: string) =>
  queryOptions({
    queryKey: ["study", "subject", key],
    queryFn: () =>
      unwrap(client.GET("/api/study/subjects/{subject}", { params: { path: { subject: key } } })),
  });

/** Correct the latest grade of a card, or mark it as known (top box). */
export const gradeCard = (subject: string, cardId: string, result: Grade) =>
  unwrap(
    client.POST("/api/study/{subject}/cards/{card_id}/grade", {
      params: { path: { subject, card_id: cardId } },
      body: { result },
    }),
  );
