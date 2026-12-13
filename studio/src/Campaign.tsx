import { useState } from "react";
type Obj = Record<string, any>;
let catalog: Obj = { ads: {}, markets: {}, reports: {} };
export async function loadCatalog() {
  const result = await fetch("/campaigns/catalog.json");
  if (result.ok) catalog = await result.json();
}
export function reviewIds(): string[] {
  return catalog.reviews || [];
}
const tidy = (s: string) => s.replace(/[_-]/g, " ").replace(/\s+/g, " ").trim();
export function creative(
  id: string,
  local: boolean,
  scope?: string,
  plan?: Obj,
) {
  const item = local ? undefined : catalog.ads[id];
  const files: string[] = item?.media || [];
  const copy: string =
    item?.ad_copy ||
    (local
      ? plan?.evidence_refs_json
          .find((x: Obj) => x.source_id === id + " · " + scope)
          ?.detail.replace(/^.*?Cap \$[\d.]+\. /, "")
      : "") ||
    "";
  const format =
    files.length > 1
      ? "Gallery"
      : files[0]?.endsWith(".mp4")
        ? "Video"
        : files.length
          ? "Image"
          : local
            ? "Imported ad"
            : "Ad copy";
  const stem = files[0]
    ?.split("/")
    .pop()
    ?.replace(/-\d{9,}.*$/, "")
    .replace(/\.[^.]+$/, "");
  const caption = copy.length > 52 ? copy.slice(0, 49).trim() + "…" : copy;
  const raw = stem ? tidy(stem) : caption || (local ? id : "Campaign creative");
  const name = raw.charAt(0).toUpperCase() + raw.slice(1);
  const market = local ? null : catalog.markets[scope || ""];
  return {
    name,
    format,
    files,
    copy,
    market,
    cta: item?.cta,
    brand: item?.brand,
    region: market?.region || (local ? scope : "Placement"),
  };
}
export function readable(s: string, local: boolean) {
  if (local) return s;
  return s.replace(/\b(ad|scope|delivery|case)_\d+\b/g, (id) => {
    if (id.startsWith("ad_")) {
      const c = creative(id, false);
      return c.name + " (" + c.format.toLowerCase() + ")";
    }
    if (id.startsWith("scope_"))
      return catalog.markets[id]?.region || "placement";
    return id.startsWith("case_") ? "this request" : "delivery report";
  });
}
const count = (n: number) => n.toLocaleString("en-US");
function Preview({ c }: Obj) {
  const [index, setIndex] = useState(0);
  const url = c.files[index];
  if (!url)
    return (
      <div className="copyTile">
        <strong>{c.brand || "Campaign copy"}</strong>
        <div dir="auto">{c.copy || c.name}</div>
        {c.cta && <b>{c.cta}</b>}
      </div>
    );
  if (url.endsWith(".mp4"))
    return (
      <video
        aria-label={c.name}
        controls
        playsInline
        preload="metadata"
        src={url + "#t=0.1"}
      />
    );
  return (
    <div className="gallery">
      <a href={url} target="_blank" rel="noreferrer">
        <img loading="lazy" alt={c.name} src={url} />
      </a>
      {c.files.length > 1 && (
        <div className="line">
          <button
            aria-label="Previous image"
            onClick={() =>
              setIndex((index + c.files.length - 1) % c.files.length)
            }
          >
            ←
          </button>
          {index + 1} / {c.files.length}
          <button
            aria-label="Next image"
            onClick={() => setIndex((index + 1) % c.files.length)}
          >
            →
          </button>
        </div>
      )}
    </div>
  );
}
export function AdCard({
  x,
  plan,
  local,
  rule,
  objective,
  orders,
  earlier,
}: Obj) {
  const c = creative(x.ad, local, x.scope, plan),
    m = c.market;
  const reports = x.source
    ? x.source
        .split(", ")
        .map((id: string) => catalog.reports[id])
        .filter(
          (a: Obj) => !local && a?.scope_id === x.scope && a.ad_id === x.ad,
        )
    : [];
  const sum = (key: string) =>
    count(reports.reduce((n: number, a: Obj) => n + a[key], 0));
  const result = x.metric.qualifying_outcomes;
  const spend = x.metric.spend_usd;
  const publishes =
    !local && /first campaign is verified as published/i.test(plan.question);
  const requirement = local
    ? null
    : plan.question.match(
        /Placement approval requires the shipped creative to use ([^.]+)/i,
      )?.[1];
  const mismatch = x.action.includes("creative misses placement requirement");
  const stats = [
    ...(reports.length
      ? [
          ["Impressions", sum("impressions")],
          ["Clicks", sum("clicks")],
        ]
      : []),
    [
      publishes
        ? "First campaigns published"
        : orders
          ? "Confirmed orders"
          : "Confirmed outcomes",
      result == null ? "Pending" : count(result),
    ],
    [
      publishes
        ? "Cost per first publish"
        : orders
          ? "Cost per order"
          : "Cost per outcome",
      result > 0 && spend != null ? "$" + (spend / result).toFixed(2) : "—",
    ],
  ];
  const shared = earlier && c.files.length > 0;
  const message = x.funded
    ? x.action
    : m?.eligible === 0
      ? "Outside approved placement"
      : x.action === "No allocation"
        ? "Not selected"
        : readable(x.action, local);
  return (
    <section className={"adCard " + (x.funded ? "approved" : "")}>
      <div className="mediaSlot">
        {shared ? (
          <div className="copyTile">
            <strong>{c.region}</strong>
            <span>
              Same {c.format.toLowerCase()} as {earlier.market}. Separate
              placement and results.
            </span>
            <b>No budget allocated</b>
          </div>
        ) : (
          <Preview c={c} />
        )}
      </div>
      <div className="adInfo">
        <div className="line wrap">
          <small>
            {c.brand ? c.brand + " · " : ""}
            {c.format}
          </small>
          <b className={x.funded ? "deskFund" : "holdLabel"}>{message}</b>
        </div>
        <h3>{local ? c.name : <>Creative · “{c.name}”</>}</h3>
        {!shared && c.files.length > 0 && c.copy && (
          <div className="adCopy" dir="auto">
            <b>Ad copy</b> “{c.copy}”
          </div>
        )}
        {requirement && (mismatch || x.funded) && (
          <div className={mismatch ? "deskFail" : "text-emerald-800"}>
            <b>
              {mismatch
                ? "Missing required creative"
                : "Matches client requirement"}
            </b>{" "}
            · {requirement}
          </div>
        )}
        <div className="geo">
          {[c.region, m?.country].filter(Boolean).join(", ")}{" "}
          {m &&
            " · " +
              [
                m.channel
                  ? tidy(m.channel).replace(/\b\w/g, (k) => k.toUpperCase())
                  : m.platform,
                m.os,
                m.age_band,
              ]
                .filter(Boolean)
                .join(" · ")}
        </div>
        {m && <div className="audience">{m.audience}</div>}
        <small className="block mt-3">
          Historical performance{" "}
          {spend != null && " · $" + spend.toFixed(2) + " spent"}
        </small>
        <div className="adStats">
          {stats.map(([k, value]) => (
            <div key={k}>
              <small>{k}</small>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
        <div className="outcomeLine">
          {m?.eligible !== 0 && (
            <span>
              {objective} · <b>{x.primary}</b>
            </span>
          )}
          <span className={x.failed ? "deskFail" : ""}>
            {rule} · <b>{x.risk}</b>
          </span>
        </div>
        {x.perception?.timestamp_ms != null &&
          !shared &&
          c.format === "Video" && (
            <button
              className="seekFrame"
              onClick={(e) => {
                const v = e.currentTarget
                  .closest("section")
                  ?.querySelector("video");
                if (v) {
                  v.pause();
                  v.currentTime = x.perception.timestamp_ms / 1000;
                  v.scrollIntoView({ block: "nearest" });
                }
              }}
            >
              ▶ Inspect sampled frame ·{" "}
              {(x.perception.timestamp_ms / 1000).toFixed(2)}s
            </button>
          )}
        <details>
          <summary>View evidence</summary>
          <p>
            {x.ad} · {x.scope} · {x.source} · {x.history}
          </p>
          {x.perception && (
            <p>
              Local analysis · {x.perception.samples} visual samples.{" "}
              {x.perception.criterion}{" "}
              {x.perception.critic?.subject &&
                "Contrast check · " + x.perception.critic.subject}{" "}
              {x.perception.review &&
                "Close match — manual inspection recommended."}{" "}
              {x.perception.suitability &&
                "Suitability hold · " + x.perception.suitability}
            </p>
          )}
          <p dir="auto">
            {c.copy} {c.cta}
          </p>
          {plan.evidence_refs_json
            .filter((a: Obj) =>
              [x.ad, x.scope, ...x.source.split(", ")].includes(a.source_id),
            )
            .map((a: Obj, i: number) => (
              <div key={i}>
                {a.source_id} — {a.detail}
              </div>
            ))}
        </details>
      </div>
    </section>
  );
}
