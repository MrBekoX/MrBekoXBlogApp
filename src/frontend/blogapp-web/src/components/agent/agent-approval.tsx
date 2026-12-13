import { approvalParameters } from './agent-steps-model';
import type { AgentStepVM } from './agent-steps-model';

/** Yüksek riskli işlemde gösterilen gövde: agent özeti değil, ham parametreler. */
export function AgentApproval({ steps }: { steps: AgentStepVM[] }) {
  const rows = approvalParameters(steps);
  if (rows.length === 0) return null;
  return (
    <section aria-label="Onay parametreleri" className="rounded border border-amber-500/40 bg-amber-500/5 px-3 py-2">
      <h3 className="text-xs font-medium text-amber-300">Çalışacak parametreler</h3>
      <dl className="mt-1 space-y-1">
        {rows.map((row) => (
          <div key={row.key} className="grid grid-cols-[8rem_1fr] gap-2 text-[11px] leading-snug">
            <dt className="text-gray-400">{row.key}</dt>
            <dd className="text-gray-200">{row.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
