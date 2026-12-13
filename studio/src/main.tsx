import { reviewIds, loadCatalog, creative, readable } from "./Campaign";
import { DecisionDesk } from "./DecisionDesk";
import { useRef, useState as state, useEffect as effect } from "react";
import { createRoot } from "react-dom/client";
import {
  AreaChart,
  Area,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import {
  PanelsTopLeft,
  Layers3,
  FlaskConical,
  Sparkles,
  Images,
  Database,
  ShieldCheck,
  Globe,
  Settings2,
  ArrowUpRight,
  ArrowRight,
  ArrowLeft,
  ChevronRight,
  Search,
  Play,
  Upload,
  FileDown,
  Wallet,
  Coins,
  ChartNoAxesCombined,
  Menu,
  X,
  Check,
  RefreshCw,
  Plus,
  Send,
  Trash2,
  LockKeyhole,
  GitCompareArrows,
  Radio,
  Activity,
} from "lucide-react";
import "@fontsource-variable/manrope";
import "@fontsource-variable/ibm-plex-sans";
import "./style.css";
import "./review.css";
import { Button as B } from "./button";
type Row = {
  id: string;
  brand: string;
  budget: number;
  left: number;
  count: number;
  limit: number;
  cutoff: string;
  objective: string;
  metric: string;
  op: string;
  tests: number;
};
type Obj = Record<string, any>;
const pages = [
  "Overview",
  "Decisions",
  "Simulator",
  "Copilot",
  "Creative lab",
  "Data manager",
  "Evaluation",
  "Research",
  "Settings",
];
const icons = [
  PanelsTopLeft,
  Layers3,
  FlaskConical,
  Sparkles,
  Images,
  Database,
  ShieldCheck,
  Globe,
  Settings2,
];
const money = (n: number) =>
  n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  });
