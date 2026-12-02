#!/usr/bin/env python3
"""Drives a real browser against a running copy of Research Workspace, to check that the interface works there.

    python3 tests/browser_check.py edge   http://localhost:8711 /path/to/out-folder
    python3 tests/browser_check.py safari http://localhost:8711 /path/to/out-folder

Edge is started without a window, with its own empty profile (your Edge profile is not touched), and is driven
through its debugging port. Safari is driven through safaridriver, which is part of macOS; it needs
Safari, Settings, Developer, "Allow remote automation". Standard library only.

Point it at a TEST copy with DEMO data, never at the real application.
The steps are in STEPS: small pieces of JavaScript that click through the pages and return what they see.
"""
import base64
import http.client
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time

EDGE = "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"

W = "const w=(ms)=>new Promise(r=>setTimeout(r,ms));"
SET = ("const setv=(el,v)=>{const p=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;"
       "Object.getOwnPropertyDescriptor(p,'value').set.call(el,v);el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));};")
STEPS = [
    ("browser", "return {agent: navigator.userAgent, builtInModel: typeof LanguageModel === 'undefined' ? 'none' : await LanguageModel.availability().catch(e => 'error: ' + e)};"),
    ("every section opens", W + """
        const errs=[]; window.addEventListener('error',e=>errs.push(String(e.message)));
        const out=[];
        for (const h of ['overview','library','projects','projects/1','projects/1/timeline','precedents','graph','review','reading-lists','interviews','notes','publications','tasks','assistant','settings','settings/ai']) {
          location.hash='#/'+h; await w(700);
          const m=document.querySelector('main'); const bad=m.querySelector('.border-accent2.text-accent2.m-6');
          out.push(h+': '+(bad?'ERROR '+bad.textContent:m.innerText.length+' chars'));
        }
        return {pages: out, scriptErrors: errs, version: (document.body.innerText.match(/v\\d+\\.\\d+\\.\\d+/i)||[''])[0]};"""),
    ("precedent map", W + """
        location.hash='#/precedents'; await w(1200);
        document.querySelector('[aria-label="Map view"]').click(); await w(900);
        return {land: !!document.querySelector('[data-land]'), points: document.querySelectorAll('[data-point]').length, placed: document.querySelector('[data-placed]')?.textContent};"""),
    ("AI settings", W + """
        location.hash='#/settings/ai'; await w(2500);
        const r=document.querySelector('[data-ai-settings]');
        return {hardware: r.querySelector('[data-hardware]').textContent, ollama: r.querySelector('[data-ollama]').textContent.slice(0,160),
                builtIn: r.querySelector('[data-browser-ai]').dataset.browserAi, index: r.querySelector('[data-index]').textContent};"""),
    ("assistant conversation", W + SET + """
        location.hash='#/assistant'; await w(1500);
        const ta=document.querySelector('[data-ask] textarea'); setv(ta, QUESTION); await w(150);
        document.querySelector('[data-ask] button.btn-primary').click();
        for (let i=0;i<240;i++){ await w(500); if (document.querySelector('[data-answer]') && !document.querySelector('[data-busy]')) break; }
        const a=document.querySelector('[data-answer]');
        if(!a) return {error: 'no answer appeared', toast: document.body.innerText.slice(-300)};
        return {answer: a.querySelector('.font-serif').innerText, links: [...a.querySelectorAll('[data-cite]')].map(c=>c.textContent+' -> '+c.getAttribute('href')), check: a.querySelector('[data-checks]').innerText};"""),
    ("search by meaning", W + SET + """
        location.hash='#/assistant?tab=search'; await w(1200);
        setv(document.querySelector('[data-ai-search] input'), SEARCH); await w(150);
        document.querySelector('[data-ai-search] form button').click(); await w(4000);
        return {results: [...document.querySelectorAll('[data-ai-search] [data-source] a')].slice(0,3).map(x=>x.textContent.slice(0,130)), warning: document.querySelector('[data-warning]')?.textContent || ''};"""),
    ("reader assistant and show in source", W + SET + """
        location.hash='#/read/'+DOC+'?page=1'; await w(3500);
        const tab=[...document.querySelectorAll('button.tab')].find(b=>b.textContent.trim()==='assistant'); tab.click(); await w(900);
        const root=document.querySelector('[data-reader-ai]');
        setv(root.querySelector('textarea'), DOCQUESTION); await w(150);
        [...root.querySelectorAll('button')].find(b=>b.textContent==='Ask').click();
        for (let i=0;i<240;i++){ await w(500); if (document.querySelector('[data-doc-answer]') && !document.querySelector('[data-reader-chat] [data-busy]')) break; }
        const a=document.querySelector('[data-doc-answer]');
        if(!a) return {error: 'no answer appeared', toast: document.body.innerText.slice(-300)};
        const out={answer: a.querySelector('[data-answer-text]').innerText, quotes: [...a.querySelectorAll('[data-evidence] blockquote')].map(b=>b.innerText),
                   places: [...a.querySelectorAll('[data-evidence] .mono')].map(b=>b.innerText.replace(/\\n/g,' | ')), dropped: a.querySelector('[data-dropped]')?.innerText || '', insufficient: !!a.querySelector('[data-insufficient]')};
        const show=a.querySelector('[data-show]');
        if (show) { show.click(); await w(3000);
          const m=document.querySelector('.dr-evidence'); out.markedOnPage=m?.closest('.page')?.dataset.pageNumber || null;
          if (m) { const pe=m.closest('.page'), mr=m.getBoundingClientRect();
            out.textUnderMark=[...pe.querySelectorAll('.textLayer span')].filter(sp=>{const r=sp.getBoundingClientRect(); return r.width>0 && r.top<mr.bottom-1 && r.bottom>mr.top+1 && r.left<mr.right && r.right>mr.left;}).map(s=>s.textContent).join(' | '); } }
        return out;"""),
]


