// Kreo spy - logs every WebHID feature/output report Kontrol sends/receives
(() => {
  if (window.__kreoSpy) { console.log("🕵️ Kreo spy already armed"); return; }
  window.__kreoSpy = true;
  let n = 0;
  const hex = (d) => {
    const u = d instanceof ArrayBuffer ? new Uint8Array(d)
      : new Uint8Array(d.buffer, d.byteOffset || 0, d.byteLength);
    return [...u].map(b => b.toString(16).padStart(2, "0")).join(" ");
  };
  const log = (tag, color, id, data) =>
    console.log(`%c#${++n} ${tag}`, `color:${color};font-weight:bold`,
                "0x" + id.toString(16), hex(data));
  const P = HIDDevice.prototype;
  const sF = P.sendFeatureReport, sR = P.sendReport, rF = P.receiveFeatureReport;
  P.sendFeatureReport = function (id, d) { log("SET_FEATURE", "#f7768e", id, d); return sF.call(this, id, d); };
  P.sendReport        = function (id, d) { log("SEND_REPORT", "#e0af68", id, d); return sR.call(this, id, d); };
  P.receiveFeatureReport = async function (id) {
    const r = await rF.call(this, id); log("GET_FEATURE", "#9ece6a", id, r); return r;
  };
  console.log("🕵️ Kreo spy armed");
})();


(() => {
    if (window.__kreoInSpy) return console.log("👂 input spy already armed");
    window.__kreoInSpy = true;
    const hex = (dv) => [...new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength)]
    .map(b => b.toString(16).padStart(2, "0")).join(" ");
    const hook = (d) => d.addEventListener("inputreport", e =>
    console.log("%cINPUT", "color:#7dcfff;font-weight:bold",
                "0x" + e.reportId.toString(16), hex(e.data)));
    navigator.hid.getDevices().then(ds => ds.forEach(hook));
    navigator.hid.addEventListener("connect", e => hook(e.device));
    console.log("👂 input spy armed");
})();
