import type { DrilldownRange } from "../drilldownRange";
import type { SupplementalRow } from "@/controllers/API/companyRegisters";
import type {
  BoardAccess,
  BoardOverview,
  CompanyBoard,
} from "@/controllers/API/companyBoards";

export interface PrototypeViewProps {
  board: CompanyBoard;
  data: BoardOverview;
  registers: SupplementalRow[];
  access: BoardAccess;
  period: string;
  changePeriod: (period: string) => void;
  open: (target: string, title: string, range?: DrilldownRange) => void;
}

export interface PrototypeDetailProps extends PrototypeViewProps {
  range: string;
  target: string;
  title: string;
}
