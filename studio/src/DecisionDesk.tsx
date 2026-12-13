import { AdCard, creative, readable } from "./Campaign";
import { useState } from "react";
import {
  Download,
  Gauge,
  ArrowRight,
  ShieldCheck,
  FlaskConical,
} from "lucide-react";
import { Button } from "./button";
type RecordData = Record<string, any>;
const usd = (n: number) =>
  n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
const label = (s: string) => s.replaceAll("_", " ");
const place = (x: RecordData) => x.scope.scope_id;
const same = (a: RecordData, b: RecordData) =>
  a.ad_variant_id === b.ad_variant_id && place(a) === place(b);
function projection(plan: RecordData) {
  const buys = plan.allocations_json;
  if (!buys.length) return null;
  let total = 0;
  for (const a of buys) {
    const m = plan.decision_metrics_json.find((m: RecordData) =>
      same(a, m),
    )?.primary;
    if (
      m?.status !== "projected" ||
      m.booking_usd !== a.allocation_usd ||
      !Number.isFinite(m.projected_outcomes)
    )
      return null;
    total += m.projected_outcomes;
  }
  return total;
}
function breakdown(plan: RecordData, r: RecordData, v: number) {
  const refs: RecordData[] = plan.evidence_refs_json;
  return plan.decision_metrics_json
    .map((m: RecordData) => {
      const ad = m.ad_variant_id,
        scope = place(m);
      const buy = plan.allocations_json.find((a: RecordData) => same(a, m));
      const deliveries = refs
        .filter(
          (x) =>
            x.source_id.startsWith("delivery_") &&
            x.detail.startsWith(ad + " in " + scope + ":") &&
            (!plan.decision_metrics_json.some(
              (other: RecordData) => other !== m && same(m, other),
            ) ||
              Number(x.detail.split(": $")[1]?.split(",")[0]) === m.spend_usd),
        )
        .map((x) => x.source_id);
      const trace = plan.trace.find((t: RecordData) =>
        v
          ? t.deliveries[0] === ad && t.deliveries[1] === scope
          : t.deliveries.some((id: string) => deliveries.includes(id)),
      );
      const { primary: p, secondary: s } = m;
      const reason =
        trace?.reason?.join(" · ") ||
        (s?.meets_limit === false ? "Outside limit" : "No allocation");
      const market = v
        ? scope
        : refs.find((x) => x.source_id === scope)?.detail.split(",")[0] ||
          scope;
      return {
        ad,
        metric: m,
        perception: trace?.perception,
        market,
        scope,
        action: buy ? "Fund " + usd(buy.allocation_usd) : reason,
        funded: !!buy,
        source: deliveries.join(", "),
        history:
          m.spend_usd == null
            ? "Spend unavailable"
            : usd(m.spend_usd) +
              " spent · " +
              (m.qualifying_outcomes ?? "—") +
              " outcomes",
        primary:
          p?.value == null
            ? "Unavailable"
            : p.status === "projected" && p.booking_usd != null
              ? (p.unit === "USD" ? usd(p.value) : p.value) +
                " projected at " +
                usd(p.booking_usd)
              : (p.unit === "USD" ? usd(p.value) : p.value + " " + p.unit) +
                " · " +
                p.status,
        risk:
          s?.status === "partial_window"
            ? s.best_case_pct + "–" + s.worst_case_pct + "% · pending"
            : s?.value == null
              ? s?.status || "Unavailable"
              : s.value +
                "%" +
                (s.denominator
                  ? " (" + s.numerator + "/" + s.denominator + ")"
                  : ""),
        failed: s?.meets_limit === false,
      };
    })
    .sort(
      (a: RecordData, b: RecordData) => Number(b.funded) - Number(a.funded),
    );
}
function summary(d: RecordData) {
  return (
    d.allocations_json
      .map(
        (a: RecordData) =>
          a.ad_variant_id + " · " + place(a) + " · " + usd(a.allocation_usd),
      )
      .join(" / ") || "Hold all spend"
  );
}
function download(title: string, body: string) {
  const html = document.implementation.createHTMLDocument(title);
  const h = html.createElement("h1"),
    pre = html.createElement("pre");
  h.textContent = title;
  pre.textContent = body;
  html.body.append(h, pre);
  const style = html.createElement("style");
  style.textContent =
    "body{max-width:820px;margin:5% auto;padding:20px;color:#123f34;font:16px system-ui}h1{border-bottom:4px solid #9aca60;padding-bottom:20px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:16px/1.6 system-ui;color:#253e38}";
  html.head.append(style);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(
      ['<!doctype html><meta charset="utf-8">', html.documentElement.outerHTML],
      { type: "text/html" },
    ),
  );
  a.download = title + ".html";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
