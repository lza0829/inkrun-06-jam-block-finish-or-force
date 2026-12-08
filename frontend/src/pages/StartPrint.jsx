import { useEffect, useState } from "react";
import { api } from "../api";

const GEARS = [
  {
    value: "block",
    label: "禁止档",
    hint: "灯亮点完成 → 必须失败，作业留在开打中/卡纸类",
  },
  {
    value: "force",
    label: "强制档",
    hint: "灯亮可强制完成 → 已完成，灯与纸道留可核解释",
  },
];

export default function StartPrint() {
  const [jobs, setJobs] = useState([]);
  const [policy, setPolicy] = useState(null);
  const [gear, setGear] = useState(null);
  const [paper, setPaper] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [gearSaving, setGearSaving] = useState(false);

  async function refresh() {
    const [j, p, c, pp] = await Promise.all([
      api.jobs(),
      api.policy(),
      api.closeoutState(),
      api.paper(),
    ]);
    setJobs(j);
    setPolicy(p);
    setGear(c);
    setPaper(pp);
  }

  useEffect(() => {
    refresh().catch((e) => setErr(e.message));
  }, []);

  async function start(id) {
    setErr("");
    setMsg("");
    try {
      await api.start(id);
      setMsg(`作业#${id} 已开打并落独占闩`);
      await refresh();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  async function pickGear(mode) {
    setErr("");
    setMsg("");
    setGearSaving(true);
    try {
      const next = await api.setCloseoutMode(mode);
      setGear(next);
      setMsg(`未清卡收口选择已拨到「${next.label}」（持久化，后续收口按此裁决）`);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setGearSaving(false);
    }
  }

  async function finish(id) {
    setErr("");
    setMsg("");
    setBusyId(id);
    try {
      const data = await api.finish(id);
      const adj = data?.["裁决"];
      if (adj?.code === "JAM_FINISH_FORCED") {
        setMsg(
          `作业#${id} 已强制收口（${adj.code}）：作业已完成；卡纸灯仍亮并已在纸道/事记留痕，须清卡复位。`,
        );
      } else {
        setMsg(`作业#${id} 已收口（${adj?.code || "JOB_FINISHED"}），释放机头`);
      }
      await refresh();
    } catch (ex) {
      setErr(`作业#${id} 收口被裁决拒绝：${ex.message}`);
      await refresh().catch(() => {});
    } finally {
      setBusyId(null);
    }
  }

  const ready = jobs.filter((j) => j.status === "排队" || j.status === "挂起");
  const active = jobs.filter((j) => j.status === "开打中");
  const lampOn = !!(paper && paper.jammed);
  const currentMode = gear?.mode || policy?.jam_finish_mode || "block";

  return (
    <>
      <h2>开打手 · 收口栏</h2>
      <p className="lead">
        当前独占模式：{policy ? policy.exclusive_mode : "…"}。开打会占住机头，收口才释放。
        卡纸灯亮时的收口裁决由收口栏旁的两档开关决定。
      </p>
      <div className="panel closeout-dial">
        <div className="dial-head">
          <strong>未清卡收口选择（口拨）</strong>
          <span className={`tag ${lampOn ? "bad" : "ok"}`}>
            卡纸灯：{lampOn ? `亮 · ${paper?.lamp_code || "JAM_LAMP_ON"}` : "灭"}
          </span>
        </div>
        <div className="dial" role="radiogroup" aria-label="未清卡收口裁决档位">
          {GEARS.map((g) => (
            <button
              key={g.value}
              type="button"
              role="radio"
              aria-checked={currentMode === g.value}
              className={currentMode === g.value ? "dial-btn active" : "dial-btn"}
              disabled={gearSaving}
              onClick={() => pickGear(g.value)}
            >
              <span className="dial-label">{g.label}</span>
              <span className="dial-hint">{g.hint}</span>
            </button>
          ))}
        </div>
        <p className="dial-current">
          当前档：<b>{gear?.label || (currentMode === "force" ? GEARS[1].hint : GEARS[0].hint)}</b>
          {lampOn && currentMode === "block" && (
            <span className="tag warn" style={{ marginLeft: 8 }}>
              灯亮中：点完成将被禁止档驳回
            </span>
          )}
          {lampOn && currentMode === "force" && (
            <span className="tag warn" style={{ marginLeft: 8 }}>
              灯亮中：点完成将强制完成且留痕（灯不自动熄灭）
            </span>
          )}
        </p>
        {msg && <p className="okmsg">{msg}</p>}
        {err && <p className="msg">{err}</p>}
      </div>
      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>可开打</h3>
        <table>
          <thead>
            <tr>
              <th>编号</th>
              <th>标题</th>
              <th>机头</th>
              <th>状态</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {ready.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.title}</td>
                <td>{j.head_id}</td>
                <td>{j.status}</td>
                <td>
                  <button type="button" onClick={() => start(j.id)}>
                    开打
                  </button>
                </td>
              </tr>
            ))}
            {!ready.length && (
              <tr>
                <td colSpan={5}>没有排队或挂起作业</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>开打中 · 收口</h3>
        <table>
          <thead>
            <tr>
              <th>编号</th>
              <th>标题</th>
              <th>机头</th>
              <th>状态</th>
              <th>收口</th>
            </tr>
          </thead>
          <tbody>
            {active.map((j) => (
              <tr key={j.id}>
                <td>{j.id}</td>
                <td>{j.title}</td>
                <td>{j.head_id}</td>
                <td>
                  {j.status}
                  {lampOn && <span className="tag bad" style={{ marginLeft: 6 }}>灯亮</span>}
                </td>
                <td>
                  <button
                    type="button"
                    className="ghost"
                    disabled={busyId === j.id}
                    onClick={() => finish(j.id)}
                  >
                    {busyId === j.id ? "收口裁决中…" : "完成（收口）"}
                  </button>
                </td>
              </tr>
            ))}
            {!active.length && (
              <tr>
                <td colSpan={5}>当前没有开打中作业</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
