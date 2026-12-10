import request from "@/controllers/request";

export type SpaceRuleScope = "space" | "department";
export type SpaceAttribution = {
  departments: { id: number; name: string }[];
  spaces: { id: number; name: string; department_id: number | null }[];
  topics: { id: string; name: string }[];
  categories: { id: string; name: string }[];
  default_topic: string | null;
  default_knowledge_category_id: string;
  rules: Record<string, { topic_name: string; knowledge_category_name: string }>;
};
const endpoint = "/api/v1/company-boards/asset-context/spaces/attribution";
export const readSpaceAttribution = (): Promise<SpaceAttribution> => request.get(endpoint);
export const writeSpaceAttribution = (data: {
  scope: SpaceRuleScope; ids: number[]; clear: boolean; topic: string | null; knowledge_category_id: string | null;
}): Promise<{ changed: number }> => request.put(endpoint, data);
