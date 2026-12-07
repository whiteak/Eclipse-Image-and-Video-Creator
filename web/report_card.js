// Take Report Card (fork addition): what the automatic checks found on one saved take, and a button to check again.
import { api } from '../../scripts/api.js';
// Tells the top bar to read running work now (fork_tasks.js), shortly after the request reaches the server.
const announce = () => setTimeout(() => globalThis.dispatchEvent(new Event('freevideo-activity')), 600);

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const css = `
.fv-report-card{max-width:560px;width:calc(100vw - 32px);box-sizing:border-box;border:1px solid var(--fv-line,#2a2a35);border-radius:18px;padding:24px;
  background:rgb(var(--fv-solid1,17 17 23));color:var(--fv-fg,#f4f1ea);font:14px/1.45 var(--fv-font,system-ui,sans-serif);box-shadow:var(--fv-sh3,0 24px 60px rgb(0 0 0 / .5))}
.fv-report-card::backdrop{background:rgba(0,0,0,.6)}
.fv-report-card h2{margin:0 0 6px;font-size:20px;font-weight:650}
.fv-report-card .fv-rc-verdict{font-weight:600;margin:0 0 12px}
.fv-report-card .fv-rc-pass{color:#5fcf86}.fv-report-card .fv-rc-fail{color:#f0b04b}
/* Light theme: the same states in darker inks, readable on a pale card. */
:root[data-theme=light] .fv-report-card .fv-rc-pass{color:#1f7a44}:root[data-theme=light] .fv-report-card .fv-rc-fail{color:#a0620a}
:root[data-theme=light] .fv-film .fv-film-tag-cutaway,:root[data-theme=light] .fv-film .fv-film-shot-cut{color:#245a8c;border-color:#8fb3d9}
:root[data-theme=light] .fv-film .fv-film-screen-pick[data-state=done] .fv-rc-note{color:#1f7a44}
.fv-report-card ul{margin:0 0 12px;padding-left:20px}.fv-report-card li{margin:4px 0}
.fv-report-card .fv-rc-note{color:var(--fv-fg2,#cdc8be);font-size:13px}
.fv-report-card .fv-rc-actions{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;margin-top:12px}
.fv-report-card .fv-rc-take{display:flex;gap:12px;align-items:center;margin:8px 0}.fv-report-card .fv-rc-take img{width:54px;height:96px;object-fit:cover;border-radius:8px}
.fv-report-card button{min-height:36px;padding:6px 16px;border-radius:12px;border:1px solid var(--fv-line,#2a2a35);background:rgb(var(--fv-solid2,23 23 31));color:inherit;font:inherit;cursor:pointer}
.fv-report-card button:hover:not(:disabled){border-color:var(--fv-accent-line,#8a6a2a)}
.fv-report-card button:disabled{opacity:.5;cursor:default}
.fv-report-card button.fv-rc-primary{background:var(--fv-accent-fill,#f2b544);border-color:transparent;color:var(--fv-on-accent,#1a1204);font-weight:600}
.fv-report-card button.fv-rc-primary:hover:not(:disabled){background:var(--fv-accent-fill-hover,#ffc65f)}
.fv-report-card textarea{box-sizing:border-box;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:var(--fv-shell-bg,#08080b);color:inherit;font:inherit;padding:10px 12px}
.fv-report-card textarea:focus{outline:2px solid var(--fv-focus,#f2b544);outline-offset:0}
.fv-report-card select{appearance:none;-webkit-appearance:none;min-height:36px;padding:6px 34px 6px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;
  background:rgb(var(--fv-solid2,23 23 31)) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M4 6l4 4 4-4' fill='none' stroke='%23f2b544' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat right 10px center/14px;
  color:inherit;font:inherit;cursor:pointer}
.fv-report-card select:hover{border-color:var(--fv-accent-line,#8a6a2a)}
.fv-report-card select:focus-visible{outline:2px solid var(--fv-focus,#f2b544);outline-offset:0}
.fv-report-card select option{background:rgb(var(--fv-solid1,17 17 23));color:var(--fv-fg,#f4f1ea)}
.fv-report-card input[type=checkbox]{appearance:none;-webkit-appearance:none;flex:none;width:20px;height:20px;margin:0;border:1px solid var(--fv-line,#2a2a35);border-radius:6px;
  background:rgb(var(--fv-solid2,23 23 31));display:inline-grid;place-items:center;cursor:pointer}
.fv-report-card input[type=checkbox]:hover{border-color:var(--fv-accent-line,#8a6a2a)}
.fv-report-card input[type=checkbox]:checked{background:var(--fv-accent-fill,#f2b544);border-color:transparent}
.fv-report-card input[type=checkbox]:checked::after{content:"";width:5px;height:10px;margin-top:-2px;border:solid var(--fv-on-accent,#1a1204);border-width:0 2px 2px 0;transform:rotate(45deg)}
.fv-report-card input[type=checkbox]:focus-visible{outline:2px solid var(--fv-focus,#f2b544);outline-offset:2px}
.fv-report-card label{cursor:pointer}
/* Film: the story-to-cut room, wide, with its steps along the top. */
.fv-report-card.fv-film{max-width:1120px;width:calc(100vw - 48px);max-height:calc(100vh - 48px);padding:28px 32px}
/* Inside a view the film is a page of its own under the top bar (the side menu stays usable), not a box over Create. */
:root dialog.fv-report-card.fv-film[data-fv-embedded=true]{position:absolute;inset:var(--fv-header-h,56px) 0 0 0;width:auto;max-width:none;height:auto;max-height:none;margin:0;
  border:0;border-radius:0;padding:28px max(32px,calc((100% - 1120px) / 2)) 0;overflow-y:auto;z-index:30;box-shadow:none}
:root dialog.fv-report-card.fv-film[data-fv-embedded=true] > .fv-rc-actions{position:sticky;bottom:0;margin:16px 0 0;padding:12px 0 16px;background:inherit;border-top:1px solid var(--fv-line,#2a2a35)}
.fv-film details.fv-film-code{margin-top:10px}
.fv-film details.fv-film-code > summary{cursor:pointer;font-size:13px;color:var(--fv-fg3,#a8a398);padding:4px 0}
.fv-film details.fv-film-code[open] > summary{margin-bottom:4px}
.fv-film .fv-film-kicker{margin:0;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--fv-accent-ink,#f2b544);font-weight:600}
.fv-film h2{font-size:28px;margin:4px 0 16px}
.fv-film .fv-film-steps{list-style:none;margin:0 0 20px;padding:0;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.fv-film .fv-film-steps li{display:flex;flex-direction:column;gap:8px;margin:0;font-size:13px;font-weight:600;color:var(--fv-fg3,#a8a398)}
.fv-film .fv-film-steps li::before{content:"";height:4px;border-radius:2px;background:rgb(var(--fv-solid3,30 30 40))}
.fv-film .fv-film-steps li[data-state=done]{color:var(--fv-fg,#f4f1ea)}
.fv-film .fv-film-steps li[data-state=done]::before{background:var(--fv-accent-fill,#f2b544)}
.fv-film .fv-film-steps li[data-state=now]{color:var(--fv-accent-ink,#f2b544)}
.fv-film .fv-film-steps li[data-state=now]::before{background:color-mix(in srgb,var(--fv-accent-fill,#f2b544) 50%,transparent)}
.fv-film .fv-film-board{grid-template-columns:repeat(auto-fill,minmax(200px,1fr))!important;gap:16px!important;max-height:none!important;overflow:visible!important}
.fv-film .fv-film-shot{border:1px solid var(--fv-line,#2a2a35)!important;border-radius:16px!important;padding:10px!important;background:rgb(var(--fv-solid2,23 23 31));font-size:13px!important}
.fv-film .fv-film-shot img{border-radius:10px!important;background:rgb(var(--fv-solid3,30 30 40))!important}
.fv-film .fv-film-shot textarea{border-radius:8px;padding:6px 8px}
.fv-film .fv-film-shot-title{display:flex;gap:8px;align-items:flex-start;margin-bottom:6px;font-size:13px;line-height:1.4;color:var(--fv-fg2,#d8d3c8)}
.fv-film .fv-film-shot-title:has(.fv-film-shot-cut){flex-direction:column;gap:4px}
.fv-film .fv-film-shot-cut{flex:none;padding:1px 8px;border-radius:999px;border:1px solid #3d5a7a;color:#9cc4ee;font-size:11.5px;font-weight:600;white-space:nowrap}
.fv-film .fv-film-shot-label{display:block;margin:8px 0 2px;font-size:11.5px;font-weight:600;color:var(--fv-fg3,#a8a398)}
.fv-film .fv-film-shot-say{margin:4px 0;font-size:12px;color:var(--fv-fg3,#a8a398);min-height:1.3em}
/* Check's answer: the film in order, cutaways and the user's screens under the shot they cover. */
.fv-film .fv-film-shots{list-style:none;margin:10px 0 0;padding:0;display:flex;flex-direction:column;gap:6px;max-height:300px;overflow:auto}
.fv-film .fv-film-row{margin:0;padding:10px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:rgb(var(--fv-solid2,23 23 31))}
.fv-film .fv-film-row-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;font-size:13px;line-height:1.45}
.fv-film .fv-film-num{flex:none;display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;background:rgb(var(--fv-solid3,30 30 40));color:var(--fv-fg,#f4f1ea);font-weight:700;font-size:12px;align-self:center}
.fv-film .fv-film-sec{flex:none;color:var(--fv-accent-ink,#f2b544);font-weight:600;font-variant-numeric:tabular-nums}
.fv-film .fv-film-what{flex:1 1 300px;min-width:0;color:var(--fv-fg2,#d8d3c8)}
.fv-film .fv-film-tags{display:flex;flex-wrap:wrap;gap:4px;flex-basis:100%;padding-left:32px}
.fv-film .fv-film-tag{display:inline-flex;align-items:center;padding:1px 8px;border-radius:999px;font-size:11.5px;font-weight:600;border:1px solid var(--fv-line,#2a2a35);color:var(--fv-fg3,#a8a398)}
.fv-film .fv-film-tag-cast{color:var(--fv-fg2,#d8d3c8)}
.fv-film .fv-film-tag-cutaway{border-color:#3d5a7a;color:#9cc4ee}
.fv-film .fv-film-tag-screen{border-color:var(--fv-accent-line,#8a6a2a);color:var(--fv-accent-ink,#f2b544)}
.fv-film .fv-film-overs{list-style:none;margin:8px 0 0 32px;padding:0;display:flex;flex-direction:column;gap:4px}
.fv-film .fv-film-over{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;margin:0;font-size:12.5px;padding-left:10px;border-left:2px solid var(--fv-line,#2a2a35)}
.fv-film .fv-film-over[data-kind=screen]{border-left-color:var(--fv-accent-line,#8a6a2a)}
/* A started film followed on its page. */
.fv-film .fv-film-live{margin:12px 0;padding:16px 18px;border:1px solid var(--fv-line,#2a2a35);border-radius:14px;background:rgb(var(--fv-solid2,23 23 31))}
.fv-film .fv-film-live-head{margin:0 0 10px;font-size:16px;font-weight:700;color:var(--fv-fg,#f4f1ea)}
.fv-film .fv-film-live-bar{height:6px;border-radius:3px;background:rgb(var(--fv-solid3,30 30 40));overflow:hidden}
.fv-film .fv-film-live-bar i{display:block;height:100%;width:0;border-radius:inherit;background:var(--fv-accent-fill,#f2b544);transition:width .6s ease}
.fv-film .fv-film-live-detail{margin:10px 0 0;font-size:13px;color:var(--fv-fg2,#d8d3c8)}
.fv-film .fv-film-live-change{margin:10px 0 0 8px}
.fv-film .fv-film-edit{margin-top:14px;padding-top:12px;border-top:1px solid var(--fv-line,#2a2a35);display:flex;flex-direction:column;gap:12px}
.fv-film .fv-film-edit-shot{display:flex;flex-direction:column;gap:8px}
.fv-film .fv-film-edit-takes{display:flex;gap:10px;overflow-x:auto;padding-bottom:4px}
.fv-film .fv-film-edit-take{display:flex;flex-direction:column;gap:6px;flex:0 0 220px}
.fv-film .fv-film-edit-take video{width:220px;aspect-ratio:16/9;background:#000;border-radius:8px}
.fv-film .fv-film-edit-again{display:flex;gap:8px;flex-wrap:wrap}
.fv-film .fv-film-edit-again input{flex:1 1 280px;padding:7px 10px;border-radius:8px;border:1px solid var(--fv-line,#2a2a35);background:transparent;color:inherit;font:inherit}
.fv-film .fv-film-edit-actions{display:flex;gap:8px}
.fv-film .fv-film-edit-block{display:flex;flex-direction:column;gap:12px;padding:10px;border:1px solid var(--fv-line,#2a2a35);border-radius:10px}
.fv-film .fv-film-edit-move{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.fv-film .fv-film-edit-move .fv-film-edit-place{font-weight:600;margin-right:6px}
.fv-film .fv-film-live-open{margin-top:12px}
.fv-film .fv-film-live{position:relative}
.fv-film .fv-film-live .fv-film-live-hide{position:absolute;top:12px;right:12px;min-height:28px;padding:0 12px;font-size:12px}
.fv-film .fv-film-earlier:empty{display:none}
.fv-film .fv-film-earlier .fv-film-live{margin:0 0 16px}
.fv-film .fv-film-live[data-state=finished]{border-color:#3d7a52}
.fv-film .fv-film-live[data-state=failed],.fv-film .fv-film-live[data-state=cancelled]{border-color:#7a3d3d}
.fv-film .fv-film-live[data-state=failed] .fv-film-live-bar i,.fv-film .fv-film-live[data-state=cancelled] .fv-film-live-bar i{background:#c0605a}
.fv-film .fv-film-live[data-state=finished] .fv-film-live-bar i{background:#5fcf86}
/* The instructions, when the browser would not copy them: their own read-only box, apart from the reply. */
.fv-film .fv-film-manual{display:block;width:100%;margin:10px 0 0;font:12px/1.45 ui-monospace,monospace;border:1px dashed var(--fv-accent-line,#8a6a2a);border-radius:10px;padding:8px 10px}
.fv-film .fv-film-manual[hidden]{display:none}
/* The story-flow offer: one tick box and what it would change. */
.fv-film .fv-film-flow{margin:10px 0;padding:12px 14px;border:1px solid var(--fv-accent-line,#8a6a2a);border-radius:12px;background:color-mix(in srgb,var(--fv-accent-fill,#f2b544) 6%,transparent)}
.fv-film .fv-film-flow[data-on=false]{border-color:var(--fv-line,#2a2a35);background:transparent}
.fv-film .fv-film-flow label{display:flex;gap:8px;align-items:center;font-weight:600}
.fv-film .fv-film-flow ul{margin:6px 0 0 26px;padding:0}
.fv-film .fv-film-flow[data-on=false] ul{opacity:.6}
/* Screen recordings the script names: one row each, a themed Choose file button, and a drop target. */
.fv-film .fv-film-screen-picks{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:6px}
.fv-film .fv-film-screen-pick{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:0;padding:10px 12px;border:1px dashed var(--fv-line,#3a3a44);border-radius:12px}
.fv-film .fv-film-screen-pick[data-over=true]{border-color:var(--fv-accent-line,#8a6a2a);background:color-mix(in srgb,var(--fv-accent-fill,#f2b544) 8%,transparent)}
.fv-film .fv-film-screen-pick[data-state=done]{border-style:solid;border-color:#3d7a52}
.fv-film .fv-film-screen-pick[data-state=done] .fv-rc-note{color:#8fe0a9}
.fv-brand-form button{min-height:36px;padding:6px 16px;border-radius:12px;border:1px solid var(--fv-line,#2a2a35);background:rgb(var(--fv-solid2,23 23 31));color:inherit;font:inherit;cursor:pointer}
.fv-brand-form button.fv-rc-primary{background:var(--fv-accent-fill,#f2b544);border-color:transparent;color:var(--fv-on-accent,#1a1204);font-weight:600}
.fv-brand-form button:disabled{opacity:.5;cursor:default}
.fv-brand-form .fv-rc-note{color:var(--fv-fg2,#cdc8be);font-size:13px}
.fv-brand-form .fv-rc-fail{color:#f0b04b}
.fv-brand-form .fv-rc-actions{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;margin-top:12px}
dialog.fv-set .fv-brand-form .fv-rc-actions button{min-height:36px;padding:6px 16px;border-radius:12px;border:1px solid var(--fv-line,#2a2a35);background:rgb(var(--fv-solid2,23 23 31))}
dialog.fv-set .fv-brand-form .fv-rc-actions button.fv-rc-primary{background:var(--fv-accent-fill,#f2b544);border-color:transparent;color:var(--fv-on-accent,#1a1204)}
.st-pane .fv-brand-form{margin-top:12px;padding:16px;border:1px solid var(--fv-line,#2a2a35);border-radius:16px}
.fv-brand-form{margin-top:12px;padding-top:12px;border-top:1px solid var(--fv-line,#2a2a35)}
.fv-brand-form .fv-brand-title{margin:0 0 10px;font-size:15px;font-weight:650}
.fv-ens input[type=text]{min-height:36px;padding:6px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:var(--fv-shell-bg,#08080b);color:inherit;font:inherit}
.fv-ens input[type=text]:focus-visible{outline:2px solid var(--fv-focus,#f2b544);outline-offset:0}
.fv-ens .fv-ens-field{display:flex;flex-direction:column;gap:6px;margin:0 0 14px}
.fv-ens .fv-ens-label{font-weight:600;font-size:13px;color:var(--fv-fg,#f4f1ea)}
.fv-ens .fv-ens-picks{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.fv-ens .fv-ens-picks .fv-rc-note{margin:0;flex-basis:100%}
.fv-ens .fv-ens-pick{position:relative;display:inline-flex;align-items:center;min-height:32px;padding:0 14px;border-radius:999px;border:1px solid var(--fv-line,#2a2a35);background:rgb(var(--fv-solid2,23 23 31));font-size:13px}
.fv-ens .fv-ens-pick input{position:absolute;opacity:0;pointer-events:none}
.fv-ens .fv-ens-pick:has(input:checked){background:var(--fv-accent-soft,rgba(242,181,68,.16));border-color:var(--fv-accent-line,#8a6a2a);color:var(--fv-accent-ink,#f2b544);font-weight:600}
.fv-ens .fv-ens-pick:has(input:focus-visible){outline:2px solid var(--fv-focus,#f2b544);outline-offset:2px}
.fv-ens .fv-ens-opening{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:10px;border:1px dashed var(--fv-line,#2a2a35);border-radius:12px}
.fv-ens .fv-ens-opening[data-over]{border-color:var(--fv-accent-line,#8a6a2a);background:var(--fv-accent-soft,rgba(242,181,68,.08))}
.fv-ens .fv-ens-opening .fv-rc-note{margin:0;flex:1 1 180px;overflow-wrap:anywhere}
.fv-ens .fv-ens-thumb{width:64px;height:64px;object-fit:cover;border-radius:8px}
.fv-ens .fv-ens-file{position:relative;display:inline-flex;align-items:center;min-height:32px;padding:0 14px;border-radius:999px;border:1px solid var(--fv-line,#2a2a35);background:rgb(var(--fv-solid2,23 23 31));font-size:13px;font-weight:600}
.fv-ens .fv-ens-file:hover{border-color:var(--fv-accent-line,#8a6a2a)}
.fv-ens .fv-ens-file input{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%}
.fv-ens .fv-ens-file:focus-within{outline:2px solid var(--fv-focus,#f2b544);outline-offset:2px}
.fv-ens .fv-ens-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 12px}
.fv-ens .fv-ens-grid .fv-ens-wide{grid-column:1/-1}
.fv-ens .fv-ens-grid select,.fv-ens .fv-ens-grid input{width:100%;box-sizing:border-box}
.fv-ens input[type=number]{min-height:36px;padding:6px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:rgb(var(--fv-solid2,23 23 31));color:inherit;font:inherit}
.fv-ens input[type=number]:focus-visible{outline:2px solid var(--fv-focus,#f2b544);outline-offset:0}
.fv-rnotes input{min-height:36px;padding:6px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:rgb(var(--fv-solid2,23 23 31));color:inherit;font:inherit;box-sizing:border-box}
.fv-rnotes input:focus-visible{outline:2px solid var(--fv-focus,#f2b544);outline-offset:0}
.fv-rnotes span.fv-rc-note{margin:0}
@media (max-width:520px){.fv-ens .fv-ens-grid{grid-template-columns:1fr}}
.fv-film .fv-film-file{position:relative;display:inline-flex;align-items:center;min-height:32px;padding:0 14px;border-radius:999px;cursor:pointer;
  background:var(--fv-accent-fill,#f2b544);color:var(--fv-on-accent,#1a1204);font-weight:600;font-size:13px}
.fv-film .fv-film-file input{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%}
.fv-film .fv-film-file:focus-within{outline:2px solid var(--fv-focus,#f2b544);outline-offset:2px}
.fv-film .fv-film-screen-pick[data-state] .fv-film-file{opacity:.5;pointer-events:none}`;
let styled = false;
export function ensureStyle() { if (!styled) { document.head.append(el('style', css)); styled = true; } }

