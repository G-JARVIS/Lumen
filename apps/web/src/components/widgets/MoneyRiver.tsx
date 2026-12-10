import { sankey, sankeyLinkHorizontal, type SankeyGraph } from 'd3-sankey';
import { useMemo, useState } from 'react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { formatMoney, formatMoneyCompact } from '../../lib/money';
import { useElementWidth } from '../../lib/useElementWidth';
import { ChartReveal } from '../../motion';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

type Flows = components['schemas']['MoneyFlowsResponse'];
type FlowNode = components['schemas']['FlowNodeResponse'];

type N = FlowNode & { index?: number };
type L = { source: string; target: string; value: number };

const KIND_FILL: Record<FlowNode['kind'], string> = {
  income: 'fill-income-mark',
  wallet: 'fill-ink-muted',
  expense: 'fill-expense-mark',
};
const LINK_STROKE: Record<FlowNode['kind'], string> = {
  income: 'stroke-income-mark',
  wallet: 'stroke-expense-mark',
  expense: 'stroke-expense-mark',
};
const rupees = (m: number) => formatMoney(m, { paise: 'never' });
const COLUMN: Record<FlowNode['kind'], number> = { income: 0, wallet: 1, expense: 2 };

/** The largest flows, as text: the chart's readable equivalent. */
export function topFlows(data: Flows, n = 5) {
  const label = new Map(data.nodes.map((x) => [x.id, x.label]));
  return [...data.links]
    .filter((l) => label.has(l.source) && label.has(l.target))
    .sort((a, b) => b.amount_minor - a.amount_minor)
    .slice(0, n)
    .map((l) => ({
      from: label.get(l.source)!,
      to: label.get(l.target)!,
      amount_minor: l.amount_minor,
    }));
}

/** Every link on a path through `nodeId` (upstream and downstream). */
function pathLinks(links: L[], nodeId: string): Set<number> {
  const out = new Set<number>();
  const walk = (id: string, dir: 'up' | 'down') => {
    links.forEach((l, i) => {
      const match = dir === 'down' ? l.source === id : l.target === id;
      if (match && !out.has(i)) {
        out.add(i);
        walk(dir === 'down' ? l.target : l.source, dir);
      }
    });
  };
  walk(nodeId, 'down');
  walk(nodeId, 'up');
  return out;
}

