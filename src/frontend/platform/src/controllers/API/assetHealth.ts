import request from "@/controllers/request";
import type { EntryHealth } from "./companyMonitoring";

// Coalesce visible cards from one render without keeping results across users or tenants.
type Callback = (value: EntryHealth | undefined) => void;
const pending = new Map<string, Map<string, Callback[]>>();

export function requestHealth(scope: string, key: string, callback: Callback) {
  let batch = pending.get(scope);
  if (!batch) {
    batch = new Map();
    pending.set(scope, batch);
    setTimeout(() => {
      const current = pending.get(scope);
      pending.delete(scope);
      if (!current) return;
      const keys = Array.from(current.keys());
      for (let offset = 0; offset < keys.length; offset += 100) {
        const chunk = keys.slice(offset, offset + 100);
        const finish = (data: Record<string, EntryHealth>) => {
          for (const id of chunk) current.get(id)?.forEach(fn => fn(data[id]));
        };
        request.post<unknown, Record<string, EntryHealth>>("/api/v1/company-boards/health/summary", { keys: chunk })
          .then(result => finish(result ?? {}), () => finish({}));
      }
    }, 25);
  }
  const callbacks = batch.get(key) ?? [];
  callbacks.push(callback);
  batch.set(key, callbacks);
}
