// Hosted demo only: runs the Python gateway in this browser, so there is no server to wait for.
// build_site.py adds this file to the page; the local demo does not use it.
(() => {
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
  const INTEGRITY = "sha384-0Tw0jFeRF+UzB1HbzjzDi5ZNMyMclQPHmYkEquv9V+lAj/rZBHxu1c35Uq28kDPo";
  const note = document.getElementById("attack-note");

  const engine = (async () => {
    note.textContent = "Starting the gateway in your browser…";
    await new Promise((done, failed) => {
      const s = document.createElement("script");
      Object.assign(s, { src: PYODIDE + "pyodide.js", integrity: INTEGRITY, crossOrigin: "anonymous",
        onload: done, onerror: () => failed(new Error("Could not load Python")) });
      document.head.append(s);
    });
    const [py, code] = await Promise.all([
      loadPyodide({ indexURL: PYODIDE }),
      fetch("demo/app.zip?v=f6160c65c8").then(r => r.arrayBuffer())]);
    py.unpackArchive(code, "zip", { extractDir: "/home/pyodide/app" });
    const call = py.runPython("import sys; sys.path.insert(0, '/home/pyodide/app')\nfrom mudrika.browser import call\ncall");
    if (note.textContent.startsWith("Starting")) note.textContent = "";
    return call;
  })();
  engine.catch(e => { note.textContent = "The demo could not start: " + e.message + ". Please reload the page."; });

  window.mudrikaInBrowser = async (path, body) => {
    // These two never change, so the page can show them before Python is ready.
    if (path === "scenarios" || path === "results") return (await fetch("demo/" + path + ".json?v=f6160c65c8")).json();
    return JSON.parse((await engine)(path, JSON.stringify(body || {})));
  };
})();