function River({ data, onSelectNode }: { data: Flows; onSelectNode?: (node: FlowNode) => void }) {
  const [ref, measured] = useElementWidth<HTMLDivElement>();
  const [focus, setFocus] = useState<{ node?: string; link?: number } | null>(null);
  const width = Math.max(measured, 560);
  const perColumn = Math.max(
    ...(['income', 'wallet', 'expense'] as const).map(
      (k) => data.nodes.filter((n) => n.kind === k).length,
    ),
  );
  const height = Math.max(280, perColumn * 56);
  const labelL = 140;
  const labelR = 136;

  const links: L[] = useMemo(() => {
    const ids = new Set(data.nodes.map((n) => n.id));
    return data.links
      .filter((l) => ids.has(l.source) && ids.has(l.target) && l.amount_minor > 0)
      .map((l) => ({ source: l.source, target: l.target, value: l.amount_minor }));
  }, [data]);

  const graph = useMemo((): SankeyGraph<N, L> | null => {
    if (measured === 0) return null;
    try {
      return (
        sankey<N, L>()
          .nodeId((d) => d.id)
          // Columns are fixed by kind, not by graph depth: a wallet with no income still sits in
          // the middle column, so position always encodes income / wallet / spending.
          .nodeAlign((n) => COLUMN[n.kind])
          .nodeWidth(10)
          .nodePadding(26)
          .extent([
            [labelL, 28],
            [width - labelR, height - 16],
          ])({ nodes: data.nodes.map((n) => ({ ...n })), links: links.map((l) => ({ ...l })) })
      );
    } catch {
      return null; // a malformed graph falls back to the text summary below
    }
  }, [data, links, width, height, measured]);

  const lit =
    focus?.node !== undefined
      ? pathLinks(links, focus.node)
      : focus?.link !== undefined
        ? new Set([focus.link])
        : null;
  const linkPath = sankeyLinkHorizontal<N, L>();

  return (
    <div ref={ref} className="-mx-1 overflow-x-auto px-1">
      {graph ? (
        <ChartReveal points={graph.links.length}>
          <svg
            width={width}
            height={height}
            className="block"
            role="group"
            aria-label="Money flow from income through wallets to spending"
          >
            {(['Income', 'Wallets', 'Spending'] as const).map((h, i) => {
              const kind = (['income', 'wallet', 'expense'] as const)[i];
              const col = graph.nodes.find((n) => n.kind === kind);
              if (!col || col.x0 === undefined) return null;
              return (
                <text
                  key={h}
                  x={
                    kind === 'income'
                      ? col.x1
                      : kind === 'expense'
                        ? col.x0
                        : (col.x0 + (col.x1 ?? 0)) / 2
                  }
                  y={12}
                  textAnchor={kind === 'income' ? 'end' : kind === 'expense' ? 'start' : 'middle'}
                  className="fill-ink-muted text-caption font-medium uppercase"
                  aria-hidden
                >
                  {h}
                </text>
              );
            })}
            <g fill="none" aria-hidden>
              {graph.links.map((l, i) => {
                const src = l.source as N;
                return (
                  <path
                    key={i}
                    d={linkPath(l) ?? ''}
                    strokeWidth={Math.max(l.width ?? 1, 1)}
                    className={cn(
                      LINK_STROKE[src.kind],
                      'transition-opacity duration-[var(--dur-fast)]',
                      lit ? (lit.has(i) ? 'opacity-60' : 'opacity-[0.06]') : 'opacity-25',
                    )}
                    onPointerEnter={() => setFocus({ link: i })}
                    onPointerLeave={() => setFocus(null)}
                  />
                );
              })}
            </g>
            {graph.nodes.map((n) => {
              const right = n.kind === 'expense';
              const lx = right
                ? (n.x1 ?? 0) + 8
                : n.kind === 'income'
                  ? (n.x0 ?? 0) - 8
                  : (n.x1 ?? 0) + 6;
              const anchor = right ? 'start' : n.kind === 'income' ? 'end' : 'start';
              const cy = ((n.y0 ?? 0) + (n.y1 ?? 0)) / 2;
              const name = `${n.label}, ${n.kind === 'wallet' ? 'wallet' : n.kind}, ${rupees(n.total_minor)}`;
              return (
                // The button is the node's bar, not the group: the group's visible label is
                // abbreviated ("₹1.1L"), so a name on the group would not contain its text
                // (WCAG 2.5.3). The label stays clickable through the group's pointer handlers.
                <g
                  key={n.id}
                  className={cn(onSelectNode && 'cursor-pointer')}
                  onPointerEnter={() => setFocus({ node: n.id })}
                  onPointerLeave={() => setFocus(null)}
                  onClick={() => onSelectNode?.(n)}
                >
                  <rect
                    x={n.x0}
                    y={n.y0}
                    width={(n.x1 ?? 0) - (n.x0 ?? 0)}
                    height={Math.max((n.y1 ?? 0) - (n.y0 ?? 0), 2)}
                    rx={3}
                    role={onSelectNode ? 'button' : undefined}
                    tabIndex={onSelectNode ? 0 : undefined}
                    aria-label={onSelectNode ? `${name}. Show transactions.` : undefined}
                    className={cn(
                      KIND_FILL[n.kind],
                      'outline-none',
                      onSelectNode && 'focus-visible:stroke-focus-ring focus-visible:stroke-2',
                    )}
                    onFocus={() => setFocus({ node: n.id })}
                    onBlur={() => setFocus(null)}
                    onKeyDown={(e) => {
                      if (onSelectNode && (e.key === 'Enter' || e.key === ' ')) {
                        e.preventDefault();
                        onSelectNode(n);
                      }
                    }}
                  />
                  <text
                    x={lx}
                    y={cy}
                    textAnchor={anchor}
                    className="fill-ink text-caption font-medium [paint-order:stroke] [stroke-linejoin:round] stroke-surface [stroke-width:3px]"
                    aria-hidden
                  >
                    <tspan x={lx} dy="-0.2em">
                      {n.label.length > 17 ? `${n.label.slice(0, 16)}…` : n.label}
                    </tspan>
                    <tspan x={lx} dy="1.25em" className="num fill-ink-muted font-normal">
                      {formatMoneyCompact(n.total_minor)}
                    </tspan>
                  </text>
                </g>
              );
            })}
          </svg>
        </ChartReveal>
      ) : (
        <div style={{ height }} />
      )}
    </div>
  );
}

interface MoneyRiverProps extends Loadable<Flows> {
  /** Clicking (or Enter on) a node: filter transactions by that source, wallet or category. */
  onSelectNode?: (node: FlowNode) => void;
}

/** Sankey of income → wallets → spending for a period. Hover or focus a node to trace its path. */
export function MoneyRiver({ onSelectNode, ...state }: MoneyRiverProps) {
  const d = state.data;
  return (
    <Panel
      title="Money river"
      description={
        d ? (
          <span className="num">
            {rupees(d.total_income_minor)} in · {rupees(d.total_expense_minor)} out
          </span>
        ) : (
          'Where money came from and where it went.'
        )
      }
    >
      <LoadState
        state={state}
        errorTitle="Money flows could not be loaded"
        skeleton={<Skeleton className="h-[260px] w-full rounded-sm" />}
        isEmpty={(x) => x.links.length === 0}
        empty={
          <EmptyState
            illustration="flow"
            title="No flows in this period"
            body="Add income and a few expenses to see where money flows."
          />
        }
      >
        {(data) => (
          <div className="flex flex-col gap-4">
            <River data={data} onSelectNode={onSelectNode} />
            <div>
              <h3 className="text-caption font-medium uppercase text-ink-muted">Largest flows</h3>
              <ol className="mt-2 flex flex-col divide-y divide-hairline">
                {topFlows(data).map((f) => (
                  <li
                    key={`${f.from}-${f.to}`}
                    className="flex items-center justify-between gap-3 py-1.5 text-body-sm"
                  >
                    <span className="min-w-0 truncate">
                      {f.from}{' '}
                      <span aria-hidden className="text-ink-muted">
                        →
                      </span>
                      <span className="sr-only">to</span> {f.to}
                    </span>
                    <span className="num shrink-0 font-medium">{rupees(f.amount_minor)}</span>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        )}
      </LoadState>
    </Panel>
  );
}
