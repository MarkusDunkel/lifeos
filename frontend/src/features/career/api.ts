import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type CareerOverview = Schemas["CareerOverviewOut"];
export type CareerProfile = Schemas["WeightedProfileOut"];
export type CurriculumItem = Schemas["CurriculumItemOut"];
export type Bucket = CurriculumItem["bucket"];

export const careerQuery = queryOptions({
  queryKey: ["career", "overview"],
  queryFn: () => unwrap(client.GET("/api/career/overview")),
});

export const refreshCurriculum = () => unwrap(client.POST("/api/career/curriculum/refresh"));

export type Reality = Schemas["RealityOut"];
export type RealityProfile = Schemas["RealityProfileOut"];
/** One skill of a profile set against what the postings ask for. */
export type RealitySkill = Schemas["RealitySkillOut"];
export type TierName = keyof RealitySkill["tiers"];
export type FindingStatus = RealitySkill["status"];
export type SkillVerdict = RealitySkill["verdict"];

export const realityQuery = queryOptions({
  queryKey: ["career", "reality"],
  queryFn: () => unwrap(client.GET("/api/career/reality")),
});

export const setFinding = (id: string, status: "open" | "accepted" | "dismissed") =>
  unwrap(client.POST("/api/career/findings", { body: { id, status } }));

export const sendFindings = (slug: string) =>
  unwrap(client.POST("/api/career/profiles/{slug}/send", { params: { path: { slug } } }));