export function DecisionDesk({ r, d, v, api, go, run }: RecordData) {
  const [trials, setTrials] = useState<RecordData[]>([]);
  const [pending, setPending] = useState(false);
  const rows = breakdown(d, r, v);
  const excluded = (x: RecordData) =>
    !v && !x.funded && creative(x.ad, false, x.scope).market?.eligible === 0;
  const candidates = rows.filter((x: RecordData) => !excluded(x));
  const outside = rows.filter(excluded);
  const markets = [
    ...new Set(
      candidates
        .filter(
          (x: RecordData) =>
            !v && creative(x.ad, false, x.scope).market?.eligible === 1,
        )
        .map((x: RecordData) => x.market),
    ),
  ].join(", ");
  const predicted = projection(d);
  const simple = (s: string) => readable(s, !!v);
  const friendly = (plan: RecordData) =>
    plan.allocations_json
      .map((a: RecordData) => {
        const c = creative(a.ad_variant_id, !!v, place(a), plan);
        return (
          c.name +
          " · " +
          c.format +
          " · " +
          c.region +
          " · " +
          usd(a.allocation_usd)
        );
      })
      .join(" / ") || "No placements funded";
  const goal =
    (
      {
        max_confirmed_outcomes: "Outcome volume",
        cost_per_outcome: "Cost per outcome",
        net_value: "Net value",
      } as Record<string, string>
    )[r.objective] || label(r.objective);
  const orders = /first.*order/i.test(d.question);
  const alternative = rows.find(
    (x: RecordData) =>
      !x.funded &&
      x.action === "No allocation" &&
      x.metric.primary.status === "projected" &&
      x.metric.primary.booking_usd <= r.budget &&
      x.metric.secondary.meets_limit === true,
  );
  const unit = orders ? "orders" : "outcomes";
  const rule = label(r.metric) + " " + r.op + " " + r.limit + "%";
  const booked = r.budget - d.unallocated_budget_usd;
  const title = d.issues.length
    ? "Review before funding"
    : !d.allocations_json.length
      ? "Hold the full budget"
      : "Fund " +
        usd(booked) +
        " across " +
        d.allocations_json.length +
        " placement" +
        (d.allocations_json.length === 1 ? "" : "s");
  const next = d.creative_recommendations_json.map(
    (x: RecordData) => x.ad_variant_id + " · " + x.proposed_change,
  );
  const plans = d.comparisons_json.map((x: RecordData) => {
    if (x.status === "analyzed") return "Completed comparison · " + x.finding;
    const gates = [
      x.fits_budget === false ? "budget" : null,
      x.fits_deadline === false ? "deadline" : null,
      x.fits_roster === false ? "audience size" : null,
    ].filter(Boolean);
    return [
      "Proposed test · " + x.arms.join(" vs "),
      "Change only " +
        x.varied.join(", ") +
        ". Keep fixed: " +
        x.held_fixed.join(", ") +
        ".",
      x.estimated_cost_usd != null
        ? usd(x.estimated_cost_usd) +
          " required / " +
          usd(x.available_for_test_usd) +
          " available."
        : null,
      x.result_date ? "Results due " + x.result_date + "." : null,
      gates.length ? "Blocked by " + gates.join(", ") + "." : null,
      x.decision_rule,
    ]
      .filter(Boolean)
      .join(" ");
  });
  const actions = v
    ? rows
        .filter((x: RecordData) => !x.funded)
        .map((x: RecordData) => {
          const step = x.action.includes("Unpublished")
            ? "Wait for the report and rerun with a later cutoff."
            : x.failed
              ? "Investigate failures before increasing spend."
              : x.action.includes("Ineligible")
                ? "Confirm placement eligibility before reconsidering."
                : x.action.includes("Insufficient")
                  ? "Collect more confirmed outcomes."
                  : null;
          return step ? x.ad + " · " + x.scope + " — " + step : null;
        })
        .filter(Boolean)
    : [];
  if (v && booked > 0 && d.unallocated_budget_usd > 0)
    actions.unshift(
      "Keep " +
        usd(d.unallocated_budget_usd) +
        " open. Check whether the funded placements can accept a higher cap before increasing the campaign budget.",
    );
  const test = () =>
    run(async () => {
      setPending(true);
      try {
        const base = {
          budget: r.budget,
          limit: r.limit,
          minimum: 0,
          cutoff: r.cutoff,
        };
        const input = [
          { name: "Cut 25%", budget: Math.round(r.budget * 75) / 100 },
          {
            name: "Add 25%",
            budget: Math.min(1e8, Math.round(r.budget * 125) / 100),
          },
          {
            name: "Tighter limit",
            limit: Math.max(
              0,
              Math.min(100, r.limit + (r.op.includes(">") ? 1 : -1)),
            ),
          },
        ];
        const scenarios: RecordData[] = [{ name: "Current", ...base, plan: d }];
        for (const { name, ...patch } of input) {
          const params = { ...base, ...patch };
          if (
            (params.budget === base.budget && params.limit === base.limit) ||
            params.budget <= 0
          )
            continue;
          scenarios.push({
            name,
            ...params,
            plan: await api("plan/" + v + "/" + r.id, params),
          });
        }
        setTrials(scenarios);
      } finally {
        setPending(false);
      }
    });
  const describe = (x: RecordData) => {
    const value = projection(x.plan);
    return (
      friendly(x.plan) +
      " · " +
      usd(x.plan.unallocated_budget_usd) +
      " open" +
      (value == null ? "" : " · " + value + " projected outcomes") +
      (x.plan.issues.length ? " · Review required" : "")
    );
  };
  const takeaways = trials
    .slice(1)
    .map((x) => {
      if (x.plan.issues.length || d.issues.length)
        return x.name + " requires review.";
      if (summary(x.plan) === summary(d))
        return x.name === "Add 25%"
          ? "An extra " +
              usd(x.budget - r.budget) +
              " leaves the booking unchanged."
          : x.name + " keeps the same booking.";
      const newCount = projection(x.plan);
      const delta =
        newCount != null && predicted != null ? newCount - predicted : null;
      return (
        x.name +
        " changes the plan" +
        (delta == null
          ? "."
          : delta === 0
            ? " with the same projected volume."
            : " by " +
              Math.abs(delta) +
              (delta > 0 ? " more" : " fewer") +
              " projected outcomes.")
      );
    })
    .join(" ");
  const exportBrief = () =>
    download(
      r.brand + " — " + r.id,
      [
        "ADVERDICT   /   Decision brief     •     " +
          r.cutoff +
          "     •     " +
          (v ? "Dataset v" + v : "Competition"),
        d.question,
        title +
          "   /   " +
          usd(r.budget) +
          " budget   /   " +
          usd(d.unallocated_budget_usd) +
          " open",
        friendly(d),
        ...d.issues,
        simple(d.rationale),
        ...actions,
        "PLACEMENTS   /   " + label(r.objective) + "   /   " + rule,
        ...rows.map((x: RecordData) =>
          [
            x.ad + " · " + x.scope + " · " + x.market + " — " + x.action,
            x.history + "   /   " + x.primary + "   /   " + x.risk,
            x.source,
          ]
            .filter(Boolean)
            .join("\n"),
        ),
        ...(trials.length
          ? [
              "BUDGET & LIMIT SCENARIOS",
              takeaways,
              ...trials.map(
                (x) =>
                  x.name +
                  "   /   " +
                  usd(x.budget) +
                  "   /   " +
                  x.limit +
                  "%\n" +
                  describe(x) +
                  "\n" +
                  simple(x.plan.rationale),
              ),
            ]
          : []),
        ...next,
        ...plans,
        "SOURCES",
        ...d.evidence_refs_json.map(
          (x: RecordData) => x.source_id + " — " + x.detail,
        ),
      ].join("\n\n"),
    );
  const strategy = d.trace.find((t: RecordData) => t.strategy)?.strategy;
  const review = d.trace.some((t: RecordData) => t.perception?.review);
  const assets = d.trace.reduce(
    (sum: number, t: RecordData) => sum + (t.perception?.samples || 0),
    0,
  );
  const jump = (name: string) => {
    const target = document.getElementById(name);
    if (target instanceof HTMLDetailsElement) target.open = true;
    target?.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  return (
    <article className="desk" id="plan">
      <nav className="reviewNav">
        <strong>
          <i />
          {r.brand}
        </strong>
        <div>
          {["Plan", "Evidence", "Creative", "Verify", "Method"].map(
            (name, i) => (
              <button key={name} onClick={() => jump(name.toLowerCase())}>
                <span>{i + 1}</span>
                {name}
              </button>
            ),
          )}
        </div>
        <small>{strategy ? "Local AI" : "Local analysis"}</small>
      </nav>
      <section className="deskTop">
        <div>
          <div className="deskKicker">
            {goal} · {r.cutoff}
          </div>
          <h2>
            {d.issues.length
              ? "Check this plan."
              : booked > 0
                ? "Book " + usd(booked) + "."
                : "Hold " + usd(r.budget) + "."}
            <br />
            <span>
              {booked > 0
                ? "Leave " + usd(d.unallocated_budget_usd) + " open."
                : "Review the evidence."}
            </span>
          </h2>
          <div>{friendly(d)}</div>
        </div>
        <div className="deskFigures">
          <div>
            <small>Budget</small>
            <strong>{usd(r.budget)}</strong>
          </div>
          <div>
            <small>
              {predicted != null
                ? orders
                  ? "Projected orders"
                  : "Projected outcomes"
                : "Funded placements"}
            </small>
            <strong>{predicted ?? d.allocations_json.length}</strong>
          </div>
          <div className="ribbon">
            <div className="line">
              <small>Booked · {usd(booked)}</small>
              <small>Open · {usd(d.unallocated_budget_usd)}</small>
            </div>
            <div className="rail">
              <i
                style={{
                  width: (r.budget ? (100 * booked) / r.budget : 0) + "%",
                }}
              />
            </div>
          </div>
        </div>
      </section>
      <div className="deskBody">
        {review && (
          <div className="reviewNote">
            Close visual match. Check the sampled creative against the client
            requirement before booking.
          </div>
        )}
        <div className="line wrap">
          <h2>Why this plan?</h2>
          <small>
            {d.issues.length ? (
              d.issues.join(" · ")
            ) : (
              <span className="inline-flex items-center gap-1">
                <ShieldCheck />
                Plan checks passed
              </span>
            )}
          </small>
        </div>
        <p>
          {predicted != null &&
          r.objective === "max_confirmed_outcomes" &&
          d.allocations_json.length === 1 &&
          !d.issues.length
            ? "The goal is to maximize " +
              unit +
              ". The " +
              usd(booked) +
              " booking is projected to deliver " +
              predicted +
              " " +
              unit +
              (alternative
                ? " versus " +
                  alternative.metric.primary.projected_outcomes +
                  " for the " +
                  usd(alternative.metric.primary.booking_usd) +
                  " option"
                : "") +
              ". " +
              (/no partial blocks/i.test(d.question)
                ? "Only one full booking is allowed."
                : "")
            : simple(d.rationale)}
        </p>
        {actions.length > 0 && (
          <section className="trialBox">
            <h2>Next steps</h2>
            {actions.map((a: string, i: number) => (
              <p key={i}>{a}</p>
            ))}
          </section>
        )}
        <div className="flex flex-wrap gap-2 mt-5">
          <Button disabled={pending} onClick={test}>
            <Gauge />
            {pending ? "Checking…" : "Stress test plan"}
          </Button>
          <Button variant="outline" onClick={exportBrief}>
            <Download />
            Download brief
          </Button>
          <Button variant="outline" onClick={() => go(2)}>
            Custom simulation <ArrowRight />
          </Button>
          <Button variant="outline" onClick={() => go(4)}>
            <FlaskConical />
            Review creative
          </Button>
        </div>
        {!trials.length ? (
          <small className="block mt-3">
            Compare ±25% budget and a tighter limit locally. No ad spend is
            changed.
          </small>
        ) : (
          <section className="trialBox">
            <h2>Where does the decision change?</h2>
            <p>{takeaways}</p>
            {trials.map((x) => (
              <details key={x.name}>
                <summary>
                  <b>
                    {x.name} · {usd(x.budget)} · {x.limit}%
                  </b>{" "}
                  — {describe(x)}
                </summary>
                <p>{simple(x.plan.rationale)}</p>
                {x.plan.issues.join(" · ")}
              </details>
            ))}
            <small>
              Each scenario changes one input. The downloaded brief includes
              these results.
            </small>
          </section>
        )}
        <div id="creative" />
        {outside.length > 0 && (
          <h2 className="mt-5">
            Placements under review{markets ? " · " + markets : ""}
          </h2>
        )}
        {candidates.map((x: RecordData, i: number) => (
          <AdCard
            key={"candidate" + i}
            x={x}
            plan={d}
            local={!!v}
            objective={goal}
            orders={orders}
            rule={rule}
          />
        ))}
        {outside.length > 0 && (
          <section className="mt-6">
            <h2>Outside this request · Historical results only</h2>
            <p>
              These placements cannot receive this budget, even if their past
              results were stronger.
            </p>
            {outside.map((x: RecordData, i: number) => (
              <AdCard
                key={"outside" + i}
                x={x}
                plan={d}
                local={false}
                objective={goal}
                orders={orders}
                rule={rule}
                earlier={candidates.find((a: RecordData) => a.ad === x.ad)}
              />
            ))}
          </section>
        )}
        <details id="evidence">
          <summary>View plan evidence</summary>
          <b>{r.id}</b>
          <p>{d.question}</p>
          <p>{d.rationale}</p>
          {d.evidence_refs_json.map((a: RecordData, i: number) => (
            <div key={i}>
              {a.source_id} — {a.detail}
            </div>
          ))}
        </details>
        {next.concat(plans).length > 0 && (
          <details>
            <summary>Creative changes & comparisons</summary>
            {next.concat(plans).map((s: string, i: number) => (
              <p key={i}>{simple(s)}</p>
            ))}
          </details>
        )}
        <section id="verify" className="reviewChecks">
          <div className="line wrap">
            <h2>Verification</h2>
            <b>{d.issues.length ? "Needs review" : "Plan checks passed"}</b>
          </div>
          <p>{d.verification}</p>
          <small>
            {d.issues.join(" · ") ||
              "Checks cover source records and calculations. Visual interpretations still need judgment."}
          </small>
        </section>
        <section id="method" className="method">
          <div className="deskKicker">Method</div>
          <h2>How we reached this decision.</h2>
          <div className="methodGrid">
            {[
              [
                "Retrieve",
                strategy
                  ? "MiniLM selected a passage from the client brief."
                  : "Read the imported placements.",
                strategy?.brief_evidence
                  ?.replaceAll("**", "")
                  .replace(/^- /, "") || r.brand,
              ],
              [
                "Inspect",
                strategy
                  ? assets +
                    " image and video samples reviewed across deliveries."
                  : "Read supplied performance records.",
                strategy
                  ? "CLIP ranks visual matches. RapidOCR extracts visible text."
                  : "Imported rows use their own copy and regions.",
              ],
              [
                "Allocate",
                usd(booked) + " of " + usd(r.budget) + " booked.",
                rule,
              ],
              [
                "Verify",
                d.evidence_refs_json.length + " sources cited.",
                d.issues.length
                  ? d.issues.join(" · ")
                  : "Replay the request in Evaluation to check the result.",
              ],
            ].map(([name, hint, body], i) => (
              <div key={name}>
                <small>
                  0{i + 1} / {name}
                </small>
                <b>{hint}</b>
                <p>{body}</p>
              </div>
            ))}
          </div>
          <button onClick={() => jump("plan")}>↑ Back to plan</button>
        </section>
      </div>
    </article>
  );
}