async function fetchCard(id, fresh, look = false) {
    const post = {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({id})};
    announce();   // the top bar's Tasks shows it while it runs
    const response = look ? await api.fetchApi('/freevideo/report-card/look', post)
        : fresh ? await api.fetchApi('/freevideo/report-card', post)
        : await api.fetchApi('/freevideo/report-card?' + new URLSearchParams({id}));
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.error || 'The check could not run.');
    return body;
}

export function openReportCard(id, t = (en) => en) {
    if (!styled) { const s = el('style', css); document.head.append(s); styled = true; }
    const dialog = el('dialog', null, 'fv-report-card');
    const body = el('div');
    const again = el('button', t('Check again', '重新检查'));
    // Wardrobe, set, hands and people: the picture reader uses the graphics card, so it runs only when asked.
    const lookButton = el('button', t('Ask the picture reader', '让看图模型检查'));
    const close = el('button', t('Close', '关闭'));
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    dialog.append(el('h2', t('Report card', '成绩单')), body, el('div', null, 'fv-rc-actions'));
    dialog.lastElementChild.append(lookButton, again, close);
    document.body.append(dialog);
    dialog.showModal();

    const show = (card) => {
        body.replaceChildren();
        again.textContent = card ? t('Check again', '重新检查') : t('Check now', '立即检查');
        if (!card) { body.append(el('p', t('Not checked yet. Check now looks at the faces, jumps, cuts and speech; it takes a few seconds.', '还没有检查。“立即检查”会查看人脸、跳帧、剪切和台词，只需几秒。'))); return; }
        body.append(el('p', card.passed ? t('Passed every check.', '全部通过。') : t('Needs another look.', '有问题需要处理。'),
            'fv-rc-verdict ' + (card.passed ? 'fv-rc-pass' : 'fv-rc-fail')));
        const list = el('ul');
        for (const row of [...card.faces, ...card.flags, ...(card.look?.flags || [])]) list.append(el('li', row.text));
        if (list.children.length) body.append(list);
        // Exposure is advice: it never fails a take, since a dark or pale picture may be the style.
        const light = card.exposure?.flags || [];
        if (light.length) {
            body.append(el('p', t('Light and colour (advice):', '光线和色彩（建议）：'), 'fv-rc-note'));
            const tips = el('ul'); for (const row of light) tips.append(el('li', row.text)); body.append(tips);
        }
        for (const note of [...(card.notes || []), ...(card.look?.notes || [])]) body.append(el('p', note, 'fv-rc-note'));
        if (!card.look) body.append(el('p', t('Wardrobe, set, hands and people not checked yet: use "Ask the picture reader".', '服装、场景、手和人数尚未检查。'), 'fv-rc-note'));
        if (card.trimmed_frames) body.append(el('p', t('The opening jump was cut ({count} frames); the original is kept beside the take.', '已剪掉开头跳帧。', { count: card.trimmed_frames }), 'fv-rc-note'));
        const pop = card.flags.find(f => f.check === 'pop' && f.frame <= 6);
        if (pop && !card.trimmed_frames) {
            const cut = el('button', t('Cut the opening jump', '剪掉开头跳帧'));
            cut.onclick = async () => {
                cut.disabled = true;
                const response = await api.fetchApi('/freevideo/report-card/trim', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({id})});
                const result = await response.json().catch(() => null);
                if (response.ok) show(result); else body.append(el('p', result?.error || 'Could not cut it.', 'fv-rc-fail'));
            };
            body.append(cut);
        }
    };
    const run = async (fresh, look = false) => {
        again.disabled = lookButton.disabled = true;
        body.replaceChildren(el('p', look ? t('Asking the picture reader about four frames…', '正在让看图模型检查…')
            : fresh ? t('Checking faces, pops, cuts, motion and speech…', '正在检查…') : t('Loading…', '加载中…')));
        try {
            const card = await fetchCard(id, fresh, look);
            if (!card && !fresh) return run(true);   // never checked: check it now
            show(card);
        } catch (error) { body.replaceChildren(el('p', error.message, 'fv-rc-fail')); }
        finally { again.disabled = lookButton.disabled = false; }
    };
    again.onclick = () => run(true);
    lookButton.onclick = () => run(false, true);
    run(false);
    finishControls(id, t, body, dialog.lastElementChild);
}

