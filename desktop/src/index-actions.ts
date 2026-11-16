import { useEffect, useMemo, useRef, useState } from "react";

export function useIndexActions(owner?: object) {
  const scope = useMemo(() => ({ active: true, pending: new Set<string>() }), [owner]);
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const [state, setState] = useState({ scope, busyKeys: new Set<string>(), actionErrors: {} as Record<string, string> });
  useEffect(() => {
    scope.active = true;
    return () => { scope.active = false; };
  }, [scope]);
  const run = async (key: string, action: () => Promise<void>) => {
    if (!scope.active || currentScope.current !== scope || scope.pending.has(key)) return;
    scope.pending.add(key);
    const ownsAction = () => scope.active && currentScope.current === scope;
    setState((previous) => {
      const actionErrors = previous.scope === scope ? { ...previous.actionErrors } : {};
      delete actionErrors[key];
      return { scope, busyKeys: new Set(scope.pending), actionErrors };
    });
    try { await action(); }
    catch (reason) {
      if (ownsAction()) setState((previous) => ({ ...previous, actionErrors: { ...previous.actionErrors, [key]: reason instanceof Error ? reason.message : String(reason) } }));
    } finally {
      scope.pending.delete(key);
      if (ownsAction()) setState((previous) => ({ ...previous, busyKeys: new Set(scope.pending) }));
    }
  };
  return { busyKeys: state.scope === scope ? state.busyKeys : new Set<string>(), actionErrors: state.scope === scope ? state.actionErrors : {}, run };
}
