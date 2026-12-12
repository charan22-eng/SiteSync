"use strict";
(() => {
  const worker = new Worker("/demo-worker.js");
  const pending = new Map();
  let serial = 0, unavailable = "";
  const key = "sitesync.demo.v1";
  function request(path, payload = null) {
    if (unavailable) return Promise.reject(Error(unavailable));
    return new Promise((resolve, reject) => {
      const id = ++serial;
      let snapshot = "[]";
      if (id === 1) {
        try { snapshot = sessionStorage.getItem(key) || "[]"; } catch {}
      }
      pending.set(id, {resolve, reject});
      worker.postMessage({id, path, payload, snapshot});
    });
  }
  worker.onmessage = ({data}) => {
    const task = pending.get(data.id);
    if (!task) return;
    pending.delete(data.id);
    if (data.error) return task.reject(Error(data.error));
    const result = data.result;
    if (result.snapshot) {
      try { sessionStorage.setItem(key, JSON.stringify(result.snapshot)); }
      catch { document.getElementById("demo-persistence").hidden = false; }
      delete result.snapshot;
    }
    task.resolve(result);
  };
  worker.onerror = () => {
    unavailable = "The demo engine could not start. Reload to try again.";
    for (const task of pending.values()) task.reject(Error(unavailable));
    pending.clear();
  };
  window.demoFetch = async (url, options) => {
    const result = await request(url, options?.body ? JSON.parse(options.body) : null);
    return new Response(result.body, {status: result.status, headers: {"Content-Type": result.type}});
  };
  document.addEventListener("click", async event => {
    const anchor = event.target.closest('a[href^="/export/"], a[href^="/api/reports/"]');
    if (!anchor) return;
    event.preventDefault();
    try {
      const result = await request(anchor.getAttribute("href"));
      if (!result.binary) throw Error(JSON.parse(result.body).error);
      const bytes = Uint8Array.from(atob(result.body), c => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], {type: result.type}));
      const link = document.createElement("a");
      link.href = url; link.download = result.filename; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) {
      const notice = document.getElementById("notice");
      notice.hidden = false; notice.textContent = error.message;
    }
  });
})();
