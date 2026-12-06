export function App() {
  const apiUrl = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-slate-950 px-6 text-slate-100">
      <div className="w-full max-w-xl rounded-2xl border border-slate-800 bg-slate-900/70 p-8 shadow-xl">
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
          Lumen Platform Scaffold
        </div>
        <h1 className="text-3xl font-semibold tracking-tight text-white">Lumen</h1>
        <p className="mt-2 text-sm text-slate-400">
          AI-powered personal finance manager. Ledger-first accounting, multi-tenant isolation, and
          reproducible ML pipelines.
        </p>
        <div className="mt-6 rounded-lg border border-slate-800 bg-slate-950/70 p-4 text-xs text-slate-400">
          API Endpoint: <span className="font-mono text-slate-200">{apiUrl}</span>
        </div>
      </div>
    </main>
  );
}