// Brand finisher (plan step 4.1) and export sizes (4.4): a brand choice, Finish with brand and Export sizes put in
// `actions`; what happens is said in `body`.
export function finishControls(id, t, body, actions) {
    return api.fetchApi('/freevideo/brands').then(r => r.json()).then(list => {
        list = Array.isArray(list) ? list : [];   // Export sizes shows even with no brand preset
        const pick = el('select');
        for (const b of list) { const o = el('option', b.name); o.value = b.id; pick.append(o); }
        const go = el('button', t('Finish with brand', '加品牌片尾'));
        go.onclick = async () => {
            go.disabled = true;
            const note = el('p', t('Finishing: end card, look and sound…', '正在加片尾…'), 'fv-rc-note'); body.append(note);
            announce();   // the top bar's Tasks shows it while it runs
            const response = await api.fetchApi('/freevideo/finish', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({id, brand: pick.value})});
            const result = await response.json().catch(() => null);
            note.textContent = response.ok ? t('Finished. Saved as {file} in the output folder\'s “finished” folder.', '完成了，已保存到输出文件夹的 finished 里：{file}').replace('{file}', String(result.video).split(/[\\/]/).pop()) : (result?.error || t('Could not finish it.', '没能完成。'));
            note.className = response.ok ? 'fv-rc-pass' : 'fv-rc-fail';
            go.disabled = false;
        };
        const pack = el('button', t('Export sizes', '导出尺寸'));
        pack.title = t('9:16, 4:5, 1:1 and 16:9, framed on the faces, finished with the chosen brand', '9:16、4:5、1:1、16:9，按人脸取景，并加所选品牌');
        pack.onclick = async () => {
            pack.disabled = true;
            const note = el('p', t('Exporting four sizes…', '正在导出四种尺寸…'), 'fv-rc-note'); body.append(note);
            announce();   // the top bar's Tasks shows it while it runs
            const response = await api.fetchApi('/freevideo/export-pack', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({id, brand: list.length ? pick.value : null})});
            const result = await response.json().catch(() => null);
            note.textContent = response.ok ? t('Exported {count} sizes into the output folder: {files}', '已导出 {count} 种尺寸到输出文件夹：{files}').replace('{count}', String(result.videos.length)).replace('{files}', result.videos.map(v => String(v).split(/[\\/]/).pop()).join(', ')) : (result?.error || t('Could not export it.', '没能导出。'));
            note.className = response.ok ? 'fv-rc-pass' : 'fv-rc-fail';
            pack.disabled = false;
        };
        // A brand is made right here: with none yet, a line says what one is and New brand opens the form.
        const make = el('button', list.length ? t('New brand', '新建品牌') : t('Make a brand', '创建品牌'));
        make.title = t('Your end card, music and a small line, used by Finish with brand', '片尾卡、配乐和一行小字，供“加品牌片尾”使用');
        const intro = list.length ? null : el('p', t('No brand yet. Make one to add your end card, music and look to finished videos.', '还没有品牌。创建一个，就能给成片加上片尾卡、配乐和调色。'), 'fv-rc-note');
        if (intro) body.append(intro);
        make.onclick = () => {
            make.hidden = true; intro?.remove();
            body.append(brandForm(t, made => {
                actions.querySelectorAll('select, button').forEach(node => { if (!node.matches('.fv-rc-close')) node.remove(); });
                finishControls(id, t, body, actions).then(() => { const choice = actions.querySelector('select'); if (choice) choice.value = made.id; });
            }, () => { make.hidden = false; if (intro) body.append(intro); }));
        };
        actions.prepend(...(list.length ? [pick, go] : []), pack, make);
        (list.length ? go : make).classList.add('fv-rc-primary');
    }).catch(() => {});
}