# ------------------------------------------------------------------ Edge through its debugging port (a small WebSocket client)

class WS:
    def __init__(self, host, port, path):
        self.s = socket.create_connection((host, port), timeout=900)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.n = 0

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionError("browser closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, obj):
        data = json.dumps(obj).encode()
        head = b"\x81"
        ln = len(data)
        head += struct.pack("!B", 0x80 | ln) if ln < 126 else struct.pack("!BH", 0x80 | 126, ln) if ln < 65536 else struct.pack("!BQ", 0x80 | 127, ln)
        mask = os.urandom(4)
        self.s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        data = b""
        while True:
            b1, b2 = self._read(2)
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._read(8))[0]
            payload = self._read(ln)
            if b1 & 0x0F in (0, 1, 2):
                data += payload
                if b1 & 0x80:
                    return json.loads(data)

    def call(self, method, params=None):
        self.n += 1
        self.send({"id": self.n, "method": method, "params": params or {}})
        while True:
            m = self.recv()
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m["result"]


def run_edge(base, out, consts):
    profile = tempfile.mkdtemp(prefix="dr-edge-profile-")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run",
                             "--no-default-browser-check", "--window-size=1400,900", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                c.request("GET", "/json/version")
                version = json.loads(c.getresponse().read())
                break
            except OSError:
                time.sleep(0.25)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("PUT", "/json/new?" + base + "/")
        target = json.loads(c.getresponse().read())
        ws = WS("127.0.0.1", port, "/devtools/page/" + target["id"])
        ws.call("Page.enable")
        time.sleep(3)
        results = {"browser_version": version.get("Browser")}
        for name, js in STEPS:
            r = ws.call("Runtime.evaluate", {"expression": "(async()=>{" + consts + js + "})()", "awaitPromise": True, "returnByValue": True, "timeout": 900000})
            results[name] = r["result"].get("value") if "exceptionDetails" not in r else {"error": r["exceptionDetails"].get("exception", {}).get("description", "script error")[:400]}
            shot = ws.call("Page.captureScreenshot", {"format": "png"})
            with open(os.path.join(out, "edge-" + name.replace(" ", "-") + ".png"), "wb") as f:
                f.write(base64.b64decode(shot["data"]))
        return results
    finally:
        proc.terminate()


# ------------------------------------------------------------------ Safari through safaridriver (WebDriver)

def run_safari(base, out, consts):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen(["/usr/bin/safaridriver", "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wd(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=900)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        return json.loads(c.getresponse().read())["value"]
    try:
        time.sleep(1.5)
        sess = wd("POST", "/session", {"capabilities": {"alwaysMatch": {"browserName": "safari"}}})
        if "sessionId" not in sess:
            return {"error": sess.get("message", str(sess))}
        sid = sess["sessionId"]
        results = {"browser_version": sess["capabilities"].get("browserVersion")}
        try:
            wd("POST", f"/session/{sid}/window/rect", {"width": 1400, "height": 900})
            wd("POST", f"/session/{sid}/timeouts", {"script": 900000})
            wd("POST", f"/session/{sid}/url", {"url": base + "/"})
            time.sleep(3)
            for name, js in STEPS:
                script = "const done=arguments[arguments.length-1];(async()=>{" + consts + js + "})().then(done,e=>done({error:String(e)}));"
                results[name] = wd("POST", f"/session/{sid}/execute/async", {"script": script, "args": []})
                shot = wd("GET", f"/session/{sid}/screenshot")
                if isinstance(shot, str):
                    with open(os.path.join(out, "safari-" + name.replace(" ", "-") + ".png"), "wb") as f:
                        f.write(base64.b64decode(shot))
        finally:
            wd("DELETE", f"/session/{sid}")
        return results
    finally:
        proc.terminate()


def main():
    if len(sys.argv) < 4 or sys.argv[1] not in ("edge", "safari"):
        sys.exit(__doc__)
    which, base, out = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3]
    os.makedirs(out, exist_ok=True)
    env = {"QUESTION": os.environ.get("DR_Q", "What is in the library?"), "SEARCH": os.environ.get("DR_SEARCH", "heat"),
           "DOC": os.environ.get("DR_DOC", "1"), "DOCQUESTION": os.environ.get("DR_DOCQ", "What is the main point?")}
    consts = "".join(f"const {k}={json.dumps(v)};" for k, v in env.items())
    r = run_edge(base, out, consts) if which == "edge" else run_safari(base, out, consts)
    with open(os.path.join(out, which + "-check.json"), "w") as f:
        json.dump(r, f, indent=1)
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
