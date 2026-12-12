"use strict";
importScripts("/runtime/pyodide.js");
let ready;
async function initialize(snapshot) {
  const python = await loadPyodide({indexURL: "/runtime/"});
  await python.loadPackage(["sqlite3", "hashlib"]);
  const response = await fetch("/engine.zip");
  if (!response.ok) throw new Error("Could not load the demo engine.");
  python.unpackArchive(await response.arrayBuffer(), "zip", {extractDir: "/app"});
  python.runPython("import sys; sys.path.insert(0, '/app'); from browser_api import restore, dispatch");
  python.globals.get("restore")(snapshot);
  return python.globals.get("dispatch");
}
self.onmessage = async ({data}) => {
  try {
    ready ??= initialize(data.snapshot || "[]");
    const dispatch = await ready;
    self.postMessage({id: data.id, result: JSON.parse(dispatch(data.path, JSON.stringify(data.payload)))});
  } catch (error) {
    self.postMessage({id: data.id, error: String(error.message || error)});
  }
};
