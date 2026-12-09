// Who is signed in, what they may do where, and the entity and period they are working in (Stage 9a).

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import type { Period, WhoAmI } from "../api/types";
import { preferences } from "./preferences";

export interface Workspace {
  me: WhoAmI;
  /** The entities whose data the caller may see. */
  entities: string[];
  /** The selected entity, or undefined for all of them. */
  entity: string | undefined;
  setEntity: (entity: string | undefined) => void;
  /** The selected period ("2026-12"), or undefined for all. */
  period: string | undefined;
  setPeriod: (period: string | undefined) => void;
  /** Whether the caller holds the action in the scope, or anywhere when no scope is given. */
  can: (action: string, scope?: string) => boolean;
  /** The entities where the caller holds the action. */
  entitiesWhere: (action: string) => string[];
}

const Context = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const workspace = useContext(Context);
  if (workspace === null) throw new Error("useWorkspace outside a WorkspaceProvider");
  return workspace;
}

/** The latest open (or soft-closed) period of the entity, else its latest period. */
export function currentPeriod(periods: Period[], entity: string | undefined): string | undefined {
  const mine = periods.filter((p) => entity === undefined || p.entity_id === entity);
  const working = mine.filter((p) => p.status === "open" || p.status === "soft_closed");
  const pick = (list: Period[]) => list.map((p) => p.period).sort().at(-1);
  return pick(working) ?? pick(mine);
}

export function WorkspaceProvider({ me, children }: { me: WhoAmI; children: ReactNode }) {
  const entities = me.entities;
  const remembered = preferences.entity();
  const [entity, setEntityState] = useState<string | undefined>(
    remembered !== null && entities.includes(remembered) ? remembered : entities.length === 1 ? entities[0] : undefined,
  );
  const [period, setPeriodState] = useState<string | undefined>(preferences.period() ?? undefined);

  const workspace = useMemo<Workspace>(() => {
    const permissions = me.permissions;
    const can = (action: string, scope?: string) =>
      scope === undefined
        ? Object.values(permissions).some((actions) => actions.includes(action))
        : (permissions[scope] ?? []).includes(action);
    return {
      me,
      entities,
      entity,
      setEntity: (next) => {
        preferences.setEntity(next ?? null);
        setEntityState(next);
      },
      period,
      setPeriod: (next) => {
        preferences.setPeriod(next ?? null);
        setPeriodState(next);
      },
      can,
      entitiesWhere: (action) => entities.filter((e) => can(action, e)),
    };
  }, [me, entities, entity, period]);

  return <Context.Provider value={workspace}>{children}</Context.Provider>;
}

/** The entity and period a per-entity page works in: the chosen ones, or the only entity and its current period. */
export function useWorkingContext(periods: Period[]): { entity: string | undefined; period: string | undefined } {
  const workspace = useWorkspace();
  const readable = workspace.entitiesWhere("journal.read");
  const entity =
    workspace.entity !== undefined && readable.includes(workspace.entity)
      ? workspace.entity
      : readable.length === 1
        ? readable[0]
        : undefined;
  return { entity, period: workspace.period ?? currentPeriod(periods, entity) };
}
