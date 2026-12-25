import type { KnowledgeScopeNode } from '~/store/modeltype';

/** Shared shape of a knowledge picker selection (chat input toolbar). */
export type KnowledgeType = 'org' | 'space';
export type { KnowledgeScopeNode };

export interface KnowledgeItem {
  id: string;
  name: string;
  type: KnowledgeType;
  tag?: { id: number; name: string };
  scopes?: KnowledgeScopeNode[];
}
