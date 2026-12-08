async function req(path, opts = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const detail = data && data.detail;
    let msg;
    if (detail && typeof detail === "object") {
      // 收口裁决的结构化错误：{ code, message, ... }
      msg = detail.code ? `[${detail.code}] ${detail.message || ""}` : JSON.stringify(detail);
    } else {
      msg = (data && (data.detail || data.message)) || res.statusText;
    }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  heads: () => req("/机头"),
  jobs: () => req("/作业"),
  locks: () => req("/独占"),
  paper: () => req("/纸道"),
  policy: () => req("/策略"),
  savePolicy: (body) => req("/策略", { method: "PUT", body: JSON.stringify(body) }),
  enqueue: (body) => req("/作业", { method: "POST", body: JSON.stringify(body) }),
  start: (id) => req(`/作业/${id}/开打`, { method: "POST" }),
  // 收口走服务端持久化的裁决档；mode 仅在需要单次覆盖时传。
  finish: (id, mode) =>
    req(`/作业/${id}/收口`, {
      method: "POST",
      body: JSON.stringify(mode ? { mode } : {}),
    }),
  cancel: (id) => req(`/作业/${id}/取消`, { method: "POST" }),
  requeue: (id) => req(`/作业/${id}/重排队`, { method: "POST" }),
  jam: (body) => req("/纸道/卡纸", { method: "POST", body: JSON.stringify(body) }),
  verify: () => req("/合缝"),
  events: () => req("/事记"),
  health: () => req("/健康"),
  // 收口裁决两档开关（口拨）与六栏并排证据。
  closeoutState: () => req("/收口裁决"),
  setCloseoutMode: (mode) =>
    req("/收口裁决", { method: "PUT", body: JSON.stringify({ mode }) }),
  closeoutEvidence: (jobId) => req(`/收口对账/${jobId}`),
  buildJamFinishScenario: (body) =>
    req("/收口试验/搭建", { method: "POST", body: JSON.stringify(body) }),
};
