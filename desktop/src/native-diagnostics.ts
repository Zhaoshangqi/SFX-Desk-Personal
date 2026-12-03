export interface NativeDiagnostics {
  schemaVersion: number;
  worker: {
    state: string;
    recentStarts: number;
    restartLimited: boolean;
    runtimeAvailable: boolean;
    currentFailureCode: string | null;
    lastFailureCode: string | null;
  };
  lifecycle: { state: string; truncated: boolean; events: { event: string; time: string; exitCode?: number }[] };
}

export interface DiagnosticExport { path: string; bytes: number }