// The New brand form: a name, the end card (and one for the other shape), music and a small line under the card.
export function brandForm(t, onMade, onCancel = () => {}) {
    const form = el('div', null, 'fv-ens fv-brand-form');
    const field = (label, input, note) => { const box = el('label', null, 'fv-ens-field'); box.append(el('span', label, 'fv-ens-label'), input); if (note) box.append(el('span', note, 'fv-rc-note')); return box; };
    const chooser = (label, accept, hint) => {
        const input = el('input'); input.type = 'file'; input.accept = accept;
        const button = el('label', label, 'fv-ens-file'); button.prepend(input);
        const thumb = el('img', null, 'fv-ens-thumb'); thumb.alt = ''; thumb.hidden = true;
        const name = el('span', hint, 'fv-rc-note');
        const box = el('div', null, 'fv-ens-opening'); box.append(thumb, button, name);
        input.addEventListener('change', () => {
            const file = input.files[0]; if (!file) return;
            name.textContent = file.name;
            if (file.type.startsWith('image/')) { if (thumb.src) URL.revokeObjectURL(thumb.src); thumb.src = URL.createObjectURL(file); thumb.hidden = false; }
        });
        return {box, input};
    };
    const name = el('input'); name.type = 'text'; name.maxLength = 60; name.placeholder = t('e.g. My shop', '例如：我的店');
    const card = chooser(t('Choose a picture', '选择图片'), 'image/*', t('A full-screen picture: your logo, name and call to action. Tall (9:16) suits phone videos.', '整屏图片：标志、名称和行动号召。竖版（9:16）适合手机视频。'));
    const wide = chooser(t('Choose a picture', '选择图片'), 'image/*', t('Optional: the same card drawn for the other shape (16:9 for wide videos).', '可选：同一张片尾卡的另一种比例（宽屏视频用 16:9）。'));
    const music = chooser(t('Choose music', '选择音乐'), 'audio/*,.mp3,.wav,.flac,.m4a,.aac,.ogg', t('Optional: plays under the voice and fades out at the end.', '可选：在人声下方播放，结尾淡出。'));
    const line = el('input'); line.type = 'text'; line.maxLength = 120; line.placeholder = t('Optional, e.g. 18+ only. Made with AI.', '可选，例如：仅限 18 岁以上。AI 制作。');
    const say = el('p', null, 'fv-rc-note');
    const save = el('button', t('Save brand', '保存品牌'), 'fv-rc-primary'); save.type = 'button';
    const cancel = el('button', t('Cancel', '取消')); cancel.type = 'button';
    const buttons = el('div', null, 'fv-rc-actions'); buttons.append(cancel, save);
    form.append(el('h3', t('New brand', '新建品牌'), 'fv-brand-title'), field(t('Name', '名称'), name), field(t('End card', '片尾卡'), card.box),
        field(t('End card for the other shape', '另一比例的片尾卡'), wide.box), field(t('Music', '音乐'), music.box), field(t('Small line under the card', '片尾卡下方的小字'), line), say, buttons);
    cancel.onclick = () => { form.remove(); onCancel(); };
    save.onclick = async () => {
        if (!name.value.trim()) { say.className = 'fv-rc-fail'; say.textContent = t('Give the brand a name.', '请给品牌起个名字。'); name.focus(); return; }
        if (!card.input.files[0]) { say.className = 'fv-rc-fail'; say.textContent = t('Choose the end card picture.', '请选择片尾卡图片。'); return; }
        const data = new FormData();
        data.append('name', name.value.trim()); data.append('line', line.value.trim()); data.append('card', card.input.files[0]);
        if (wide.input.files[0]) data.append('wide', wide.input.files[0]);
        if (music.input.files[0]) data.append('music', music.input.files[0]);
        save.disabled = true; say.className = 'fv-rc-note'; say.textContent = t('Saving…', '正在保存…');
        try {
            const response = await api.fetchApi('/freevideo/brands', {method: 'POST', headers: {'X-FreeVideo-Library': '1'}, body: data});
            const result = await response.json().catch(() => null);
            if (!response.ok) throw new Error(result?.error || t('Could not save the brand.', '没能保存品牌。'));
            form.replaceWith(el('p', t('Saved “{name}”. Finish with brand and the film page can use it now.', '已保存“{name}”。“加品牌片尾”和影片页面现在都能用它。').replace('{name}', result.name), 'fv-rc-pass'));
            onMade(result);
        } catch (error) { say.className = 'fv-rc-fail'; say.textContent = error.message; save.disabled = false; }
    };
    requestAnimationFrame(() => name.focus());
    return form;
}

