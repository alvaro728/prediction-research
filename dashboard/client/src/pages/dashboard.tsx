import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, ComposedChart, ErrorBar, Line, LineChart, ReferenceLine,
  ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis,
} from "recharts";
import {
  AlertTriangle, ArrowUpRight, CheckCircle2, ChevronDown, CircleDashed, CircleDot, Github, Moon, Sun, XCircle,
} from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import snapRaw from "@/data/snapshot.json";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const snap: any = snapRaw;

// ------------------------------------------------------------------ formatting
const MINUS = "\u2212";
const sgn = (v: number, d = 2) => (v < 0 ? MINUS : v > 0 ? "+" : "") + Math.abs(v).toFixed(d);
const cents = (v: number | null | undefined, d = 2, signed = true) =>
  v == null ? "–" : `${signed ? sgn(v, d) : v.toFixed(d)}¢`;
const int = (v: number | null | undefined) => (v == null ? "–" : Math.round(v).toLocaleString("en-US"));
const compact = (v: number) =>
  v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(1)}k` : `${Math.round(v)}`;
const pct = (v: number | null | undefined, d = 1) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
const price = (v: number | null | undefined) => (v == null ? "–" : `${(v * 100).toFixed(1)}¢`);
const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", { day: "numeric", month: "short", timeZone: "UTC" });
const fmtDateTime = (iso: string) =>
  new Date(iso).toLocaleString("en-US", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC", hour12: false,
  }) + " UTC";

const C = {
  blue: "hsl(var(--chart-1))",
  amber: "hsl(var(--chart-2))",
  green: "hsl(var(--chart-3))",
  red: "hsl(var(--chart-4))",
  violet: "hsl(var(--chart-5))",
  grid: "hsl(var(--border))",
  axis: "hsl(var(--muted-foreground))",
};

// ------------------------------------------------------------------ small parts
type Tone = "pass" | "kill" | "warn" | "open";
const toneCls: Record<Tone, string> = {
  pass: "text-[hsl(var(--chart-3))] bg-[hsl(var(--chart-3)/0.12)]",
  kill: "text-[hsl(var(--chart-4))] bg-[hsl(var(--chart-4)/0.12)]",
  warn: "text-[hsl(var(--chart-2))] bg-[hsl(var(--chart-2)/0.14)]",
  open: "text-muted-foreground bg-muted",
};
const ToneIcon = ({ tone }: { tone: Tone }) => {
  const c = "h-3.5 w-3.5 shrink-0";
  if (tone === "pass") return <CheckCircle2 className={c} aria-hidden />;
  if (tone === "kill") return <XCircle className={c} aria-hidden />;
  if (tone === "warn") return <AlertTriangle className={c} aria-hidden />;
  return <CircleDashed className={c} aria-hidden />;
};
function Chip({ tone, children, testId, wrap }: { tone: Tone; children: ReactNode; testId?: string; wrap?: boolean }) {
  return (
    <span data-testid={testId}
      className={`inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-xs font-medium ${wrap ? "whitespace-normal" : "whitespace-nowrap"} ${toneCls[tone]}`}>
      <ToneIcon tone={tone} />
      {children}
    </span>
  );
}

function Panel({ title, sub, right, children, className = "", testId }: {
  title?: string; sub?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; testId?: string;
}) {
  return (
    <section data-testid={testId} className={`min-w-0 rounded-md border border-card-border bg-card p-4 sm:p-5 ${className}`}>
      {(title || right) && (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold">{title}</h2>}
            {sub && <p className="mt-0.5 text-xs text-muted-foreground">{sub}</p>}
          </div>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}

function Kpi({ label, value, sub, tone, testId }: {
  label: string; value: ReactNode; sub?: ReactNode; tone?: Tone; testId: string;
}) {
  return (
    <div data-testid={testId} className="min-w-0 rounded-md border border-card-border bg-card px-4 py-3">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className={`num mt-1 text-xl font-semibold leading-tight ${tone === "kill" ? "text-[hsl(var(--chart-4))]" : tone === "pass" ? "text-[hsl(var(--chart-3))]" : ""}`}>
        {value}
      </div>
      {sub && <div className="mt-1 text-xs text-muted-foreground">{sub}</div>}
    </div>
  );
}

function Progress({ value, max }: { value: number; max: number }) {
  const w = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-muted" role="progressbar"
      aria-valuenow={value} aria-valuemin={0} aria-valuemax={max}>
      <div className="h-full rounded-full bg-primary" style={{ width: `${w}%` }} />
    </div>
  );
}

function DataTable({ cols, rows, testId, dense }: {
  cols: { key: string; label: string; align?: "right" | "left"; render?: (r: any) => ReactNode; className?: string }[];
  rows: any[]; testId: string; dense?: boolean;
}) {
  return (
    <div className="-mx-4 overflow-x-auto sm:-mx-5" data-testid={testId}>
      <table className="w-full min-w-max text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted-foreground">
            {cols.map((c) => (
              <th key={c.key} scope="col"
                className={`px-4 py-2 font-medium first:pl-4 sm:first:pl-5 last:pr-4 sm:last:pr-5 ${c.align === "right" ? "text-right" : "text-left"}`}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-border/60 last:border-0">
              {cols.map((c) => (
                <td key={c.key}
                  className={`px-4 ${dense ? "py-1.5" : "py-2"} first:pl-4 sm:first:pl-5 last:pr-4 sm:last:pr-5 ${c.align === "right" ? "num text-right" : ""} ${c.className ?? ""}`}>
                  {c.render ? c.render(r) : r[c.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ChartTip({ active, payload, label, fmt }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-popover-border bg-popover px-3 py-2 text-xs shadow-sm">
      {label != null && <div className="mb-1 font-medium">{label}</div>}
      {payload.map((p: any) => (
        <div key={p.dataKey} className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color || p.fill }} />
          <span className="text-muted-foreground">{p.name}</span>
          <span className="num ml-auto pl-3">{fmt ? fmt(p.value, p.dataKey) : p.value}</span>
        </div>
      ))}
    </div>
  );
}

const axisProps = {
  tick: { fill: C.axis, fontSize: 12 },
  tickLine: false,
  axisLine: { stroke: C.grid },
} as const;

function ExtLink({ href, children, testId }: { href: string; children: ReactNode; testId?: string }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" data-testid={testId}
      className="inline-flex items-center gap-0.5 text-primary underline-offset-2 hover:underline">
      {children}
      <ArrowUpRight className="h-3 w-3" aria-hidden />
    </a>
  );
}

function RichText({ text }: { text: string }) {
  const parts = (text || "").split(/(\[[^\]]+\]\([^)]+\))/g);
  return (
    <>
      {parts.map((part, i) => {
        const match = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
        if (!match) return <span key={i}>{part}</span>;
        if (/^https?:\/\//.test(match[2])) return <ExtLink key={i} href={match[2]}>{match[1]}</ExtLink>;
        return <span key={i}>{match[1]}</span>;
      })}
    </>
  );
}

// ------------------------------------------------------------------ derived verdicts
function registerRows(): any[] {
  return snap.research?.register ?? [];
}

function useVerdicts() {
  return useMemo(() => {
    const pre = snap.h1_pretest.overall;
    const rec = snap.h1_recorder.verdict;
    const h2 = snap.h2_h3.h2;
    const h3 = snap.h2_h3.h3_longshot;
    const sc = snap.scanner;
    const cost = (h2.fee_c ?? 0) + (h2.half_spread_c ?? 0);
    const reg: Record<string, any> = Object.fromEntries(registerRows().map((h) => [h.id, h]));
    const chip = (id: string) => ({ tone: (reg[id]?.tone ?? "open") as Tone, tag: reg[id]?.tag || id });
    const h4 = sc.riskless.filter((f: any) => f.kind === "H4A_all_no");
    const h5 = sc.riskless.filter((f: any) => f.kind === "H5_nested");
    const h5$ = h5.reduce((a: number, f: any) => a + (f.dollars || 0), 0);
    const riskless$ = sc.riskless.reduce((a: number, f: any) => a + (f.dollars || 0), 0);
    return [
      {
        id: "H1", name: "Final minute, 15-min crypto",
        ...chip("H1"),
        metric: cents(pre.pnl_c, 2), metricLabel: "per contract, 90¢+ final-minute taker buys",
        detail: `95% CI ${cents(pre.ci_low_c)} to ${cents(pre.ci_high_c)} over ${pre.windows} windows. Recorder ${rec.windows} of 500 windows.`,
      },
      {
        id: "H2", name: "Longshots under 10¢",
        ...chip("H2"),
        metric: cents(h2.gap_c, 2, false), metricLabel: `mispricing vs ${cents(cost, 2, false)} cost`,
        detail: `Traded ${cents(h2.price_c, 2, false)}, settled YES ${h2.yes_rate_c.toFixed(2)}%. Smoke sample, ${int(h2.markets)} markets.`,
      },
      {
        id: "H3", name: "Maker returns",
        ...chip("H3"),
        metric: cents(h3.maker_pnl_c, 2), metricLabel: "maker on NO vs YES longshots",
        detail: `CI ${cents(h3.ci_low_c)} to ${cents(h3.ci_high_c)}. Trade-based, before a fill simulation.`,
      },
      {
        id: "H4", name: "Sum-to-one",
        ...chip("H4"),
        metric: `$${riskless$.toFixed(0)}`, metricLabel: "riskless value at top of book",
        detail: `${h4.length} all-NO flag, ${sc.conditional_count} all-YES flags that need exhaustive outcomes.`,
      },
      {
        id: "H5", name: "Nested thresholds",
        ...chip("H5"),
        metric: `${h5.length}`, metricLabel: "ladder violation in the committed snapshot",
        detail: `Worth $${h5$.toFixed(0)} at the top of book.`,
      },
    ];
  }, []);
}

const daysTo = (iso: string) => {
  const n = new Date();
  const today = new Date(n.getFullYear(), n.getMonth(), n.getDate()).getTime();
  return Math.round((new Date(iso + "T00:00:00").getTime() - today) / 86400000);
};

// ------------------------------------------------------------------ overview
function LaterHypotheses() {
  const rows = registerRows().filter((h) => !["H1", "H2", "H3", "H4", "H5"].includes(h.id));
  if (!rows.length) return null;
  return (
    <Panel title="H6–H19" sub="No smoke-test metric is attached. The chip is the 6 December audit wording when that audit has a row, otherwise the first clause of the CSV status." testId="panel-later">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {rows.map((h) => (
          <div key={h.id} data-testid={`card-register-${h.id}`} className="min-w-0 rounded-md border border-border bg-background/40 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold">{h.id}</span>
              <Chip tone={(h.tone ?? "open") as Tone} wrap testId={`status-${h.id}`}>{h.tag}</Chip>
            </div>
            <p className="mt-2 text-sm leading-snug">{h.hypothesis}</p>
            <p className="mt-2 text-xs text-muted-foreground">{h.owner || "Unassigned"}{h.priority ? ` · priority ${h.priority}` : ""}</p>
          </div>
        ))}
      </div>
    </Panel>
  );
}

function AuditPanel() {
  const audit = snap.audit;
  if (!audit?.verdicts?.length) return null;
  return (
    <Panel title={`Audit ${audit.written || ""}`} sub={audit.source} testId="panel-audit">
      <DataTable testId="table-audit" rows={audit.verdicts} cols={[
        { key: "id", label: "ID", className: "text-xs font-semibold", render: (row) => (
          <div>
            <div>{row.id}</div>
            <div className="mt-1 font-normal text-muted-foreground">{row.name}</div>
          </div>
        ) },
        { key: "before", label: "Before", className: "max-w-[14rem] whitespace-normal text-xs" },
        { key: "after", label: "After", render: (row) => (
          <div className="max-w-[16rem] whitespace-normal">
            <Chip tone={row.tone as Tone} wrap>{row.tag}</Chip>
            <p className="mt-1 text-xs leading-relaxed">{row.after}</p>
          </div>
        ) },
        { key: "why", label: "Why it changed or held", render: (row) => (
          <div className="max-w-[28rem] whitespace-normal text-xs leading-relaxed text-muted-foreground" data-testid={`audit-why-${row.id}`}>
            <RichText text={row.why} />
          </div>
        ) },
      ]} />
      {audit.recluster?.length > 0 && (
        <div className="mt-4">
          <h3 className="mb-2 text-xs font-semibold">Same smoke sample, resampled by event and series</h3>
          <DataTable testId="table-recluster" dense rows={audit.recluster} cols={[
            { key: "test", label: "Test", className: "text-xs font-medium" },
            { key: "estimate", label: "Estimate", align: "right", className: "num" },
            { key: "by_market", label: "By market", align: "right", className: "num text-xs" },
            { key: "by_event", label: "By event", align: "right", className: "num text-xs" },
            { key: "by_series", label: "By series", align: "right", className: "num text-xs" },
          ]} />
        </div>
      )}
      {audit.before_gate1?.length > 0 && (
        <div className="mt-4">
          <h3 className="mb-2 text-xs font-semibold">What the audit says to do before Gate 1</h3>
          <ul className="list-disc space-y-1 pl-4 text-xs text-muted-foreground" data-testid="list-before-gate1">
            {audit.before_gate1.map((item: string) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      )}
      <p className="mt-3 text-xs text-muted-foreground">H12–H19 were added in this audit and have no before/after row. Their status is the text in hypotheses.csv.</p>
    </Panel>
  );
}

function DiscoveryPanel() {
  const d = snap.discovery;
  if (!d?.categories?.length && !d?.shortlist?.length) return null;
  return (
    <Panel title={`Market discovery ${d.written || ""}`} sub={d.recommendation ? `${d.source}. ${d.recommendation}` : d.source} testId="panel-discovery">
      {d.shortlist?.length > 0 && (
        <DataTable testId="table-shortlist" dense rows={d.shortlist} cols={[
          { key: "rank", label: "Rank", className: "num text-xs" },
          { key: "idea", label: "Idea", className: "max-w-[22rem] whitespace-normal text-sm" },
          { key: "cost", label: "Cost", className: "max-w-[14rem] whitespace-normal text-xs" },
          { key: "why", label: "Why it ranks here", className: "max-w-[22rem] whitespace-normal text-xs text-muted-foreground" },
        ]} />
      )}
      {d.categories?.length > 0 && (
        <div className="mt-4">
          <h3 className="mb-2 text-xs font-semibold">Open markets by category, 6 Dec snapshot quoted from the note</h3>
          <DataTable testId="table-discovery" dense rows={d.categories} cols={[
            { key: "category", label: "Category", className: "text-xs font-medium" },
            { key: "markets", label: "Markets", align: "right", className: "num" },
            { key: "two_sided", label: "Two-sided", align: "right", className: "num" },
            { key: "traded_24h", label: "$ traded, 24h", align: "right", className: "num" },
            { key: "open_interest", label: "Open interest", align: "right", className: "num" },
            { key: "median_spread", label: "Median spread", align: "right", className: "num" },
          ]} />
        </div>
      )}
    </Panel>
  );
}

function RoadmapPanel() {
  const road = snap.roadmap;
  if (!road?.studies?.length) return null;
  return (
    <Panel title="Approved roadmap" sub={road.source} testId="panel-roadmap">
      {road.note && <p className="mb-3 text-xs leading-relaxed text-muted-foreground"><RichText text={road.note} /></p>}
      {road.current_scope && <p className="mb-3 text-xs">Current engineering scope: {road.current_scope}</p>}
      <DataTable testId="table-roadmap" rows={road.studies} cols={[
        { key: "id", label: "Study", className: "text-xs font-semibold whitespace-nowrap", render: (row) => `${row.id} · ${row.name}` },
        { key: "disposition", label: "Evidence and next disposition", render: (row) => (
          <div className="max-w-[46rem] whitespace-normal text-xs leading-relaxed"><RichText text={row.disposition} /></div>
        ) },
      ]} />
    </Panel>
  );
}

function Overview() {
  const verdicts = useVerdicts();
  const r = snap.research;
  const rec = snap.h1_recorder.verdict;
  const [showOpen, setShowOpen] = useState(false);
  const isOpen = (h: any) => !(h.hypothesis || "").trim();
  const hyps = r.hypotheses.filter((h: any) => !isOpen(h));
  const open = r.hypotheses.length - hyps.length;
  const g1 = daysTo(snap.gates[0].date);
  const g2 = daysTo(snap.gates[1].date);
  const wsIcon = (s: string) =>
    s === "done" ? <CheckCircle2 className="h-4 w-4 text-[hsl(var(--chart-3))]" aria-label="Done" />
      : s === "active" ? <CircleDot className="h-4 w-4 text-primary" aria-label="In progress" />
        : <CircleDashed className="h-4 w-4 text-muted-foreground" aria-label="Not started" />;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Kpi testId="kpi-gate1" label="Gate 1 · 20 Dec" value={g1 > 0 ? `${g1} days` : "Due"} sub="Groundwork complete" />
        <Kpi testId="kpi-gate2" label="Gate 2 · 3 Jan" value={g2 > 0 ? `${g2} days` : "Due"} sub="Keep or kill H1–H5" />
        <div data-testid="kpi-recorder" className="min-w-0 rounded-md border border-card-border bg-card px-4 py-3">
          <div className="text-xs text-muted-foreground">H1 recorder windows</div>
          <div className="num mt-1 text-xl font-semibold leading-tight">{rec.windows}<span className="text-sm font-normal text-muted-foreground"> / 500</span></div>
          <Progress value={rec.windows} max={500} />
        </div>
        <div data-testid="kpi-hypotheses" className="min-w-0 rounded-md border border-card-border bg-card px-4 py-3">
          <div className="text-xs text-muted-foreground">Hypotheses written</div>
          <div className="num mt-1 text-xl font-semibold leading-tight">{r.hypotheses_filled}<span className="text-sm font-normal text-muted-foreground"> / {r.hypotheses_target}</span></div>
          <Progress value={r.hypotheses_filled} max={r.hypotheses_target} />
        </div>
        <div data-testid="kpi-survey" className="col-span-2 min-w-0 rounded-md border border-card-border bg-card px-4 py-3 lg:col-span-1">
          <div className="text-xs text-muted-foreground">Market survey rows</div>
          <div className="num mt-1 text-xl font-semibold leading-tight">{r.survey_filled}<span className="text-sm font-normal text-muted-foreground"> / {r.survey_rows}</span></div>
          <Progress value={r.survey_filled} max={r.survey_rows} />
        </div>
      </div>

      <Panel title="H1–H5 smoke tests" sub="Numbers are computed from repo data. Chips repeat the 6 December audit's own wording." testId="panel-verdicts">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {verdicts.map((v) => (
            <div key={v.id} data-testid={`card-verdict-${v.id}`} className="flex min-w-0 flex-col rounded-md border border-border bg-background/40 p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold">{v.id}</span>
                <Chip tone={v.tone} testId={`status-${v.id}`}>{v.tag}</Chip>
              </div>
              <div className="mt-1 text-xs text-muted-foreground">{v.name}</div>
              <div className="num mt-3 text-xl font-semibold">{v.metric}</div>
              <div className="text-xs text-muted-foreground">{v.metricLabel}</div>
              <p className="mt-3 text-xs leading-relaxed text-muted-foreground">{v.detail}</p>
            </div>
          ))}
        </div>
      </Panel>

      <LaterHypotheses />
      <AuditPanel />
      <DiscoveryPanel />

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        <Panel title="Workstreams" sub="Seven from the plan" testId="panel-workstreams">
          <ul className="space-y-3" role="list">
            {snap.workstreams.map((w: any) => (
              <li key={w.n} className="flex items-start gap-3" data-testid={`row-workstream-${w.n}`}>
                <span className="mt-0.5">{wsIcon(w.state)}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2">
                    <span className="text-sm font-medium">{w.n}. {w.name}</span>
                    <span className="text-xs text-muted-foreground">{w.owner}</span>
                  </div>
                  <div className="text-xs text-muted-foreground">{w.detail}</div>
                </div>
              </li>
            ))}
          </ul>
        </Panel>

        <Panel title="Open items" sub="docs/project-status.md" testId="panel-open-items">
          <ol className="list-decimal space-y-2 pl-4 text-sm" data-testid="list-open-items">
            {(snap.open_items ?? []).map((item: any) => (
              <li key={item.n} className="pl-1" data-testid={`row-open-${item.n}`}>{item.text}</li>
            ))}
          </ol>
        </Panel>
      </div>

      <RoadmapPanel />

      <Panel title="Hypothesis register" sub={`research/hypotheses.csv · ${hyps.length} written, ${open} open slots`} testId="panel-hypotheses">
          <div className="-mx-4 overflow-x-auto sm:-mx-5">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  <th scope="col" className="py-2 pl-4 pr-2 text-left font-medium sm:pl-5">ID</th>
                  <th scope="col" className="px-2 py-2 text-left font-medium">Hypothesis and kill rule</th>
                  <th scope="col" className="py-2 pl-2 pr-4 text-left font-medium sm:pr-5">Owner</th>
                </tr>
              </thead>
              <tbody>
                {hyps.map((h: any) => {
                  const row = registerRows().find((item) => item.id === h.id) ?? h;
                  const tone = (row.tone ?? "open") as Tone;
                  return (
                  <tr key={h.id} className="border-b border-border/60 align-top last:border-0" data-testid={`row-hypothesis-${h.id}`}>
                    <td className="num py-2.5 pl-4 pr-2 text-xs font-semibold sm:pl-5">
                      <div>{h.id}</div>
                      {row.tag && <div className="mt-1"><Chip tone={tone} wrap testId={`chip-register-${h.id}`}>{row.tag}</Chip></div>}
                    </td>
                    <td className="min-w-[16rem] px-2 py-2.5">
                      <div className="text-sm">{h.hypothesis}</div>
                      <div className="mt-1 text-xs text-muted-foreground"><span className="font-medium text-foreground/80">Kill if:</span> {h.kill_if}</div>
                      {row.status && (
                        <details className="mt-1">
                          <summary className="cursor-pointer text-xs text-muted-foreground">Status note from the CSV</summary>
                          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{row.status}</p>
                        </details>
                      )}
                    </td>
                    <td className="py-2.5 pl-2 pr-4 text-xs text-muted-foreground sm:pr-5">{h.owner || "–"}{h.priority ? ` · P${h.priority}` : ""}</td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {open > 0 && (
            <>
              <button type="button" onClick={() => setShowOpen((s) => !s)} data-testid="button-toggle-open-slots"
                className="mt-3 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                aria-expanded={showOpen}>
                <ChevronDown className={`h-3.5 w-3.5 transition-transform ${showOpen ? "rotate-180" : ""}`} aria-hidden />
                {showOpen ? "Hide" : "Show"} {open} open slots
              </button>
              {showOpen && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {r.hypotheses.filter(isOpen).map((h: any) => h.id).join(", ")}: add from the market survey or reading.
                </p>
              )}
            </>
          )}
        </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ H1
function H1View() {
  const pre = snap.h1_pretest;
  const rec = snap.h1_recorder;
  const v = rec.verdict;
  const byPrice = pre.by_price.map((b: any) => ({
    ...b, err: b.ci_low_c == null ? [0, 0] : [b.pnl_c - b.ci_low_c, b.ci_high_c - b.pnl_c],
  }));
  const pts = rec.best_window?.points ?? [];
  const winRows = rec.windows.map((w: any) => {
    const m = /-(\d{2})([A-Z]{3})(\d{2})(\d{2})(\d{2})-/.exec(w.ticker);
    return { ...w, closeLabel: m ? `${m[4]}:${m[5]} ET` : "" };
  });
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi testId="kpi-h1-windows" label="BTC windows, trade history" value={int(pre.windows)} sub={`${fmtDate(pre.first_close)} to ${fmtDate(pre.last_close)}`} />
        <Kpi testId="kpi-h1-trades" label="Final-minute trades" value={compact(pre.trades)} sub={`${compact(pre.contracts)} contracts`} />
        <Kpi testId="kpi-h1-pnl" label="Taker P&L, 90¢+ buys" value={cents(pre.overall.pnl_c)} tone={pre.overall.ci_high_c < 0 ? "kill" : undefined}
          sub={`CI ${cents(pre.overall.ci_low_c)} to ${cents(pre.overall.ci_high_c)}`} />
        <Kpi testId="kpi-h1-reversals" label="Windows with a losing favourite" value={`${pre.overall.windows_with_loss}`} sub={`of ${pre.overall.windows} with 90¢+ buys`} />
      </div>
      {pre.carried_forward && (
        <p className="text-xs leading-relaxed text-muted-foreground" data-testid="text-h1-carried">{pre.carry_note}</p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Taker P&L by price paid" sub="Cents per contract after fee, 95% CI resampling whole windows" testId="chart-h1-price">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={byPrice} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="bucket" {...axisProps} interval={0} fontSize={12} />
                <YAxis {...axisProps} tickFormatter={(x) => `${x}¢`} />
                <ReferenceLine y={0} stroke={C.axis} />
                <Tooltip cursor={{ fill: "hsl(var(--muted) / 0.5)" }} content={<ChartTip fmt={(x: number) => cents(x)} />} />
                <Bar dataKey="pnl_c" name="P&L" radius={[2, 2, 0, 0]} isAnimationActive={false}>
                  {byPrice.map((b: any, i: number) => <Cell key={i} fill={b.pnl_c >= 0 ? C.green : C.red} />)}
                  <ErrorBar dataKey="err" width={6} stroke={C.axis} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Taker P&L by day" sub="A few reversals decide the sign" testId="chart-h1-daily">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={pre.daily} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="day" {...axisProps} tickFormatter={(d) => fmtDate(d)} />
                <YAxis {...axisProps} tickFormatter={(x) => `${Number(x).toFixed(1)}¢`} />
                <ReferenceLine y={0} stroke={C.axis} />
                <Tooltip cursor={{ fill: "hsl(var(--muted) / 0.5)" }}
                  content={({ active, payload, label }: any) => active && payload?.length ? (
                    <div className="rounded-md border border-popover-border bg-popover px-3 py-2 text-xs shadow-sm">
                      <div className="mb-1 font-medium">{fmtDate(label)}</div>
                      <div className="num">{cents(payload[0].payload.pnl_c)} per contract</div>
                      <div className="text-muted-foreground">{payload[0].payload.losses} losing windows of {payload[0].payload.windows}</div>
                    </div>) : null} />
                <Bar dataKey="pnl_c" name="P&L" radius={[2, 2, 0, 0]} isAnimationActive={false}>
                  {pre.daily.map((b: any, i: number) => <Cell key={i} fill={b.pnl_c >= 0 ? C.green : C.red} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      </div>

      <Panel title="Final-minute taker buys at 90¢+" sub={`KXBTC15M, ${pre.source}. Break-even is price plus fee.`} testId="panel-h1-table">
        <DataTable testId="table-h1-price" rows={[...pre.by_price.map((b: any) => ({ ...b, label: b.bucket })), ...pre.by_time.map((b: any) => ({ ...b, label: b.timing, breakeven: b.avg_price + b.avg_fee }))]}
          cols={[
            { key: "label", label: "Bucket", className: "text-xs font-medium" },
            { key: "windows", label: "Windows", align: "right" },
            { key: "contracts", label: "Contracts", align: "right", render: (r) => compact(r.contracts) },
            { key: "avg_price", label: "Avg price", align: "right", render: (r) => price(r.avg_price) },
            { key: "breakeven", label: "Break-even", align: "right", render: (r) => pct(r.breakeven, 2) },
            { key: "win_rate", label: "Win rate", align: "right", render: (r) => pct(r.win_rate, 2) },
            { key: "windows_with_loss", label: "Loss windows", align: "right" },
            { key: "pnl_c", label: "P&L", align: "right", render: (r) => <span className={r.pnl_c < 0 ? "text-[hsl(var(--chart-4))]" : "text-[hsl(var(--chart-3))]"}>{cents(r.pnl_c)}</span> },
            { key: "ci", label: "95% CI", align: "right", render: (r) => <span className="text-muted-foreground">{cents(r.ci_low_c)} to {cents(r.ci_high_c)}</span> },
          ]} />
        <p className="mt-3 text-xs text-muted-foreground">First six rows by price, last three by time to close. These are fills that happened at prices others chose; they say nothing about depth available to us.</p>
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Panel title="Recorder: model fair value vs cost to buy" sub={rec.best_window?.ticker ? `${rec.best_window.ticker}, the window with the largest net edge` : "No window yet"} testId="chart-h1-window">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={pts} margin={{ top: 8, right: 8, bottom: 0, left: -6 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="s" type="number" domain={[0, 60]} reversed {...axisProps} tickFormatter={(x) => `${x}s`} />
                <YAxis {...axisProps} domain={["auto", 1]} tickFormatter={(x) => `${Math.round(x * 100)}¢`} />
                <Tooltip content={<ChartTip fmt={(x: number) => price(x)} />} labelFormatter={(x) => `${x}s to close`} />
                <Line dataKey="fair" name="Model fair value" stroke={C.blue} dot={false} strokeWidth={2} isAnimationActive={false} />
                <Line dataKey="cost" name="Cost, 100 contracts + fee" stroke={C.amber} dot={false} strokeWidth={2} connectNulls={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: C.blue }} />Model fair value, leading side</span>
            <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: C.amber }} />Cost of 100 contracts incl. fee</span>
          </div>
        </Panel>
        <Panel title="Recorder kill-rule check" sub={`${rec.source} · REST mode, exchange-price proxy`} testId="panel-h1-verdict"
          right={<Chip tone={v.windows >= 500 ? (v.status.startsWith("KILL") ? "kill" : "pass") : "open"} testId="status-h1-recorder">{v.windows >= 500 ? v.status : "Insufficient sample"}</Chip>}>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            <div><dt className="text-xs text-muted-foreground">Windows</dt><dd className="num">{v.windows} / 500</dd></div>
            <div><dt className="text-xs text-muted-foreground">With 1¢+ net edge</dt><dd className="num">{v.windows_with_edge} ({pct(v.share_with_edge, 0)})</dd></div>
            <div><dt className="text-xs text-muted-foreground">Kill if share under</dt><dd className="num">5%</dd></div>
            <div><dt className="text-xs text-muted-foreground">Paper trades lost</dt><dd className="num">{v.trades_lost}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Mean paper P&L</dt><dd className="num">{v.mean_pnl_per_contract == null ? "–" : cents(v.mean_pnl_per_contract * 100)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Proxy miss, median</dt><dd className="num">${v.median_abs_proxy_tracking_err?.toFixed(2)}</dd></div>
          </dl>
          <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
            The free recorder approximates the index from Coinbase and Kraken. Switch to <span className="num">--mode ws</span> with a read-only key to use Kalshi's own CF Benchmarks feed.
          </p>
        </Panel>
      </div>

      <Panel title="Recorded windows" sub="Leading-side best ask at T−60, T−30 and T−10 seconds. A dash means no ask was left on that side." testId="panel-h1-windows">
        <DataTable testId="table-h1-windows" dense rows={winRows}
          cols={[
            { key: "ticker", label: "Market", className: "num text-xs" },
            { key: "closeLabel", label: "Close", className: "text-xs text-muted-foreground" },
            { key: "result", label: "Result", render: (r) => <span className="text-xs uppercase">{r.result}</span> },
            { key: "ask60", label: "T−60", align: "right", render: (r) => price(r.ask60) },
            { key: "ask30", label: "T−30", align: "right", render: (r) => price(r.ask30) },
            { key: "ask10", label: "T−10", align: "right", render: (r) => price(r.ask10) },
            { key: "max_net_edge", label: "Max edge", align: "right", render: (r) => r.max_net_edge == null ? "–" : cents(r.max_net_edge * 100) },
            { key: "pnl", label: "Paper P&L", align: "right", render: (r) => r.traded ? <span className={r.pnl_per_contract >= 0 ? "text-[hsl(var(--chart-3))]" : "text-[hsl(var(--chart-4))]"}>{cents(r.pnl_per_contract * 100)}</span> : <span className="text-muted-foreground">no trade</span> },
          ]} />
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ H2/H3
function H2H3View() {
  const d = snap.h2_h3;
  const h2 = d.h2;
  const cost = (h2.fee_c ?? 0) + (h2.half_spread_c ?? 0);
  const calib = d.calibration.map((b: any) => ({
    ...b, x: b.price, y: b.yes_rate, err: b.ci_low == null ? [0, 0] : [b.yes_rate - b.ci_low, b.ci_high - b.yes_rate],
  }));
  const mt = d.h3_by_price.map((b: any) => ({
    ...b, err: b.ci_low_c == null ? [0, 0] : [b.maker_pnl_c - b.ci_low_c, b.ci_high_c - b.maker_pnl_c],
  }));
  const max = Math.max(h2.gap_c, cost, h2.gap_high_c ?? 0) * 1.05;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi testId="kpi-h2-markets" label="Settled markets in sample" value={int(d.markets)} sub={`${int(d.series)} series, last 7 days`} />
        <Kpi testId="kpi-h2-trades" label="Trades" value={compact(d.trades)} sub={`${compact(d.contracts)} contracts`} />
        <Kpi testId="kpi-h2-gap" label="Under-10¢ mispricing" value={cents(h2.gap_c, 2, false)} tone={h2.gap_c > cost ? "pass" : "kill"} sub={`vs ${cents(cost, 2, false)} fee + half-spread`} />
        <Kpi testId="kpi-h3-maker" label="Maker on NO vs longshots" value={cents(d.h3_longshot.maker_pnl_c)} sub="per contract, unadjusted" />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="Calibration" sub="Share settling YES against traded YES price, contract-weighted" testId="chart-h2-calibration">
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={calib} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
                <CartesianGrid stroke={C.grid} />
                <XAxis dataKey="x" type="number" domain={[0, 1]} ticks={[0, 0.2, 0.4, 0.6, 0.8, 1]} {...axisProps} tickFormatter={(x) => `${Math.round(x * 100)}¢`} />
                <YAxis type="number" domain={[0, 1]} ticks={[0, 0.2, 0.4, 0.6, 0.8, 1]} {...axisProps} tickFormatter={(x) => `${Math.round(x * 100)}%`} />
                <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} stroke={C.axis} strokeDasharray="4 4" />
                <Tooltip cursor={false} content={({ active, payload }: any) => active && payload?.length ? (
                  <div className="rounded-md border border-popover-border bg-popover px-3 py-2 text-xs shadow-sm">
                    <div className="mb-1 font-medium">{payload[0].payload.bucket}¢ bucket</div>
                    <div className="num">Price {price(payload[0].payload.price)} · YES {pct(payload[0].payload.yes_rate)}</div>
                    <div className="text-muted-foreground">{payload[0].payload.markets} markets</div>
                  </div>) : null} />
                <Scatter dataKey="y" name="YES rate" fill={C.blue} isAnimationActive={false}>
                  <ErrorBar dataKey="err" direction="y" width={4} stroke={C.blue} strokeOpacity={0.6} />
                </Scatter>
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">Points below the dashed line settled YES less often than their price implied.</p>
        </Panel>

        <Panel title="H2 kill check" sub="Mispricing must beat NO-side fee plus half the spread" testId="panel-h2-kill"
          right={<Chip tone={(registerRows().find((h) => h.id === "H2")?.tone ?? "open") as Tone} wrap testId="status-h2">{registerRows().find((h) => h.id === "H2")?.tag || "H2"}</Chip>}>
          <div className="space-y-4">
            <div>
              <div className="mb-1 flex justify-between text-xs"><span>Mispricing (price − YES rate)</span><span className="num">{cents(h2.gap_c, 2, false)}</span></div>
              <div className="relative h-5 rounded-sm bg-muted">
                <div className="absolute inset-y-0 left-0 rounded-sm" style={{ width: `${(h2.gap_c / max) * 100}%`, background: C.blue }} />
                {h2.gap_low_c != null && (
                  <div className="absolute inset-y-1 border-x-2" style={{ left: `${(Math.max(0, h2.gap_low_c) / max) * 100}%`, width: `${((h2.gap_high_c - Math.max(0, h2.gap_low_c)) / max) * 100}%`, borderColor: "hsl(var(--foreground) / 0.5)" }} />
                )}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">95% CI {cents(h2.gap_low_c, 2, false)} to {cents(h2.gap_high_c, 2, false)}</div>
            </div>
            <div>
              <div className="mb-1 flex justify-between text-xs"><span>Cost to trade it</span><span className="num">{cents(cost, 2, false)}</span></div>
              <div className="flex h-5 overflow-hidden rounded-sm bg-muted">
                <div style={{ width: `${(h2.fee_c / max) * 100}%`, background: C.red }} />
                <div style={{ width: `${(h2.half_spread_c / max) * 100}%`, background: C.amber }} />
              </div>
              <div className="mt-1 flex flex-wrap gap-4 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: C.red }} />Taker fee on NO {cents(h2.fee_c, 2, false)}</span>
                <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: C.amber }} />Median half-spread {cents(h2.half_spread_c, 2, false)}</span>
              </div>
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">
              YES contracts under 10¢ traded at {cents(h2.price_c, 2, false)} on average and settled YES {h2.yes_rate_c.toFixed(2)}% of the time.
              Trades are capped near expiry, which flatters longshot bias; rerun on the full 2025–26 pull before deciding.
            </p>
          </div>
        </Panel>
      </div>

      <Panel title="Under-10¢ YES by category" sub={`Half-spread from scanner snapshot ${d.snapshot ?? ""}`} testId="panel-h2-category">
        <DataTable testId="table-h2-category" dense rows={d.h2_by_category}
          cols={[
            { key: "category", label: "Category", className: "text-xs font-medium" },
            { key: "markets", label: "Markets", align: "right" },
            { key: "contracts", label: "Contracts", align: "right", render: (r) => compact(r.contracts) },
            { key: "price_c", label: "Avg price", align: "right", render: (r) => cents(r.price_c, 2, false) },
            { key: "yes_rate_c", label: "YES rate", align: "right", render: (r) => `${r.yes_rate_c.toFixed(2)}%` },
            { key: "gap_c", label: "Gap", align: "right", render: (r) => cents(r.gap_c) },
            { key: "ci", label: "Gap CI", align: "right", render: (r) => <span className="text-muted-foreground">{cents(r.gap_low_c)} to {cents(r.gap_high_c)}</span> },
            { key: "cost", label: "Fee + half-spread", align: "right", render: (r) => r.half_spread_c == null ? "–" : cents(r.fee_c + r.half_spread_c, 2, false) },
            { key: "ok", label: "Clears", render: (r) => r.half_spread_c == null ? <span className="text-xs text-muted-foreground">no spread</span> : r.markets < 30 ? <Chip tone="open">Too few</Chip> : (r.gap_low_c != null && r.gap_low_c > r.fee_c + r.half_spread_c) ? <Chip tone="pass">Yes</Chip> : <Chip tone="kill">No</Chip> },
          ]} />
        <p className="mt-3 text-xs text-muted-foreground">"Clears" requires 30+ markets and the lower end of the gap's interval above the cost. Categories with no YES settlements show a collapsed interval; that is small-sample noise, not certainty.</p>
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Panel title="H3: maker P&L by taker price" sub="Maker takes the other side at the same price and holds to settlement. Mid-price buckets are dominated by a few large markets." testId="chart-h3-price">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={mt} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="bucket" {...axisProps} interval={0} angle={-35} textAnchor="end" height={44} fontSize={12} />
                <YAxis {...axisProps} tickFormatter={(x) => `${x}¢`} />
                <ReferenceLine y={0} stroke={C.axis} />
                <Tooltip cursor={{ fill: "hsl(var(--muted) / 0.5)" }} content={<ChartTip fmt={(x: number) => cents(x)} />} labelFormatter={(x) => `Taker paid ${x}¢`} />
                <Bar dataKey="maker_pnl_c" name="Maker P&L" radius={[2, 2, 0, 0]} isAnimationActive={false}>
                  {mt.map((b: any, i: number) => <Cell key={i} fill={b.maker_pnl_c >= 0 ? C.green : C.red} />)}
                  <ErrorBar dataKey="err" width={4} stroke={C.axis} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Maker on NO vs YES longshots" sub="By category, cents per contract" testId="panel-h3-category">
          <DataTable testId="table-h3-category" dense rows={d.h3_longshot_by_category.slice(0, 8)}
            cols={[
              { key: "category", label: "Category", className: "text-xs font-medium" },
              { key: "markets", label: "Mkts", align: "right" },
              { key: "maker_pnl_c", label: "Maker", align: "right", render: (r) => cents(r.maker_pnl_c) },
              { key: "ci", label: "CI", align: "right", render: (r) => <span className="text-muted-foreground">{cents(r.ci_low_c, 1)} to {cents(r.ci_high_c, 1)}</span> },
            ]} />
          <p className="mt-3 text-xs text-muted-foreground">Ignores fills a resting quote would miss and adverse selection. The resting-quote simulation is the second half of H3.</p>
        </Panel>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ H4/H5
function ScannerView() {
  const s = snap.scanner;
  const cats = s.by_category.slice(0, 10);
  const kindLabel: Record<string, string> = { H4A_all_no: "H4A all-NO", H5_nested: "H5 nested", H4B_all_yes: "H4B all-YES" };
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Kpi testId="kpi-scan-markets" label="Open markets scanned" value={int(s.markets)} sub={`${int(s.events)} events`} />
        <Kpi testId="kpi-scan-twosided" label="With a two-sided quote" value={int(s.two_sided)} sub={pct(s.two_sided / s.markets, 0) + " of markets"} />
        <Kpi testId="kpi-scan-riskless" label="Riskless flags" value={`${s.riskless.length}`} sub={`worth $${s.riskless.reduce((a: number, f: any) => a + (f.dollars || 0), 0).toFixed(0)} at top of book`} />
        <Kpi testId="kpi-scan-conditional" label="Conditional flags" value={`${s.conditional_count}`} sub="need exhaustive outcomes" />
        <Kpi testId="kpi-scan-snapshot" label="Committed snapshot" value={s.snapshot_ts ? fmtDate(s.snapshot_ts) : "–"} sub={`${int(s.markets)} markets in data/snapshots`} />
      </div>
      {(snap.audit?.verdicts ?? []).filter((v: any) => v.id === "H4" || v.id === "H5").length > 0 && (
        <Panel title="6 December audit" sub="One daily snapshot cannot show that 10-second violations are rare." testId="panel-scan-audit">
          <div className="space-y-3">
            {snap.audit.verdicts.filter((v: any) => v.id === "H4" || v.id === "H5").map((v: any) => (
              <div key={v.id} data-testid={`audit-scan-${v.id}`}>
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold">{v.id}</span>
                  <Chip tone={v.tone as Tone} wrap>{v.tag}</Chip>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground"><RichText text={v.why} /></p>
              </div>
            ))}
          </div>
        </Panel>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Panel title="Markets by category" sub={`Snapshot ${s.snapshot_ts ? fmtDateTime(s.snapshot_ts) : ""}`} testId="chart-scan-category">
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={cats} layout="vertical" margin={{ top: 0, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={C.grid} horizontal={false} />
                <XAxis type="number" {...axisProps} tickFormatter={(x) => compact(x)} />
                <YAxis type="category" dataKey="category" {...axisProps} width={128} fontSize={12} />
                <Tooltip cursor={{ fill: "hsl(var(--muted) / 0.5)" }} content={<ChartTip fmt={(x: number) => int(x)} />} />
                <Bar dataKey="markets" name="Markets" fill={C.blue} radius={[0, 2, 2, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Riskless flags" sub="H4A: buy NO on every outcome. H5: a ladder that breaks monotonicity." testId="panel-scan-riskless">
          <DataTable testId="table-scan-riskless" rows={s.riskless}
            cols={[
              { key: "kind", label: "Check", render: (r) => <span className="text-xs font-medium">{kindLabel[r.kind] ?? r.kind}</span> },
              { key: "title", label: "Event", render: (r) => <div className="max-w-[18rem] whitespace-normal"><div className="text-sm">{r.title}</div><div className="num text-xs text-muted-foreground">{r.event}</div></div> },
              { key: "edge", label: "Edge / set", align: "right", render: (r) => cents(r.edge * 100, 2) },
              { key: "sets", label: "Sets", align: "right" },
              { key: "dollars", label: "Value", align: "right", render: (r) => `$${r.dollars.toFixed(2)}` },
            ]} />
          <p className="mt-3 text-xs text-muted-foreground">Kill rule: fewer than five a week at $50+ depth lasting 10+ seconds. Run <span className="num">scanner.scan watch</span> to time how long flags last.</p>
        </Panel>
      </div>

      <Panel title="Largest conditional flags (H4B)" sub="Buying YES on every listed outcome costs under $1, but only pays if one of them must happen. Read the rules first." testId="panel-scan-conditional">
        <DataTable testId="table-scan-conditional" dense rows={s.conditional_top.slice(0, 12)}
          cols={[
            { key: "title", label: "Event", render: (r) => <div className="max-w-[26rem] whitespace-normal"><div className="text-sm">{r.title}</div><div className="num text-xs text-muted-foreground">{r.event}</div></div> },
            { key: "legs", label: "Outcomes", align: "right" },
            { key: "edge", label: "Gap / set", align: "right", render: (r) => cents(r.edge * 100, 1) },
            { key: "dollars", label: "Value", align: "right", render: (r) => `$${r.dollars.toFixed(2)}` },
          ]} />
        <p className="mt-3 text-xs text-muted-foreground">Most are open-ended sets (next Pope, future successors) where "none of these" is possible, so the gap is a price for that outcome, not an arbitrage.</p>
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ fees and sources
function FeesView() {
  const f = snap.fees;
  const r = snap.research;
  const src = snap.sources;
  const table = f.table.filter((x: any) => x.price >= 0.9);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="Fee per contract by price" sub="Taker 0.07 × P × (1 − P); maker 0.0175 × P × (1 − P) where charged" testId="chart-fee-curve">
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={f.curve} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="p" type="number" domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} {...axisProps} tickFormatter={(x) => `${Math.round(x * 100)}¢`} />
                <YAxis {...axisProps} tickFormatter={(x) => `${x}¢`} />
                <Tooltip content={<ChartTip fmt={(x: number) => cents(x, 3, false)} />} labelFormatter={(x) => `Price ${Math.round(Number(x) * 100)}¢`} />
                <Line dataKey="taker_c" name="Taker" stroke={C.amber} dot={false} strokeWidth={2} isAnimationActive={false} />
                <Line dataKey="maker_c" name="Maker (where charged)" stroke={C.blue} dot={false} strokeWidth={2} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: C.amber }} />Taker</span>
            <span className="inline-flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: C.blue }} />Maker, only maker-fee series</span>
          </div>
        </Panel>
        <Panel title="Break-even for 100 contracts" sub={<>Cent rounding reproduces the plan's table. <ExtLink href={src.fee_rounding} testId="link-fee-rounding">Rounding rules</ExtLink></>} testId="panel-fee-table">
          <DataTable testId="table-fees" dense rows={table}
            cols={[
              { key: "price", label: "Price", align: "right", render: (x) => `${Math.round(x.price * 100)}¢` },
              { key: "rounding", label: "Rounding", render: (x) => <span className="text-xs">{x.rounding === "cent" ? "Cent (broker)" : "Direct member"}</span> },
              { key: "fee_per_100", label: "Fee", align: "right", render: (x) => `$${x.fee_per_100.toFixed(4)}` },
              { key: "breakeven_pct", label: "Break-even", align: "right", render: (x) => `${x.breakeven_pct.toFixed(2)}%` },
              { key: "wins_per_loss", label: "Wins per loss", align: "right" },
            ]} />
        </Panel>
      </div>

      <Panel title="Fee type by series" sub={<>From the series API and the <ExtLink href={src.fee_schedule} testId="link-fee-schedule">fee schedule</ExtLink> effective 7 July 2026</>} testId="panel-fee-series">
        <DataTable testId="table-fee-series" rows={f.series}
          cols={[
            { key: "series", label: "Series", className: "text-sm" },
            { key: "fee_type", label: "fee_type", className: "num text-xs" },
            { key: "taker", label: "Taker ×", align: "right" },
            { key: "maker", label: "Maker ×", align: "right" },
            { key: "used_by", label: "Relevant to", className: "text-xs text-muted-foreground" },
          ]} />
      </Panel>

      <Panel title="Literature notes" sub={`papers/ · ${r.papers.length} notes, ${r.papers_checked} checked against the paper`} testId="panel-papers">
        <DataTable testId="table-papers" dense rows={r.papers}
          cols={[
            { key: "title", label: "Paper", render: (p) => <div className="max-w-[30rem] whitespace-normal">{p.link ? <ExtLink href={p.link} testId={`link-paper-${p.slug}`}>{p.title}</ExtLink> : p.title}</div> },
            { key: "status", label: "Status", render: (p) => p.status.includes("not yet checked") ? <Chip tone="open">Seeded</Chip> : <Chip tone="pass">Checked</Chip> },
            { key: "read_by", label: "Read by", className: "text-xs text-muted-foreground", render: (p) => (p.read_by === "_" ? "–" : p.read_by) },
          ]} />
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ shell
export default function Dashboard() {
  const [dark, setDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true);
  useEffect(() => { document.documentElement.classList.toggle("dark", dark); }, [dark]);
  const [tab, setTab] = useState("overview");

  return (
    <div className="min-h-dvh bg-background text-foreground">
      <header className="sticky top-0 z-20 border-b border-border bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1320px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <svg viewBox="0 0 24 24" className="h-6 w-6 shrink-0 text-primary" aria-label="Prediction Research" role="img">
              <rect x="2" y="2" width="20" height="20" rx="3" fill="none" stroke="currentColor" strokeWidth="2" />
              <path d="M6 16 L10 11 L13 13.5 L18 7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold sm:text-base">Prediction Research · Month one</h1>
              <p className="text-xs text-muted-foreground" data-testid="text-snapshot-time">
                Kalshi · snapshot {fmtDateTime(snap.generated_at)}
                {snap.audit?.written ? ` · audit ${snap.audit.written}` : ""}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <a href={snap.sources.repo} target="_blank" rel="noopener noreferrer" data-testid="link-repo"
              className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground">
              <Github className="h-4 w-4" aria-hidden /> <span className="hidden sm:inline">Repo</span>
            </a>
            <button type="button" onClick={() => setDark((d) => !d)} data-testid="button-theme"
              aria-label={`Switch to ${dark ? "light" : "dark"} mode`}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground">
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1320px] px-4 pb-12 pt-4 sm:px-6">
        <Tabs value={tab} onValueChange={setTab}>
          <div className="-mx-4 mb-4 overflow-x-auto px-4 sm:mx-0 sm:px-0">
            <TabsList className="h-9">
              <TabsTrigger value="overview" data-testid="tab-overview">Overview</TabsTrigger>
              <TabsTrigger value="h1" data-testid="tab-h1">H1 Final minute</TabsTrigger>
              <TabsTrigger value="h2" data-testid="tab-h2">H2·H3 Calibration</TabsTrigger>
              <TabsTrigger value="scan" data-testid="tab-scan">H4·H5 Scanner</TabsTrigger>
              <TabsTrigger value="fees" data-testid="tab-fees">Fees & papers</TabsTrigger>
            </TabsList>
          </div>
          <TabsContent value="overview"><Overview /></TabsContent>
          <TabsContent value="h1"><H1View /></TabsContent>
          <TabsContent value="h2"><H2H3View /></TabsContent>
          <TabsContent value="scan"><ScannerView /></TabsContent>
          <TabsContent value="fees"><FeesView /></TabsContent>
        </Tabs>
        <footer className="mt-8 border-t border-border pt-4 text-xs text-muted-foreground">
          Static snapshot rebuilt from the repo. Regenerate with <span className="num">python3 dashboard/export_data.py</span>, then rebuild.
          Hypothesis chips copy the 6 December audit or the CSV status. Smoke-test figures are not kill-rule samples.
          Rebuilding does not republish the public site.
        </footer>
      </main>
    </div>
  );
}
