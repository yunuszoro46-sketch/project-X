/* Loads Python in the browser (Pyodide) and plays one match per message. */
const CDN = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
importScripts(CDN + "pyodide.js");
const text = async (p) => { const r = await fetch("../" + p); if (!r.ok) throw new Error("Could not load " + p); return r.text(); };
const ready = (async () => {
  const py = await loadPyodide({ indexURL: CDN });
  py.FS.mkdirTree("/app/skyfleet");
  const files = ["__init__", "engine", "helpers", "scoring", "security", "validator"].map((n) => `skyfleet/${n}.py`);
  const [bot, play, ...src] = await Promise.all(["submission/DD-2026-10BEAE7F.py", "demo/play.py", ...files].map(text));
  files.forEach((f, i) => py.FS.writeFile("/app/" + f, src[i]));
  py.FS.writeFile("/app/play.py", play);
  py.runPython("import sys; sys.path.insert(0, '/app'); sys.dont_write_bytecode = True; import play");
  return { py, bot, play: py.pyimport("play") };
})();
ready.then(() => postMessage({ type: "ready" }), (e) => postMessage({ type: "error", message: String(e.message || e) }));
onmessage = async ({ data: m }) => {
  try {
    const { py, bot, play } = await ready;
    const counts = m.counts ? py.toPy(m.counts) : undefined;
    const replay = play.play(await text(`scenarios/${m.map}.json`), bot, m.seed, counts, m.team, (t) => postMessage({ type: "tick", id: m.id, tick: t }));
    postMessage({ type: "done", id: m.id, replay });
  } catch (e) { postMessage({ type: "error", id: m.id, message: String(e.message || e).trim().split("\n").pop() }); }
};