// Finish and share on its own (the result's next steps): the brand finish and the social sizes for one take.
export function openFinish(id, t = (en) => en) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card');
    const body = el('div');
    body.append(el('p', t('Finish adds your brand: the end card after the last spoken word, the logo, the look and music under the voice. '
        + 'Export sizes makes 9:16, 4:5, 1:1 and 16:9 versions framed on the faces, ready for social posts.',
        '加品牌：在最后一句台词后加片尾、标志、调色和配乐。导出尺寸：按人脸取景，生成 9:16、4:5、1:1 和 16:9 版本，可直接发布。'), 'fv-rc-note'));
    const close = el('button', t('Close', '关闭'), 'fv-rc-close'); close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    const actions = el('div', null, 'fv-rc-actions'); actions.append(close);
    dialog.append(el('h2', t('Finish and share', '成片与分享')), body, actions);
    document.body.append(dialog); dialog.showModal();
    finishControls(id, t, body, actions);
}

// Best take first among several (plan step 1.2): each take's Report Card is made where missing, then ranked.
export function openRanking(ids, t = (en) => en) {
    if (!styled) { const s = el('style', css); document.head.append(s); styled = true; }
    const dialog = el('dialog', null, 'fv-report-card');
    const body = el('div');
    const close = el('button', t('Close', '关闭'));
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    dialog.append(el('h2', t('Best take', '最佳版本')), body, el('div', null, 'fv-rc-actions'));
    dialog.lastElementChild.append(close);
    document.body.append(dialog);
    dialog.showModal();
    body.append(el('p', t('Checking {count} takes…', '正在检查 {count} 个版本…', { count: ids.length })));
    (async () => {
        try {
            announce();   // the top bar's Tasks shows it while it runs
            const response = await api.fetchApi('/freevideo/report-card/rank', {method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({ids})});
            const cards = await response.json().catch(() => null);
            if (!response.ok) throw new Error(cards?.error || 'The check could not run.');
            body.replaceChildren();
            cards.forEach((card, place) => {
                const row = el('div', null, 'fv-rc-take');
                const image = el('img'); image.src = api.apiURL('/freevideo/library/thumbnail?' + new URLSearchParams({id: card.id})); image.alt = '';
                const words = el('div');
                words.append(el('div', (place === 0 ? t('Best', '最佳') + ' · ' : '#' + (place + 1) + ' · ') + (card.passed ? t('Passed', '通过') : t('Needs another look', '有问题')),
                    card.passed ? 'fv-rc-pass' : 'fv-rc-fail'));
                for (const face of card.faces) words.append(el('div', face.text, 'fv-rc-note'));
                const problems = [...card.flags, ...(card.look?.flags || [])].length;
                if (problems) words.append(el('div', t('{count} flags', '{count} 个问题', { count: problems }), 'fv-rc-note'));
                const open = el('button', t('Report card', '成绩单')); open.onclick = () => openReportCard(card.id, t);
                const show = el('button', t('Open', '打开'));
                show.onclick = async () => { dialog.close(); (await import('./library.js')).openLibrary(t, {selectedWork: card.id}); };
                row.append(image, words, show, open);
                body.append(row);
            });
        } catch (error) { body.replaceChildren(el('p', error.message, 'fv-rc-fail')); }
    })();
}