const pct = (n: number) => (Number.isFinite(n) ? n.toFixed(1) + "%" : "—");
const human = (s: string) => s.replaceAll("_", " ");
const objectives: Record<string, string> = {
  net_value: "Net value",
  cost_per_outcome: "Cost per outcome",
  max_confirmed_outcomes: "Outcome volume",
};
async function api(path: string, data?: any) {
  const file = data instanceof FormData;
  const r = await fetch(
    "/api/" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: file ? {} : { "Content-Type": "application/json" },
          body: file ? data : JSON.stringify(data),
        },
  );
  if (!r.ok)
    throw Error((await r.json().catch(() => null))?.detail || "Request failed");
  return r.json();
}
const upload = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return form;
};
function Tag({ bad = false, children }: any) {
  return (
    <span className={"tag " + (bad ? "amber" : "")}>
      <i />
      {children}
    </span>
  );
}
function Table({
  rows,
  open,
  limit = 10,
}: {
  rows: Row[];
  open: (r: Row) => void;
  limit?: number;
}) {
  const [page, set] = state(0);
  effect(() => set(0), [rows.length]);
  return (
    <>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                "Campaign",
                "Review date",
                "Objective",
                "Budget",
                "Booked",
                "Decision",
                "",
              ].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(page * limit, (page + 1) * limit).map((r) => (
              <tr key={r.id} onClick={() => open(r)}>
                <td>
                  <button className="brand">
                    <span
                      style={{
                        background: [
                          "#f7e5d1",
                          "#dcefe8",
                          "#eee9fb",
                          "#e0ecf9",
                        ][r.brand.length % 4],
                      }}
                    >
                      {r.brand[0]}
                    </span>
                    {r.brand}
                  </button>
                </td>
                <td>{r.cutoff}</td>
                <td>{objectives[r.objective]}</td>
                <td>{money(r.budget)}</td>
                <td>
                  <strong>{money(r.budget - r.left)}</strong>
                </td>
                <td>
                  <Tag bad={!r.count}>
                    {!r.count ? "Hold" : r.left ? "Partial" : "Funded"}
                  </Tag>
                </td>
                <td>
                  <ChevronRight size={16} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p className="pad">No matching requests.</p>}
      {rows.length > limit && (
        <div className="line pad">
          <small>
            {page * limit + 1}–{Math.min(rows.length, (page + 1) * limit)} of{" "}
            {rows.length}
          </small>
          <div className="flex gap-2">
            <B variant="outline" disabled={!page} onClick={() => set(page - 1)}>
              <ArrowLeft />
            </B>
            <B
              variant="outline"
              disabled={(page + 1) * limit >= rows.length}
              onClick={() => set(page + 1)}
            >
              <ArrowRight />
            </B>
          </div>
        </div>
      )}
    </>
  );
}
function Overview({ rows, go, open }: any) {
  const groups: Record<string, any> = {};
  let budget = 0,
    left = 0,
    holds = 0;
  for (const r of rows) {
    budget += r.budget;
    left += r.left;
    holds += +!r.count;
    const g = (groups[r.brand] ??= {
      name: r.brand,
      Booked: 0,
      Open: 0,
      n: 0,
      hold: 0,
    });
    g.Booked += r.budget - r.left;
    g.Open += r.left;
    g.n++;
    g.hold += +!r.count;
  }
  const all = Object.values(groups).sort((a, b) => b.Booked - a.Booked);
  const [mode, change] = state("Top 8");
  const pie = Object.entries(objectives)
    .map(([k, name], i) => ({
      name,
      value: rows.filter((r: Row) => r.objective === k).length,
      fill: ["#c2e66c", "#187764", "#efad71"][i],
    }))
    .filter((x) => x.value);
  const stats = [
    [
      "Total budget",
      money(budget),
      Wallet,
      "Across " + all.length + " campaigns",
      (g: Obj) => g.Booked + g.Open,
    ],
    [
      "Booked spend",
      money(budget - left),
      Coins,
      pct((100 * (budget - left)) / budget) + " of budget",
      (g: Obj) => g.Booked,
    ],
    [
      "Unallocated",
      money(left),
      ChartNoAxesCombined,
      pct((100 * left) / budget) + " remaining",
      (g: Obj) => g.Open,
    ],
    [
      "Full holds",
      holds,
      ShieldCheck,
      "Of " + rows.length + " decisions",
      (g: Obj) => g.hold,
    ],
  ] as const;
  return (
    <>
      <div className="stats">
        {stats.map(([label, val, Icon, note, fn], i) => (
          <article key={label}>
            <div className="label">
              <Icon />
              {label}
            </div>
            <div className="val">{val}</div>
            <small>{note}</small>
            <div className="spark" title="Campaigns ranked by booked spend">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={all.map((g) => ({ v: fn(g) }))}>
                  <Area
                    dataKey="v"
                    isAnimationActive={false}
                    dot={false}
                    stroke={i === 2 ? "#e08d43" : "#219279"}
                    fill={i === 2 ? "#f9dfbe" : "#c7eddf"}
                    type="monotone"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </article>
        ))}
      </div>
      <div className="charts">
        <article>
          <div className="line">
            <h2>Campaign allocation</h2>
            <select value={mode} onChange={(e) => change(e.target.value)}>
              <option>Top 8</option>
              <option>Most open</option>
            </select>
          </div>
          <div className="keys">
            <span>Booked</span>
            <span>Unallocated</span>
          </div>
          <div style={{ height: 235 }}>
            <ResponsiveContainer>
              <BarChart
                data={(mode === "Top 8"
                  ? all
                  : [...all].sort((a, b) => b.Open - a.Open)
                ).slice(0, 8)}
                margin={{ left: -8, right: 6, top: 10, bottom: 5 }}
              >
                <CartesianGrid
                  vertical={false}
                  strokeDasharray="4 4"
                  stroke="#e0e7e4"
                />
                <XAxis
                  interval={0}
                  tickFormatter={(v) =>
                    v.length > 8 ? v.slice(0, 7) + "…" : v
                  }
                  dataKey="name"
                  tickLine={false}
                  axisLine={false}
                  fontSize={11}
                  tickMargin={10}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  fontSize={11}
                  tickFormatter={(n) =>
                    n >= 1000 ? "$" + n / 1000 + "k" : "$" + n
                  }
                />
                <Tooltip
                  cursor={{ fill: "#f2f6f3" }}
                  formatter={(v: any) => money(v)}
                />
                <Bar
                  maxBarSize={36}
                  stackId="a"
                  dataKey="Booked"
                  fill="#187764"
                />
                <Bar
                  maxBarSize={36}
                  stackId="a"
                  dataKey="Open"
                  fill="#c2e66c"
                  radius={[5, 5, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </article>
        <article>
          <h2>Objective mix</h2>
          <div className="donut">
            <ResponsiveContainer>
              <PieChart>
                <Pie
                  isAnimationActive={false}
                  data={pie}
                  dataKey="value"
                  innerRadius={60}
                  outerRadius={79}
                  cornerRadius={4}
                  paddingAngle={3}
                  stroke="none"
                  startAngle={90}
                  endAngle={-270}
                >
                  {pie.map((p) => (
                    <Cell key={p.name} fill={p.fill} />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>
            <div>
              <strong>{rows.length}</strong>
              <small>Requests</small>
            </div>
          </div>
          {pie.map((x) => (
            <div className="legend" key={x.name}>
              <i style={{ background: x.fill }} />
              {x.name}
              <b>{x.value}</b>
              <small>{pct((100 * x.value) / rows.length)}</small>
            </div>
          ))}
        </article>
      </div>
      <article className="flush">
        <div className="line pad">
          <h2>Campaign decisions</h2>
          <button className="link" onClick={() => go(1)}>
            View all <ArrowRight />
          </button>
        </div>
        <Table rows={rows} open={open} limit={6} />
      </article>
    </>
  );
}
function Detail({ data, run, base, r }: any) {
  const [p, set] = state({
    budget: r.budget,
    limit: r.limit,
    minimum: 0,
    cutoff: r.cutoff,
  });
  const [out, show] = state<Obj | null>(null);
  const result = out || data;
  const local = Number(base) > 0;
  const ad = (a: Obj) =>
    creative(a.ad_variant_id, local, a.scope.scope_id, result);
  const adName = (a: Obj) => ad(a).name + " · " + ad(a).format;
  const form = (k: keyof typeof p, label: string, max: number) => (
    <label>
      {label}
      <input
        required
        type="number"
        min={0}
        step={k === "minimum" ? 1 : 0.01}
        max={max}
        value={p[k]}
        onChange={(e) => set({ ...p, [k]: Number(e.target.value) })}
      />
    </label>
  );
  return (
    <>
      {base && (
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () =>
              show({
                ...(await api("plan/" + base + "/" + r.id, p)),
                inputs: p,
              }),
            );
          }}
        >
          <h2>What-if simulator</h2>
          <div className="fields">
            {form("budget", "Budget · USD", 100000000)}
            {form("limit", human(r.metric) + " " + r.op + " %", 100)}
            {form("minimum", "Minimum outcomes¹", 100000000)}
            <label>
              Evidence cutoff
              <input
                type="date"
                required
                value={p.cutoff}
                onChange={(e) => set({ ...p, cutoff: e.target.value })}
              />
            </label>
          </div>
          <div className="line wrap">
            <small>
              ¹ Zero uses the original rule. Simulations never replace a saved
              decision.
            </small>
            <div className="flex gap-2">
              <B
                type="button"
                variant="outline"
                onClick={() => {
                  show(null);
                  set({
                    budget: r.budget,
                    limit: r.limit,
                    minimum: 0,
                    cutoff: r.cutoff,
                  });
                }}
              >
                Reset
              </B>
              <B>
                <Play />
                Run simulation
              </B>
            </div>
          </div>
        </form>
      )}
      {out && (
        <article className="compare">
          <div>
            <small>Original booked</small>
            <h2>{money(r.budget - r.left)}</h2>
            <small>
              {data.allocations_json.map(adName).join(" + ") || "Hold"}
            </small>
          </div>
          <ArrowRight />
          <div>
            <small>Simulated booked</small>
            <h2>{money(out.inputs.budget - out.unallocated_budget_usd)}</h2>
            <small>
              {out.allocations_json.map(adName).join(" + ") || "Hold"}
            </small>
          </div>
          <div>
            <small>Simulated balance</small>
            <h2>{money(out.unallocated_budget_usd)}</h2>
          </div>
          <small>
            As of {out.inputs.cutoff} · Limit {out.inputs.limit}%
          </small>
        </article>
      )}
      <article>
        <div className="line">
          <h2>
            {out ? "Simulation" : "Decision"} · {r.brand}
          </h2>
          <Tag bad={!!result.issues.length}>
            {result.issues.length ? "Review" : "Checks passed"}
          </Tag>
        </div>
        <p>{readable(result.rationale, local)}</p>
        <div className="chips">
          {result.allocations_json.map((x: Obj, i: number) => (
            <span key={i}>
              {adName(x)} · {ad(x).region} <b>{money(x.allocation_usd)}</b>
            </span>
          ))}
          <span>
            Open <b>{money(result.unallocated_budget_usd)}</b>
          </span>
        </div>
        <details>
          <summary>Client request & brief</summary>
          <p>{result.question}</p>
          <pre>{result.brief}</pre>
        </details>
      </article>
      <article className="flush">
        <div className="pad">
          <h2>Decision metrics</h2>
          <small>
            {objectives[r.objective]} · {human(r.metric)}
          </small>
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Ad",
                  "Placement",
                  "Outcomes",
                  "Primary",
                  "Secondary",
                  "Limit",
                ].map((t) => (
                  <th key={t}>{t}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.decision_metrics_json.map((m: Obj, i: number) => (
                <tr key={i}>
                  <td>{adName(m)}</td>
                  <td>{ad(m).region}</td>
                  <td>{m.qualifying_outcomes ?? "Pending"}</td>
                  <td>
                    {m.primary.value === null
                      ? m.primary.status
                      : m.primary.unit === "USD"
                        ? money(m.primary.value)
                        : m.primary.value}
                  </td>
                  <td>
                    {m.secondary.value === null
                      ? m.secondary.status
                      : m.secondary.value + "%"}
                  </td>
                  <td>
                    {m.secondary.meets_limit === null
                      ? "Open"
                      : m.secondary.meets_limit
                        ? "Pass"
                        : "Fail"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
      <article>
        <h2>Decision trail</h2>
        <details>
          <summary>View evidence</summary>
          {r.id}
          <p>{result.rationale}</p>
        </details>
        <p>
          {result.verification} {result.issues.join(", ")}
        </p>
        {[
          ["Candidate review", result.trace],
          ["Creative recommendations", result.creative_recommendations_json],
          ["Experiments", result.comparisons_json],
          ["Source records", result.evidence_refs_json],
        ].map(([title, values]) => (
          <details key={title}>
            <summary>
              {title} · {values.length}
            </summary>
            {values.map((z: Obj, i: number) => (
              <div className="record" key={i}>
                {z.source_id ? (
                  <>
                    <b>{z.source_id}</b> {z.detail}
                  </>
                ) : z.deliveries ? (
                  <>
                    <b>{z.deliveries.join(", ")}</b> ·{" "}
                    {z.reason.join(", ") || "Eligible for ranking"} ·{" "}
                    {money(z.room)} capacity
                  </>
                ) : (
                  <pre>{JSON.stringify(z, null, 2)}</pre>
                )}
              </div>
            ))}
          </details>
        ))}
      </article>
    </>
  );
}
const empty = () => ({
  campaign: "",
  case_id: "",
  ad_id: "",
  region: "",
  as_of: new Date().toISOString().slice(0, 10),
  budget: 100,
  spend: 50,
  outcomes: 10,
  failures: 1,
  reviewed: 20,
  limit_pct: 10,
  cap: 100,
  eligible: true,
  objective: "cost_per_outcome",
  unit_value: 0,
  copy: "",
});
function Manager({ v, r, run, switchTo, versions }: any) {
  const [draft, set] = state<Obj[]>([empty()]);
  const [file, pick] = state<File>();
  const first = draft[0];
  const shared = [
    "campaign",
    "case_id",
    "budget",
    "limit_pct",
    "as_of",
    "objective",
  ];
  function update(i: number, k: string, val: any) {
    set(
      draft.map((d, j) =>
        j === i || shared.includes(k) ? { ...d, [k]: val } : d,
      ),
    );
  }
  function field(i: number, k: string) {
    const val = draft[i][k],
      num = typeof val === "number",
      day = k === "as_of" || k === "reported_on";
    return (
      <label key={k}>
        {human(k)}
        {k === "objective" ? (
          <select value={val} onChange={(e) => update(i, k, e.target.value)}>
            {Object.entries(objectives).map(([a, b]) => (
              <option key={a} value={a}>
                {b}
              </option>
            ))}
          </select>
        ) : k === "eligible" ? (
          <input
            type="checkbox"
            checked={val}
            onChange={(e) => update(i, k, e.target.checked)}
          />
        ) : (
          <input
            required={!["copy", "reported_on"].includes(k)}
            value={val ?? ""}
            type={num ? "number" : day ? "date" : "text"}
            min={num ? 0 : undefined}
            step="any"
            onChange={(e) =>
              update(
                i,
                k,
                num
                  ? Number(e.target.value)
                  : e.target.value || (day ? null : ""),
              )
            }
          />
        )}
      </label>
    );
  }
  return (
    <>
      <article>
        <div className="line wrap">
          <h2>Import a dataset</h2>
          <B asChild variant="outline">
            <a href="/api/template">
              <FileDown />
              CSV template
            </a>
          </B>
        </div>
        <p>
          Upload a CSV or SQLite database with a campaigns table using the
          template columns. Up to 5,000 rows or 5 MB. Each import creates a
          separate workspace version.
        </p>
        <div className="line wrap">
          <input
            type="file"
            accept=".csv,.db,.sqlite,.sqlite3"
            onChange={(e) => pick(e.target.files?.[0])}
          />
          <B
            disabled={!file}
            onClick={() =>
              run(async () => switchTo((await api("upload", upload(file!))).id))
            }
          >
            <Upload />
            Validate & import
          </B>
        </div>
      </article>
      <form
        className="panel"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () =>
            switchTo(
              (
                await api("update", {
                  version: v,
                  label: first.campaign + " · " + first.case_id,
                  rows: draft,
                })
              ).id,
            ),
          );
        }}
      >
        <div className="line wrap">
          <h2>Create or update a request</h2>
          {!!v && r && (
            <B
              type="button"
              variant="outline"
              onClick={() =>
                run(async () => set(await api("rows/" + v + "/" + r.id)))
              }
            >
              Edit {r.id}
            </B>
          )}
        </div>
        <p>
          Saving an existing request ID replaces its placements in a new
          version. Earlier versions remain available. The secondary metric is
          failures ÷ reviewed.
        </p>
        <div className="fields">{shared.map((k) => field(0, k))}</div>
        {draft.map((x, i) => (
          <div className="record" key={i}>
            <div className="line">
              <b>Placement {i + 1}</b>
              {draft.length > 1 && (
                <button
                  type="button"
                  aria-label="Remove"
                  onClick={() => set(draft.filter((_, j) => i !== j))}
                >
                  <Trash2 />
                </button>
              )}
            </div>
            <div className="fields">
              {[
                "ad_id",
                "region",
                "spend",
                "outcomes",
                "failures",
                "reviewed",
                "cap",
                "unit_value",
                "reported_on",
                "copy",
                "eligible",
              ].map((k) => field(i, k))}
            </div>
          </div>
        ))}
        <div className="line wrap">
          <B
            type="button"
            variant="outline"
            onClick={() => set([...draft, { ...first, ad_id: "" }])}
          >
            <Plus />
            Add placement
          </B>
          <B>Save new version</B>
        </div>
      </form>
      <article>
        <h2>Version history</h2>
        {versions.map((x: any) => (
          <div className="line record wrap" key={x.id}>
            <span>
              v{x.id} · {x.label} · {x.created} UTC
            </span>
            <div className="flex gap-2">
              <B asChild variant="outline">
                <a href={"/api/export/" + x.id}>Export CSV</a>
              </B>
              <B onClick={() => switchTo(x.id)}>Open</B>
            </div>
          </div>
        ))}
        {!versions.length && <p>No local imports yet.</p>}
      </article>
    </>
  );
}
function Config({ cfg, run, refresh }: any) {
  const [keys, edit] = state<Record<string, string>>({});
  const [enabled, toggle] = state<string[]>(cfg.enabled);
  const [remove, forget] = state<string[]>([]);
  const [confirmed, confirm] = state(false);
  const [ollama, setOllama] = state(cfg.ollama);
  const [msg, say] = state("");
  const connections = [
    [
      "Groq",
      "Copilot · GPT-OSS 20B / 120B",
      "Whisper Turbo for optional audio. Qwen processes up to three fallback frames.",
      "https://console.groq.com/keys",
    ],
    [
      "Gemini",
      "Creative lab · Gemini 3.1 Flash-Lite",
      "First choice for visual analysis and backup for text.",
      "https://aistudio.google.com/apikey",
    ],
    [
      "SerpAPI",
      "Research · Google Search",
      "Checks free plan and remaining searches before each query.",
      "https://serpapi.com/manage-api-key",
    ],
  ];
  const [saving, setSaving] = state(false);
  const [problem, setProblem] = state("");
  const pending = enabled.filter(
    (name) => !cfg.enabled.includes(name) || keys[name.toLowerCase()]?.trim(),
  );
  const needsConfirm = pending.length > 0;
  const dirty = !!(
    Object.values(keys).some(Boolean) ||
    remove.length ||
    ollama !== cfg.ollama ||
    enabled.length !== cfg.enabled.length ||
    enabled.some((n) => !cfg.enabled.includes(n))
  );
  effect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const save = async () => {
    if (saving) return;
    setSaving(true);
    say("");
    setProblem("");
    const waiting = needsConfirm && !confirmed;
    const active = waiting
      ? enabled.filter((n) => !pending.includes(n))
      : enabled;
    try {
      await api("settings", {
        ...keys,
        enabled: active,
        remove,
        confirmed_free: active.length > 0,
        ollama,
      });
      edit({});
      forget([]);
      confirm(false);
      await refresh();
      say(
        waiting
          ? "Keys saved locally. Confirm your free plans and save again to enable " +
              pending.join(", ") +
              "."
          : "Saved for this server session. No requests were sent.",
      );
    } catch (e: any) {
      setProblem(e.message);
    } finally {
      setSaving(false);
    }
  };
  return (
    <>
      <article>
        <div className="line wrap">
          <h2>Automatic routing</h2>
          <Tag>{cfg.provider === "Auto" ? "Auto routing" : "Local engine"}</Tag>
        </div>
        <p>
          Text uses Groq first, then Gemini. Images use Gemini first, then Groq.
          Only enabled services can receive requests. Local tools remain
          available if a service fails.
        </p>
        <div className="chips">
          <span>
            Local Whisper ·{" "}
            {cfg.local_whisper ? "Ready" : "Run setup-whisper.sh"}
          </span>
          <span>No paid fallback</span>
          <span>Session keys only</span>
        </div>
        <p className="notice">
          For guaranteed zero API charges, leave cloud services disabled. Groq
          and Gemini keys do not reveal whether billing is enabled. Only use
          accounts on free plans with billing off.
        </p>
        <div className="connection-save">
          {needsConfirm && (
            <label className="consent">
              <input
                type="checkbox"
                checked={confirmed}
                disabled={saving}
                onChange={(e) => confirm(e.target.checked)}
              />
              I verified free plans with billing disabled for{" "}
              {pending.join(", ")}.
            </label>
          )}
          <div className="line wrap">
            <B disabled={saving} onClick={save}>
              {saving
                ? "Saving…"
                : needsConfirm && !confirmed
                  ? "Save keys only"
                  : "Save connections"}
            </B>
            <small>
              {dirty
                ? "Unsaved changes · drafts stay while you switch tabs in Studio."
                : "Saved keys stay in server memory until restart."}
            </small>
          </div>
          {needsConfirm && !confirmed && (
            <small>
              Keys can be saved now. New connections stay off until you confirm
              the free plans.
            </small>
          )}
          {problem && (
            <p className="error" role="alert">
              {problem}
            </p>
          )}
          {msg && <p role="status">{msg}</p>}
        </div>
        <fieldset
          disabled={saving}
          onChange={() => {
            say("");
            setProblem("");
          }}
        >
          {connections.map(([name, title, detail, url]) => (
            <section className="record" key={name}>
              <div className="line wrap">
                <div className="flex items-center gap-3">
                  <h2>{name}</h2>
                  <Tag bad={!cfg.enabled.includes(name)}>
                    {remove.includes(name)
                      ? "Removal pending"
                      : keys[name.toLowerCase()]
                        ? "Unsaved key"
                        : enabled.includes(name) !== cfg.enabled.includes(name)
                          ? cfg.keys[name]
                            ? "Saved · change pending"
                            : "Key required"
                          : cfg.enabled.includes(name)
                            ? "Saved · enabled"
                            : cfg.keys[name]
                              ? "Saved · off"
                              : "Not connected"}
                  </Tag>
                </div>
                <a className="link" href={url} target="_blank" rel="noreferrer">
                  Get API key <ArrowUpRight />
                </a>
              </div>
              <p>
                <strong>{title}</strong> · {detail}
              </p>
              <div className="flex flex-wrap gap-3 items-center">
                <div style={{ flex: "1 1 215px" }}>
                  <input
                    type="password"
                    aria-label={name + " API key"}
                    autoComplete="new-password"
                    value={keys[name.toLowerCase()] || ""}
                    placeholder={
                      remove.includes(name)
                        ? "Will remove on save"
                        : cfg.keys[name]
                          ? "Saved · enter a new key to replace"
                          : "Paste " + name + " API key"
                    }
                    onChange={(e) => {
                      confirm(false);
                      edit({ ...keys, [name.toLowerCase()]: e.target.value });
                      forget(remove.filter((x) => x !== name));
                    }}
                  />
                </div>
                <label className="consent">
                  <input
                    type="checkbox"
                    checked={enabled.includes(name)}
                    onChange={(e) => (
                      confirm(false),
                      toggle(
                        e.target.checked
                          ? [...enabled, name]
                          : enabled.filter((x) => x !== name),
                      )
                    )}
                  />{" "}
                  Enable {name}
                </label>
                <B
                  variant="outline"
                  disabled={
                    !cfg.enabled.includes(name) ||
                    remove.includes(name) ||
                    !!keys[name.toLowerCase()]
                  }
                  onClick={() =>
                    run(async () => {
                      say((await api("probe?service=" + name, {})).message);
                      await refresh();
                    })
                  }
                >
                  Test saved key
                </B>
                {cfg.keys[name] && (
                  <B
                    variant="outline"
                    onClick={() => {
                      forget([...remove, name]);
                      edit({ ...keys, [name.toLowerCase()]: "" });
                      toggle(enabled.filter((x) => x !== name));
                    }}
                  >
                    Remove
                  </B>
                )}
              </div>
            </section>
          ))}
          <section className="record">
            <label>
              Optional local Ollama model
              <input
                placeholder="Local model ID · leave blank to skip"
                value={ollama}
                onChange={(e) => setOllama(e.target.value)}
              />
            </label>
          </section>
        </fieldset>
      </article>
      <article>
        <h2>Session usage</h2>
        <div className="chips">
          {Object.entries(cfg.usage).map(([k, u]) => (
            <span key={k}>
              {human(k)} <b>{String(u)}</b>
            </span>
          ))}
        </div>
        <small>
          Reported tokens and successful operations in this process. Provider
          accounts determine remaining quotas.
        </small>
      </article>
    </>
  );
}
function Tools({ page, v, r, run, cfg, refresh }: any) {
  const [text, type] = state(""),
    [online, enable] = state(false),
    [file, pick] = state<File>(),
    [res, set] = state<any>(),
    [history, append] = state<Obj[]>([]);
  const [cloudAudio, allowAudio] = state(false);
  const [inspecting, inspectingNow] = state(false);
  const player = useRef<HTMLMediaElement | null>(null);
  const [mediaUrl, setUrl] = state("");
  effect(() => {
    if (!file) {
      setUrl("");
      return;
    }
    const url = URL.createObjectURL(file);
    setUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  const seek = (seconds: number) => {
    const el = player.current;
    if (el) {
      el.pause();
      el.currentTime = seconds;
      el.scrollIntoView({ block: "nearest" });
    }
  };
  const targets = [
    ...cfg.enabled.filter((k: string) => k !== "SerpAPI"),
    ...(cfg.ollama ? ["local Ollama"] : []),
  ];
  const consent = (
    <label className="consent">
      <input
        type="checkbox"
        checked={online}
        disabled={!targets.length}
        onChange={(e) => enable(e.target.checked)}
      />
      {targets.length
        ? "Allow " +
          (page === 4
            ? "sampled images and transcript"
            : "question and tool evidence") +
          " to be sent to " +
          targets.join(" or ") +
          " for this review"
        : "Local mode · enable connections in Settings for model interpretation"}
    </label>
  );
  const send = (q: string) =>
    run(async () => {
      let x = await api("copilot/" + v + "/" + r.id, { text: q, online });
      append([...history, { ...x, q }]);
      type("");
      await refresh();
    });
  if (page === 3)
    return (
      <article>
        <h2>Ask about {r.brand}</h2>
        <p>
          The assistant can retrieve the brief, inspect evidence, compare ads,
          replay checks and simulate budgets. Each question runs against the
          selected case.
        </p>
        {consent}
        <div className="chips">
          {[
            "Explain this decision",
            ...(online
              ? [
                  "Compare ads using the evidence. Challenge the proposed booking. Cite ad IDs, distinguish historical and projected results, identify one risk and propose a controlled test with a stop rule.",
                ]
              : []),
            "Budget $500",
            "Compare ads",
            "Verify the plan",
            "Show full holds",
            "Show evidence",
          ].map((x) => (
            <button key={x} onClick={() => send(x)}>
              {x}
            </button>
          ))}
        </div>
        <form
          className="line gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            send(text);
          }}
        >
          <input
            dir="auto"
            required
            placeholder="Ask about the selected campaign…"
            value={text}
            onChange={(e) => type(e.target.value)}
          />
          <B>
            <Send />
            Ask
          </B>
        </form>
        {[...history].reverse().map((x, i) => (
          <div className="record" key={i}>
            <strong dir="auto">{x.q}</strong>
            <p>
              <Tag>{x.tool}</Tag> <small>{x.route?.join(" → ")}</small>
            </p>
            <pre dir="auto">{x.answer}</pre>
            {x.issues?.length > 0 && (
              <p className="error">{x.issues.join(", ")}</p>
            )}
          </div>
        ))}
      </article>
    );
  if (page === 4)
    return (
      <article>
        <h2>Inspect an ad</h2>
        <p>
          Preview an image or five video frames, or transcribe speech locally
          with Whisper. Optional model analysis stays separate from campaign
          decisions.
        </p>
        {consent}
        <label className="consent">
          <input
            type="checkbox"
            checked={cloudAudio}
            disabled={!cfg.enabled.includes("Groq")}
            onChange={(e) => allowAudio(e.target.checked)}
          />{" "}
          Send the audio track to Groq Whisper Turbo · otherwise use local
          Whisper
        </label>
        <div className="line wrap">
          <input
            type="file"
            accept=".mp4,.mov,.jpg,.jpeg,.png,.webp,.wav,.mp3,.m4a,.ogg,.flac,.aac,.webm"
            disabled={inspecting}
            onChange={(e) => {
              set(undefined);
              pick(e.target.files?.[0]);
            }}
          />
          <B
            disabled={!file || inspecting}
            onClick={() =>
              run(async () => {
                inspectingNow(true);
                try {
                  set(
                    await api(
                      "creative?online=" +
                        online +
                        "&cloud_audio=" +
                        cloudAudio,
                      upload(file!),
                    ),
                  );
                } finally {
                  inspectingNow(false);
                }
                await refresh();
              })
            }
          >
            <Images />
            Inspect creative
          </B>
        </div>
        <small>
          JPG, PNG, WebP, MP4, MOV, WAV, MP3, M4A, AAC, OGG, WebM or FLAC · 32
          MB · 180 seconds
        </small>
        {file && mediaUrl && (
          <div className="mt-4">
            {file.type.startsWith("audio/") ? (
              <audio
                controls
                src={mediaUrl}
                ref={(el) => {
                  player.current = el;
                }}
              />
            ) : file.type.startsWith("image/") ? (
              <img
                className="max-h-72 rounded-xl"
                alt="Creative preview"
                src={mediaUrl}
              />
            ) : (
              <video
                className="w-full max-h-80 rounded-xl bg-black"
                controls
                src={mediaUrl}
                ref={(el) => {
                  player.current = el;
                }}
              />
            )}
          </div>
        )}
        {res && (
          <>
            {player.current && (
              <p>
                Select a frame or transcript timestamp to jump to that moment.
                Samples show the creative, not viewer engagement.
              </p>
            )}
            <h2 className="mt-6">
              {res.width ? res.width + " × " + res.height : "Audio"}
              {res.duration ? "· " + res.duration.toFixed(2) + " s" : ""}
            </h2>
            <div className="frames">
              {res.frames.map((x: Obj, i: number) => (
                <button
                  type="button"
                  key={i}
                  disabled={!player.current}
                  className="text-left disabled:cursor-default"
                  onClick={() => seek(x.seconds)}
                >
                  <img src={"data:image/jpeg;base64," + x.jpeg} />
                  <small>
                    {x.seconds}s · Luma {x.brightness}
                  </small>
                </button>
              ))}
            </div>
            {res.audio && (
              <section className="record">
                <div className="line wrap">
                  <h2>Transcript</h2>
                  <Tag>{res.audio.source}</Tag>
                </div>
                {!res.audio.segments.length && <p>No speech detected.</p>}
                {res.audio.segments.map((segment: Obj, i: number) => (
                  <div className="record" key={i}>
                    <button
                      className="text-emerald-700 underline"
                      onClick={() => seek(segment.start)}
                    >
                      {segment.start}s
                      {segment.end != null ? " – " + segment.end + "s" : ""}
                    </button>
                    <p dir="auto">{segment.text}</p>
                  </div>
                ))}
              </section>
            )}
            <div className="record">
              <small>{res.route.join(" → ")}</small>
              <pre dir="auto">{res.note}</pre>
            </div>
          </>
        )}
      </article>
    );
  if (page === 6)
    return (
      <article>
        <h2>Replay the full dataset</h2>
        <p>
          Recalculate each plan and verify its arithmetic, source coverage and
          allocation limits. These checks cannot establish hidden accuracy or
          creative quality.
        </p>
        <B onClick={() => run(async () => set(await api("evaluate/" + v, {})))}>
          <RefreshCw />
          Run evaluation
        </B>
        {res && (
          <div className="record">
            <div className="val">
              {res.verified} / {res.total}
            </div>
            <Tag bad={!!res.failures.length}>{res.failures.length} flagged</Tag>
            {res.failures.map((f: Obj) => (
              <p key={f.id}>
                {f.id} · {f.issues.join(", ")}
              </p>
            ))}
          </div>
        )}
      </article>
    );
  return (
    <article>
      <h2>External market research</h2>
      <p>
        Only your query is sent to SerpAPI. Results are never included in
        historical decisions. Search requires a verified free plan with
        remaining quota.
      </p>
      {!cfg.search ? (
        <p className="notice">
          Search is disabled. Add a free SerpAPI key in Settings.
        </p>
      ) : (
        <form
          className="line gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              set(await api("research", { text, online: true }));
              await refresh();
            });
          }}
        >
          <input
            required
            placeholder="Market or competitor"
            value={text}
            onChange={(e) => type(e.target.value)}
          />
          <B>Search SerpAPI</B>
        </form>
      )}
      {res?.map((x: Obj, i: number) => (
        <div className="record" key={i}>
          <a className="link" rel="noreferrer" target="_blank" href={x.link}>
            {x.title}
            <ArrowUpRight />
          </a>
          <p>{x.snippet}</p>
        </div>
      ))}
    </article>
  );
}
function App() {
  const [page, goto] = state(0),
    [version, ver] = state(0),
    [versions, history] = state<Obj[]>([]),
    [rows, load] = state<Row[]>([]),
    [id, select] = state("case_520"),
    [cfg, config] = state<Obj>(),
    [detail, show] = state<Obj>(),
    [q, query] = state(""),
    [filter, change] = state("All decisions"),
    [error, fail] = state(""),
    [busy, working] = state(false),
    [mobile, toggle] = state(false);
  const r = rows.find((x) => x.id === id) || rows[0];
  const refresh = async () => config(await api("settings"));
  async function run(fn: () => any) {
    working(true);
    fail("");
    try {
      await fn();
    } catch (e: any) {
      fail(e.message);
    } finally {
      working(false);
    }
  }
  function go(p: number) {
    goto(p);
    toggle(false);
    fail("");
  }
  async function switchTo(v: number, initial = false) {
    let [items, h] = await Promise.all([api("overview/" + v), api("versions")]);
    history(h);
    load(items);
    select(v ? items[0]?.id : "case_520");
    ver(v);
    change("All decisions");
    query("");
    if (!initial) go(0);
  }
  effect(() => {
    run(async () => {
      await Promise.all([loadCatalog().catch(() => {}), refresh()]);
      await switchTo(0, true);
      if (location.hash === "#settings") go(8);
    });
  }, []);
  effect(() => {
    let active = true;
    show(undefined);
    if (r && (page === 0 || page === 2))
      api("plan/" + version + "/" + r.id)
        .then((x) => {
          if (active) show(x);
        })
        .catch((e) => {
          if (active) fail(e.message);
        });
    return () => {
      active = false;
    };
  }, [page, r?.id, version]);
  const open = (item: Row) => {
    select(item.id);
    go(0);
    window.scrollTo(0, 0);
  };
  const filtered = rows.filter(
    (x) =>
      (x.brand + " " + x.id + " " + human(x.objective))
        .toLowerCase()
        .includes(q.toLowerCase()) &&
      (filter === "All decisions" ||
        (filter === "Full holds"
          ? !x.count
          : filter === "Partial"
            ? x.count && x.left
            : filter === "Experiments"
              ? x.tests
              : x.objective === filter)),
  );
  const context = {
    r,
    v: version,
    cfg,
    run,
    refresh,
    versions,
    switchTo,
    page,
  };
  const captions = [
    "Choose a client brief to review your next booking.",
    "Inspect a request or select a campaign to simulate a change.",
    "Change the inputs and compare the result with the original plan.",
    "Questions answered from the active dataset.",
    "Review visual evidence before a placement decision.",
    "Import, edit and restore local datasets.",
    "Check the decision engine against the source records.",
    "Explore current context separately from historical evidence.",
    "Manage optional services and local session usage.",
  ];
  return (
    <div className={mobile ? "mobile" : ""}>
      <aside>
        <div className="logo">
          <svg width="33" height="33" viewBox="0 0 36 36">
            <path
              fill="#ff501c"
              d="M1 31 15 4h8L10 31zM15 31l9-18 11 18h-9l-2-5-2 5z"
            />
          </svg>
          AdVerdict
        </div>
        {pages.map((s, i) => {
          let Icon = icons[i];
          return (
            <div key={s}>
              {[0, 3, 5].includes(i) && (
                <h4>
                  {i === 0 ? "Workspace" : i === 3 ? "Intelligence" : "Manage"}
                </h4>
              )}
              <button
                className={i === page ? "active" : ""}
                onClick={() => go(i)}
              >
                <Icon />
                {s}
                {i === 1 && <small>{rows.length}</small>}
              </button>
            </div>
          );
        })}
        <footer>
          <div className="avatar">OA</div>
          <div>
            <b>Omar</b>
            <small>Local workspace</small>
          </div>
        </footer>
      </aside>
      <main>
        <header>
          <button
            className="hamb"
            aria-label="Menu"
            onClick={() => toggle(!mobile)}
          >
            {mobile ? <X /> : <Menu />}
          </button>
          <div className="crumb">
            Studio <ChevronRight /> <strong>{pages[page]}</strong>
          </div>
          <div className="tools">
            <span className="status">
              <i />
              {cfg?.provider === "Offline" ? "Local engine" : cfg?.provider}
            </span>
            <div className="switch">
              {version ? <Database /> : <LockKeyhole />}
              <select
                aria-label="Dataset"
                value={version}
                onChange={(e) => run(() => switchTo(+e.target.value))}
              >
                <option value={0}>Competition</option>
                {versions.map((v) => (
                  <option value={v.id} key={v.id}>
                    v{v.id} · {v.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </header>
        <div className="workspace">
          <div className="line wrap headline">
            <div>
              <h1>{page === 0 ? "Decision review" : pages[page]}</h1>
              <p>{captions[page]}</p>
            </div>
            {page === 0 && (
              <div className="flex gap-2">
                <B variant="outline" onClick={() => go(5)}>
                  <Upload />
                  Import data
                </B>
                <B onClick={() => go(2)}>
                  <FlaskConical />
                  Simulate
                </B>
              </div>
            )}
          </div>
          {error && (
            <div role="alert" className="error line">
              {error}
              <button onClick={() => fail("")}>
                <X />
              </button>
            </div>
          )}
          {busy && (
            <div className="progress">
              <RefreshCw className="animate-spin" />
              Working…
            </div>
          )}
          {r && cfg && (
            <>
              {[0, 2, 3, 5].includes(page) && (
                <div className="selector">
                  <span>Request</span>
                  <select
                    aria-label="Request"
                    value={r.id}
                    onChange={(e) => select(e.target.value)}
                  >
                    {rows.map((x, index) => (
                      <option key={x.id} value={x.id}>
                        {x.brand} · {money(x.budget)} ·{" "}
                        {objectives[x.objective]} · {x.cutoff} · #{index + 1}
                      </option>
                    ))}
                  </select>
                  {page === 0 && !version && reviewIds().length > 0 && (
                    <select
                      aria-label="Visual review queue"
                      value={reviewIds().includes(r.id) ? r.id : ""}
                      onChange={(e) => select(e.target.value)}
                    >
                      <option value="" disabled>
                        Check close matches ({reviewIds().length})
                      </option>
                      {rows
                        .filter((x) => reviewIds().includes(x.id))
                        .map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.brand} · {x.cutoff} · {money(x.budget)}
                          </option>
                        ))}
                    </select>
                  )}
                  {page === 2 && (
                    <B variant="outline" onClick={() => go(3)}>
                      <Sparkles />
                      Ask Copilot
                    </B>
                  )}
                </div>
              )}
              {page === 0 &&
                (detail?.case_id === r.id ? (
                  <DecisionDesk
                    key={version + ":" + r.id}
                    {...context}
                    d={detail}
                    api={api}
                    go={go}
                  />
                ) : (
                  !error && <p>Checking evidence…</p>
                ))}
              {page === 0 && <h2 className="mb-4">Portfolio overview</h2>}
              {page === 0 && <Overview rows={rows} go={go} open={open} />}
              {page === 1 && (
                <article className="flush">
                  <div className="line pad wrap">
                    <div className="search">
                      <Search />
                      <input
                        type="search"
                        placeholder="Search brand, objective, case ID"
                        value={q}
                        onChange={(e) => query(e.target.value)}
                      />
                    </div>
                    <select
                      value={filter}
                      onChange={(e) => change(e.target.value)}
                    >
                      {[
                        "All decisions",
                        "Full holds",
                        "Partial",
                        "Experiments",
                        ...Object.keys(objectives),
                      ].map((k) => (
                        <option key={k} value={k}>
                          {objectives[k] || k}
                        </option>
                      ))}
                    </select>
                  </div>
                  <Table rows={filtered} open={open} limit={12} />
                </article>
              )}
              {page === 2 && detail && detail.case_id === r.id && (
                <Detail
                  key={r.id}
                  data={detail}
                  run={run}
                  r={r}
                  base={String(version)}
                />
              )}
              {page === 5 && <Manager {...context} />}
              <div hidden={page !== 8}>
                <Config {...context} />
              </div>
              {[3, 4, 6, 7].includes(page) && (
                <Tools key={page + ":" + version + ":" + id} {...context} />
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
