import { useEffect, useState } from "react";
import { api } from "../api";

const GEARS = [
  { value: "block", label: "禁止档", desc: "灯亮收口必须失败（JAM_FINISH_BLOCKED），作业留开打中/卡纸类" },
  { value: "force", label: "强制档", desc: "灯亮强制完成（JAM_FINISH_FORCED），已完成且灯/纸道/事记留解释" },
];

function ChannelCard({ title, tone, children }) {
  return (
    <section className={`channel-card ${tone || ""}`}>
      <h4>{title}</h4>
      <div className="channel-body">{children}</div>
    </section>
  );
}

function Kv({ k, v }) {
  return (
    <p className="kv">
      <span className="kv-k">{k}</span>
      <span className="kv-v">{v === "" || v === null || v === undefined ? "—" : String(v)}</span>
    </p>
  );
}

export default function Closeout() {
  const [state, setState] = useState(null);
  const [paper, setPaper] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [heads, setHeads] = useState([]);
  const [evidence, setEvidence] = useState(null);
  const [evidenceId, setEvidenceId] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    target_title: "jam-block-yi",
    target_head: "head-a",
    target_pages: 4,
    peer_title: "jam-block-jia",
    peer_head: "head-b",
    peer_pages: 2,
    jam: true,
  });

  async function refreshAll() {
    const [st, pp, jj, hh] = await Promise.all([
      api.closeoutState(), api.paper(), api.jobs(), api.heads(),
    ]);
    setState(st);
    setPaper(pp);
    setJobs(jj);
    setHeads(hh);
  }

  async function loadEvidence(id) {
    setEvidenceId(id);
    try {
      setEvidence(await api.closeoutEvidence(id));
    } catch (e) {
      setErr(e.message);
    }
  }

  useEffect(() => {
    refreshAll()
      .then(() => {
        const active = [];
        api.jobs().then((jj) => {
          const first = jj.find((j) => j.status === "开打中");
          if (first) loadEvidence(first.id);
        });
      })
      .catch((e) => setErr(e.message));
  }, []);

  async function pickGear(mode) {
    setErr("");
    try {
      const next = await api.setCloseoutMode(mode);
      setState(next);
      setMsg(`口拨已切到「${next.label}」`);
    } catch (e) {
      setErr(e.message);
    }
  }

  async function buildScenario(e) {
    e?.preventDefault();
    setErr("");
    setMsg("");
    setBusy(true);
    try {
      const body = {
        ...form,
        target_pages: Number(form.target_pages),
        peer_pages: Number(form.peer_pages),
        gear: state?.mode || "block",
        peer_title: form.peer_title.trim() || null,
      };
      const sc = await api.buildJamFinishScenario(body);
      setMsg(`场景已搭：${sc.target.title}#${sc.target.id} 开打中且灯亮（gear=${sc.policy.jam_finish_mode}）`);
      await refreshAll();
      await loadEvidence(sc.target.id);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  async function finish(id) {
    setErr("");
    setMsg("");
    setBusy(true);
    try {
      const data = await api.finish(id);
      const adj = data?.["裁决"];
      setMsg(
        adj?.code === "JAM_FINISH_FORCED"
          ? `作业#${id} 强制完成：${adj.code}；灯仍亮，纸道/事记已留痕`
          : `作业#${id} 收口完成：${adj?.code || "JOB_FINISHED"}`,
      );
      await refreshAll();
      await loadEvidence(id);
    } catch (ex) {
      setErr(`作业#${id} 收口被拒：${ex.message}`);
      await refreshAll();
      if (evidenceId) await loadEvidence(evidenceId).catch(() => {});
    } finally {
      setBusy(false);
    }
  }

  const lampOn = !!(paper && paper.jammed);
  const mode = state?.mode || "block";
  const activeJobs = jobs.filter((j) => j.status === "开打中");
  const ev = evidence;
  const seam = ev?.["合缝"];

  return (
    <>
      <h2>收口裁决</h2>
      <p className="lead">
        收口栏旁的未清卡收口选择：两档互斥（同一时刻只有一个拨档当真）。
        灯亮时禁止档必须失败；强制档允许完成但灯与纸道必须给出可核解释。
      </p>

      <div className="panel">
        <div className="dial-head">
          <strong>口拨开关（持久化于策略）</strong>
          <span className={`tag ${lampOn ? "bad" : "ok"}`}>
            卡纸灯：{lampOn ? `亮 · ${paper?.lamp_code || "JAM_LAMP_ON"}` : "灭"}
          </span>
        </div>
        <div className="dial" role="radiogroup" aria-label="收口裁决档位">
          {GEARS.map((g) => (
            <button
              key={g.value}
              type="button"
              role="radio"
              aria-checked={mode === g.value}
              className={mode === g.value ? "dial-btn active" : "dial-btn"}
              onClick={() => pickGear(g.value)}
            >
              <span className="dial-label">{g.label}</span>
              <span className="dial-hint">{g.desc}</span>
            </button>
          ))}
        </div>
        {msg && <p className="okmsg">{msg}</p>}
        {err && <p className="msg">{err}</p>}
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>
          搭灯亮试验场景（验收夹具同一接线口 POST /api/收口试验/搭建）
        </h3>
        <form className="row" onSubmit={buildScenario}>
          <label>
            目标作业标题
            <input
              value={form.target_title}
              onChange={(e) => setForm({ ...form, target_title: e.target.value })}
              required
            />
          </label>
          <label>
            目标机头
            <select value={form.target_head} onChange={(e) => setForm({ ...form, target_head: e.target.value })}>
              {heads.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.id} · {h.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            页数
            <input
              type="number" min={1} style={{ width: 80 }}
              value={form.target_pages}
              onChange={(e) => setForm({ ...form, target_pages: e.target.value })}
            />
          </label>
          <label>
            邻机作业（甲，可留空）
            <input
              value={form.peer_title}
              onChange={(e) => setForm({ ...form, peer_title: e.target.value })}
              placeholder="jam-block-jia"
            />
          </label>
          <label>
            邻机头
            <select value={form.peer_head} onChange={(e) => setForm({ ...form, peer_head: e.target.value })}>
              {heads.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.id} · {h.name}
                </option>
              ))}
            </select>
          </label>
          <label className="check-label">
            <input
              type="checkbox"
              checked={form.jam}
              onChange={(e) => setForm({ ...form, jam: e.target.checked })}
            />
            搭成卡纸灯亮
          </label>
          <button type="submit" disabled={busy}>
            {busy ? "处理中…" : "搭建场景"}
          </button>
        </form>
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>收口栏 · 开打中作业</h3>
        <table>
          <thead>
            <tr>
              <th>编号</th><th>标题</th><th>机头</th><th>状态/备注</th><th>证据</th><th>完成</th>
            </tr>
          </thead>
          <tbody>
            {activeJobs.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.title}</td>
                <td>{j.head_id}</td>
                <td>
                  {j.status}
                  {lampOn && <span className="tag bad" style={{ marginLeft: 6 }}>灯亮</span>}
                  <div className="cell-note">{j.note}</div>
                </td>
                <td>
                  <button type="button" className="ghost" onClick={() => loadEvidence(j.id)}>
                    并排对账
                  </button>
                </td>
                <td>
                  <button type="button" disabled={busy} onClick={() => finish(j.id)}>
                    点完成
                  </button>
                </td>
              </tr>
            ))}
            {!activeJobs.length && (
              <tr><td colSpan={6}>当前没有开打中作业；可在上方搭建灯亮场景，或去「开打手」正常开打。</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <div className="evidence-head">
          <h3 style={{ margin: 0, fontFamily: "var(--display)" }}>
            六栏并排可核{evidenceId ? ` · 作业#${evidenceId}` : ""}
          </h3>
          <button type="button" className="ghost" onClick={() => evidenceId && loadEvidence(evidenceId)}>
            刷新对账
          </button>
        </div>
        {ev ? (
          <div className="evidence-grid">
            <ChannelCard title="① 收口栏（裁决档 / 作业）" tone="col-bar">
              <Kv k="裁决档" v={`${ev["收口栏"]?.gear} · ${ev["收口栏"]?.gear_label || ""}`} />
              <Kv k="作业号" v={ev["作业终态"]?.id} />
              <Kv k="作业标题" v={ev["作业终态"]?.title} />
              <Kv k="作业终态" v={ev["作业终态"]?.status} />
              <Kv k="备注" v={ev["作业终态"]?.note} />
            </ChannelCard>
            <ChannelCard title="② 卡纸灯" tone={ev["卡纸灯"]?.jammed ? "col-lamp-on" : "col-lamp-off"}>
              <Kv k="灯" v={ev["卡纸灯"]?.jammed ? "亮（未熄）" : "灭"} />
              <Kv k="灯码" v={ev["卡纸灯"]?.lamp_code} />
              <Kv k="说明" v={ev["卡纸灯"]?.note} />
            </ChannelCard>
            <ChannelCard title="③ 纸道旁读" tone="col-path">
              <Kv k="卡纸" v={ev["纸道旁读"]?.jammed ? "是" : "否"} />
              <Kv k="在途张" v={ev["纸道旁读"]?.sheet_in_path ? "有" : "无"} />
              <Kv k="说明" v={ev["纸道旁读"]?.note} />
            </ChannelCard>
            <ChannelCard title="④ 作业终态" tone="col-final">
              <Kv k="状态" v={ev["作业终态"]?.status} />
              <Kv k="机头" v={ev["作业终态"]?.head_id} />
              <Kv k="页数" v={ev["作业终态"]?.pages} />
              <Kv k="位次" v={ev["作业终态"]?.queue_pos} />
            </ChannelCard>
            <ChannelCard title="⑤ 事记（该作业相关，新→旧）" tone="col-events">
              {(ev["事记"] || []).length ? (
                <ul className="event-list">
                  {ev["事记"].map((e) => (
                    <li key={e.id}>
                      <span className="event-at">{e.at}</span>
                      <span className={`tag ${e.kind === "收口驳回" ? "bad" : e.kind === "强制收口" ? "warn" : "ok"}`}>
                        {e.kind}
                      </span>
                      <span className="event-detail">{e.detail}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="kv-v">暂无相关事记</p>
              )}
            </ChannelCard>
            <ChannelCard title="⑥ 印程合缝" tone={seam?.["一致"] ? "col-seam-ok" : "col-seam-bad"}>
              <Kv k="一致" v={seam?.["一致"] ? "是" : "否（发现撕裂）"} />
              <Kv k="作业数" v={seam?.["作业数"]} />
              <Kv k="开打中" v={seam?.["开打中"]} />
              <Kv k="纸道卡纸" v={seam?.["纸道卡纸"] ? "是" : "否"} />
              {!!seam?.["问题"]?.length && (
                <ul className="seam-issues">
                  {seam["问题"].map((x) => <li key={x}>{x}</li>)}
                </ul>
              )}
            </ChannelCard>
          </div>
        ) : (
          <p className="lead">选择一个开打中作业（或搭建场景）后，这里并排显示六栏证据。</p>
        )}
      </div>
    </>
  );
}
