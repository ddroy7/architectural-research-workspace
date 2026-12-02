// Settings, AI: switch, this Mac's hardware, local models, semantic index, optional providers, usage.
// AI is off by default. The local provider (Ollama on this computer) is the default; external providers need
// an explicit choice, a key typed by the user, and local-only mode switched off.
import { useEffect, useState } from "react";
import { api, type AiStatus } from "../api";
import { href, useApp } from "../store";
import { ErrorNote, SectionHead, useLoad } from "../ui";
import { browserModelName, browserModelState } from "./Assistant";

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[220px_1fr] gap-6 py-3 border-b border-line items-start">
      <div><div className="font-medium">{label}</div>{hint && <div className="text-muted text-[12px] mt-0.5">{hint}</div>}</div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export default function AiSettingsTab() {
  const { fail, toast, confirm, reload: reloadBoot } = useApp();
  const { data: st, error, reload, set } = useLoad<AiStatus>(() => api.get("/ai/status"), []);
  const [browser, setBrowser] = useState("checking");
  const [bench, setBench] = useState<Record<string, any>>({});
  const [busy, setBusy] = useState("");
  const [key, setKey] = useState<Record<string, string>>({ openai: "", anthropic: "" });
  useEffect(() => { browserModelState().then(setBrowser); }, []);
  const polling = !!st && (st.index.job.running || st.pull.running);
  useEffect(() => { if (!polling) return; const i = window.setInterval(reload, 1500); return () => window.clearInterval(i); }, [polling, reload]);
  if (error) return <ErrorNote text={error} />;
  if (!st) return <div className="label">Checking this Mac</div>;
  const s = st.settings, hw = st.hardware, o = st.ollama;
  const save = (patch: Record<string, unknown>) => api.patch("/ai/settings", patch).then((settings) => { set({ ...st, settings }); reloadBoot(); }).catch(fail);
  const installed = new Set(o.models.map((m) => m.name));
  const has = (m: string) => installed.has(m) || installed.has(m + ":latest");
  const pull = async (model: string, gb: number) => {
    if (!(await confirm({ title: `Download ${model}?`, body: `Ollama will download about ${gb} GB from ollama.com onto this Mac. ${hw.disk_free_gb} GB are free. The download can take a while and needs the internet once. Nothing of your research is sent.`, confirm: `Download ${gb} GB` }))) return;
    api.post("/ai/pull", { model, confirmed: true }).then(reload).catch(fail);
  };
  const test = (model: string) => { setBusy(model); api.post("/ai/benchmark", { model }).then((r) => setBench((b) => ({ ...b, [model]: r }))).catch(fail).finally(() => { setBusy(""); reload(); }); };
  const index = (action: string) => api.post("/ai/index", { action }).then((index) => set({ ...st, index })).catch(fail);
  const chatModels = o.models.filter((m) => !/embed/i.test(m.name));
  const embedModels = o.models.filter((m) => /embed/i.test(m.name));
  const j = st.index.job;

  return (
    <div data-ai-settings>
      <SectionHead title="AI (optional)" />
      <Row label="Mode" hint="Search, reading, notes and everything else work without AI.">
        <div className="flex items-center gap-2">
          <button className={s.enabled ? "btn" : "btn-primary"} aria-pressed={!s.enabled} onClick={() => save({ enabled: false })}>No AI</button>
          <button className={s.enabled ? "btn-primary" : "btn"} aria-pressed={s.enabled} onClick={() => save({ enabled: true })}>AI switched on</button>
        </div>
        <p className="text-muted mt-2 max-w-[70ch]">When switched on, AI texts are always labelled, stay unverified until you decide, and never change your documents. With the local provider nothing leaves this Mac and there is no cost.</p>
      </Row>

      <Row label="This Mac" hint="Read from the system just now.">
        <div className="mono text-[12px]" data-hardware>{hw.chip} · {hw.cores} cores · {hw.memory_gb ?? "?"} GB memory · {hw.disk_free_gb} GB free on disk · macOS {hw.macos}</div>
        {!hw.apple_silicon && <p className="text-accent2 mt-1">This is not an Apple Silicon Mac. Local models will be slow.</p>}
      </Row>

      <Row label="Local models (Ollama)" hint="Ollama is a free program that runs models on this Mac. Research Workspace talks to it on this computer only.">
        {o.reachable ? <div className="mb-2" data-ollama="on">Ollama {o.version} is running. {o.models.length} model{o.models.length === 1 ? "" : "s"} installed{o.loaded.length ? `; in memory now: ${o.loaded.map((m) => `${m.name} (${m.gb} GB)`).join(", ")}` : ""}.</div>
          : <div className="mb-2" data-ollama="off"><span className="text-accent2">Ollama is not running.</span> {o.installed ? "It is installed: open the Ollama application, then reload this page." : <>It does not seem to be installed. Download it yourself from <span className="mono">ollama.com/download</span> (free), open it once, then reload this page. Research Workspace never installs programs.</>}</div>}
        <table className="w-full text-[12.5px] border-t border-line" data-candidates>
          <thead><tr className="label text-left"><th className="font-normal py-1">Model (Google, free)</th><th className="font-normal">Download</th><th className="font-normal">On this Mac</th><th className="font-normal" /></tr></thead>
          <tbody>{st.candidates.map((c) => (
            <tr key={c.model} className="border-t border-line align-top" data-candidate={c.model}>
              <td className="py-1.5 pr-3"><span className="mono">{c.model}</span>{c.first_choice && <span className="chip ml-2 border-accent text-accent">first to test</span>}<div className="text-muted text-[12px]">{c.role === "embed" ? "Search by meaning. " : "Analysis and conversation. "}{c.note}</div>
                {bench[c.model] && <div className="mono text-[11px] mt-1" data-bench>{bench[c.model].tokens_per_second} tokens per second · loaded in {bench[c.model].load_seconds} s · {bench[c.model].memory_gb ?? "?"} GB in memory</div>}</td>
              <td className="mono pr-3">{c.gb} GB</td>
              <td className={"pr-3 " + (c.fits ? (c.comfortable ? "" : "text-accent2") : "text-muted")}>{!c.fits ? "too large" : c.comfortable ? "fits" : "fits, tight"}</td>
              <td className="text-right whitespace-nowrap">
                {has(c.model) ? <>
                  {c.role === "chat" && <button className="btn mr-1" disabled={!!busy || !s.enabled} title={s.enabled ? "A short fixed test: speed and memory" : "Switch AI on first"} onClick={() => test(c.model)}>{busy === c.model ? "Testing" : "Test speed"}</button>}
                  {(c.role === "chat" ? s.chat_model : s.embed_model) === c.model ? <span className="chip border-accent text-accent">in use</span> : <button className="btn" onClick={() => save(c.role === "chat" ? { chat_model: c.model } : { embed_model: c.model })}>Use</button>}
                </> : <button className="btn" disabled={!o.reachable || !c.fits || st.pull.running} title={st.local_only ? "Local-only mode is on: downloads are not started by Research Workspace" : ""} onClick={() => pull(c.model, c.gb)}>Download…</button>}
              </td>
            </tr>))}</tbody>
        </table>
        {st.pull.running && <p className="mt-2" data-pull>Ollama is downloading {st.pull.model}. This can take a while; you can keep working.</p>}
        {st.pull.error && <p className="mt-2 text-accent2">{st.pull.error}</p>}
        {st.pull.done && <p className="mt-2">{st.pull.done} is downloaded.</p>}
        <p className="text-muted text-[12px] mt-2 max-w-[78ch]">Sizes as listed on ollama.com on {st.facts_date}. “fits, tight” means the model takes more than about half of this Mac's memory while it runs. You can also download in Terminal, for example <span className="mono">ollama pull gemma4:12b-it-qat</span>. {st.local_only && "Local-only mode is on, so the Download button is refused; use Terminal or switch local-only off for the download."}</p>
        {(chatModels.length > 0 || embedModels.length > 0) && (
          <div className="flex flex-wrap gap-4 mt-3">
            <label className="flex items-center gap-2"><span className="label">Model for analysis</span><select className="input w-auto" aria-label="Chat model" value={s.chat_model} onChange={(e) => save({ chat_model: e.target.value })}><option value="">None</option>{chatModels.map((m) => <option key={m.name} value={m.name}>{m.name} ({m.gb} GB)</option>)}</select></label>
            <label className="flex items-center gap-2"><span className="label">Model for search by meaning</span><select className="input w-auto" aria-label="Embedding model" value={s.embed_model} onChange={(e) => save({ embed_model: e.target.value })}><option value="">None</option>{embedModels.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}</select></label>
          </div>
        )}
      </Row>

      <Row label="Search by meaning" hint="An index of your documents' text, made on this Mac by the embedding model.">
        <div data-index>{st.index.documents_indexed} of {st.index.documents_with_text} documents indexed · {st.index.chunks} passages{st.index.other_models ? ` · ${st.index.other_models} documents indexed with another model` : ""}</div>
        {j.running && <div className="mt-1" data-index-job>Indexing {j.done} of {j.total}: {j.current}</div>}
        {j.error && <div className="mt-1 text-accent2">{j.error}</div>}
        {!j.running && j.seconds > 0 && <div className="mt-1 text-muted">Last run: {j.chunks} passages in {j.seconds} s.</div>}
        <div className="flex gap-1.5 mt-2">
          {j.running ? <button className="btn" onClick={() => index("stop")}>Stop</button> : <button className="btn-primary" disabled={!s.enabled || !s.embed_model} onClick={() => index("start")}>Build or update the index</button>}
          <button className="btn" disabled={j.running || !st.index.chunks} onClick={async () => { if (await confirm({ title: "Remove the index?", body: "Only the index for search by meaning is removed. Documents, notes and the word search are not affected. It can be built again.", confirm: "Remove index", danger: true })) index("clear"); }}>Remove index</button>
        </div>
        <p className="text-muted text-[12px] mt-2 max-w-[78ch]">Nothing is indexed automatically. New or changed documents are picked up when you press the button again. The index is part of the database and of backups. Without it the assistant still works, using the word search.</p>
      </Row>

      <Row label="Provider for the assistant" hint="Where the text is written.">
        <div className="space-y-1.5" data-providers>
          <label className="flex items-start gap-2"><input type="radio" name="prov" className="mt-1" checked={s.provider === "ollama"} onChange={() => save({ provider: "ollama" })} /><span><b>On this Mac (Ollama)</b>. Works in Safari and Chrome. Free. Recommended.</span></label>
          <label className="flex items-start gap-2"><input type="radio" name="prov" className="mt-1" disabled={browser !== "available"} checked={s.provider === "browser"} onChange={() => save({ provider: "browser" })} />
            <span><b>In the browser ({browserModelName()})</b>. A small model built into Chrome. Conversations only. <span className={browser === "available" ? "" : "text-muted"} data-browser-ai={browser}>
              {browser === "available" ? "Ready in this browser." : browser === "none" ? "This browser has no built-in model (Safari and Firefox do not). Nothing is lost: use the local model." : browser === "checking" ? "Checking." : browser === "downloading" ? "The browser is downloading its model." : browser === "downloadable" ? "This browser could download its model (several GB, about 22 GB of free disk needed). Research Workspace does not start that; it is done in the browser's own settings." : "Not available on this computer."}</span></span></label>
          <label className="flex items-start gap-2" data-codex={st.codex?.found ? (st.codex.signed_in ? "ready" : "signed-out") : "missing"}>
            <input type="radio" name="prov" className="mt-1" disabled={st.local_only || !st.codex?.found || !st.codex?.signed_in} checked={s.provider === "codex"}
              onChange={async () => { if (await confirm({ title: "Send text to OpenAI through your ChatGPT sign-in?", body: "With this provider, your questions and the passages of your documents that fit them are sent over the internet to OpenAI, through the Codex tool of your ChatGPT application. No API key is needed and there is no charge per use, but it counts against the usage limits of your ChatGPT plan. Search by meaning stays on this Mac. The local provider sends nothing.", confirm: "Use ChatGPT through Codex", danger: true })) save({ provider: "codex" }); }} />
            <span><b>ChatGPT through Codex (external, no API key)</b>. Uses the sign-in of your ChatGPT or Codex application. {st.local_only ? "Blocked while local-only mode is on (Settings, Privacy)."
              : !st.codex?.found ? "The Codex tool was not found on this Mac. It comes with the ChatGPT application."
              : !st.codex.signed_in ? "Codex is not signed in. Sign in inside the ChatGPT or Codex application."
              : <>Ready: Codex {st.codex.version}, signed in with ChatGPT. Model <input className="input inline-block w-[150px] h-6 mono text-[11.5px] align-baseline" aria-label="Codex model" placeholder={st.codex.default_model || "default"} defaultValue={s.codex_model || ""} onBlur={(e) => e.target.value !== (s.codex_model || "") && save({ codex_model: e.target.value })} /> <span className="text-muted">(empty: the model your Codex application is set to{st.codex.default_model ? `, now ${st.codex.default_model}` : ""}).</span> Codex's own tools are switched off here: it only receives text and returns text.</>}</span></label>
          {(["openai", "anthropic"] as const).map((p) => (
            <label key={p} className="flex items-start gap-2"><input type="radio" name="prov" className="mt-1" disabled={st.local_only || !st.keys[p]} checked={s.provider === p} onChange={async () => { if (await confirm({ title: `Send text to ${p === "openai" ? "OpenAI" : "Anthropic"}?`, body: "With this provider, your questions and the passages of your documents that fit them are sent over the internet to that company, and it charges per use. The local provider does neither.", confirm: "Use this external provider", danger: true })) save({ provider: p }); }} />
              <span><b>{p === "openai" ? "OpenAI" : "Anthropic"} (external, paid, optional)</b>. {st.local_only ? "Blocked while local-only mode is on (Settings, Privacy)." : st.keys[p] ? "A key is stored." : "Needs your own API key."}</span></label>
          ))}
        </div>
      </Row>

      <Row label="External providers" hint="Optional. Leave empty to stay on this Mac. Never needed for any function.">
        {(["openai", "anthropic"] as const).map((p) => (
          <div key={p} className="flex flex-wrap items-center gap-2 mb-2" data-key={p}>
            <span className="w-20">{p === "openai" ? "OpenAI" : "Anthropic"}</span>
            <input className="input w-[230px] mono" type="password" autoComplete="off" aria-label={`${p} API key`} placeholder={st.keys[p] ? "A key is stored (hidden)" : "API key, typed by you"} value={key[p]} onChange={(e) => setKey({ ...key, [p]: e.target.value })} />
            <button className="btn" disabled={!key[p].trim()} onClick={() => api.post("/ai/keys", { provider: p, key: key[p] }).then((keys) => { set({ ...st, keys }); setKey({ ...key, [p]: "" }); toast("Key stored on this Mac.", "ok"); }).catch(fail)}>Store</button>
            {st.keys[p] && <button className="btn-ghost" onClick={() => api.post("/ai/keys", { provider: p, key: "" }).then((keys) => set({ ...st, keys })).catch(fail)}>Remove key</button>}
            <input className="input w-[190px] mono" aria-label={`${p} model`} placeholder="Model name" defaultValue={p === "openai" ? s.openai_model : s.anthropic_model} onBlur={(e) => save({ [p + "_model"]: e.target.value })} />
          </div>
        ))}
        <p className="text-muted text-[12px] max-w-[78ch]">A key is kept in a separate file on this Mac, outside the database, backups and exports, and is never shown again. These two connections were built but not tried against the real services.</p>
      </Row>

      <Row label="Use so far" hint="Every model call is recorded.">
        <div className="mono text-[12px]" data-usage>{st.usage.calls} calls · {st.usage.input_tokens} tokens read · {st.usage.output_tokens} tokens written · {(st.usage.ms / 1000).toFixed(0)} s · cost recorded: {st.usage.cost_usd.toFixed(2)} USD</div>
        <p className="text-muted text-[12px] mt-1">Local models cost nothing. {st.pending_suggestions > 0 && <a className="underline" href={href("assistant", { tab: "suggestions" })}>{st.pending_suggestions} suggestion{st.pending_suggestions === 1 ? "" : "s"} waiting for your decision.</a>}</p>
      </Row>
    </div>
  );
}