// Film continuity (plan step 1.3): colour shot to shot, and on request set and wardrobe at every cut.
export function openContinuity(ids, t = (en) => en) {
    if (!styled) { const s = el('style', css); document.head.append(s); styled = true; }
    const dialog = el('dialog', null, 'fv-report-card');
    const body = el('div');
    const lookButton = el('button', t('Ask the picture reader', '让看图模型检查'));
    const close = el('button', t('Close', '关闭'));
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    dialog.append(el('h2', t('Continuity', '连贯性')), body, el('div', null, 'fv-rc-actions'));
    dialog.lastElementChild.append(lookButton, close);
    document.body.append(dialog);
    dialog.showModal();
    const run = async (look) => {
        lookButton.disabled = true;
        body.replaceChildren(el('p', look ? t('Comparing every cut…', '正在比较每个剪接点…') : t('Comparing colour across {count} shots…', '正在比较 {count} 个镜头的颜色…', { count: ids.length })));
        try {
            announce();   // the top bar's Tasks shows it while it runs
            const response = await api.fetchApi('/freevideo/report-card/continuity', {method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify({ids, look})});
            const result = await response.json().catch(() => null);
            if (!response.ok) throw new Error(result?.error || 'The check could not run.');
            body.replaceChildren(el('p', result.passed ? t('The shots match.', '镜头之间一致。') : t('Some shots do not match.', '有镜头不一致。'),
                'fv-rc-verdict ' + (result.passed ? 'fv-rc-pass' : 'fv-rc-fail')));
            const list = el('ul');
            for (const flag of result.flags) list.append(el('li', flag.text));
            if (list.children.length) body.append(list);
            for (const note of result.notes) body.append(el('p', note, 'fv-rc-note'));
        } catch (error) { body.replaceChildren(el('p', error.message, 'fv-rc-fail')); }
        finally { lookButton.disabled = false; }
    };
    lookButton.onclick = () => run(true);
    run(false);
}
