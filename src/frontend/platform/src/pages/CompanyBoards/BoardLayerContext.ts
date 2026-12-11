import { createContext, useContext, useState } from "react";

export const BoardLayerContext = createContext<{ active: boolean; range?: string }>({ active: true });

export function useLayerPage() {
  const { range } = useContext(BoardLayerContext);
  const [state, setState] = useState({ range, page: 1 });
  if (state.range !== range) setState({ range, page: 1 });
  return [state.range === range ? state.page : 1, (page: number) => setState({ range, page })] as const;
}
