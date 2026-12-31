"""Local-only typography and colors. No external fonts or JavaScript."""

CSS = """
<style>
:root { --ink:#192841; --muted:#60718b; --line:#dce4ef; --blue:#2855d8;
    --cm-mono:'Cascadia Code','SFMono-Regular',Consolas,'Liberation Mono',monospace; }
[data-testid="stAppViewContainer"], .stApp { background:#f4f6fa; color:var(--ink); }
.stMainBlockContainer { max-width:1420px; padding:1.55rem clamp(1rem,4vw,4.5rem) 4rem; }
[data-testid="stHeader"] { background:transparent; height:0; }
[data-testid="stToolbar"], [data-testid="stDecoration"], #MainMenu, footer { display:none; }
.stApp button { border-radius:9px; font-weight:550; min-height:40px; }
.stApp button[kind="primary"] { background:var(--blue); border-color:var(--blue); color:white; }
.stApp button[kind="primary"]:hover { background:#153cb6; color:white; }
.stApp [data-testid="stTextArea"] textarea { font:14px/1.65 var(--cm-mono); tab-size:4; }
.st-key-source, .st-key-findings, .st-key-online {
    background:white; border:1px solid var(--line); border-radius:15px;
    box-shadow:0 3px 12px #203c6606; padding:1.15rem; min-width:0; }
.cm-brand,.cm-file,.cm-title,.cm-heading { display:flex; align-items:center; gap:11px; color:var(--ink); }
.cm-brand { padding:0 0 19px; border-bottom:1px solid #d6dfec; margin-bottom:4px; }
.cm-logo { border-radius:11px; background:var(--blue); width:39px; height:39px;
    box-shadow:0 3px 7px #365fd328; position:relative; flex-shrink:0; }
.cm-logo::before,.cm-logo::after,.cm-logo i { content:""; display:block; position:absolute;
    width:10px; height:10px; top:14px; border:solid white; border-width:0 2.5px 2.5px 0; }
.cm-logo::before { left:7px; transform:rotate(135deg); }
.cm-logo::after { right:7px; transform:rotate(-45deg); }
.cm-logo i { width:6px; height:10px; left:16px; top:13px; transform:rotate(40deg); }
.cm-brand strong { font-family:Inter,Arial,sans-serif; font-size:24px; font-weight:750; letter-spacing:-.9px; }
.cm-divider { width:1px; height:20px; margin:0 5px; background:#cad5e4; }
.cm-subtitle { font-size:15px; color:#4e617e; }
.cm-version,.cm-meta { margin-left:auto; color:var(--muted); font-size:13px; white-space:nowrap; }
.cm-version { font:13px var(--cm-mono); }
.cm-file { min-height:38px; }
.cm-file strong { font:600 16px var(--cm-mono); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cm-py { font:700 11px var(--cm-mono); display:inline-block; padding:6px; border-radius:6px;
    background:#e8efff; color:var(--blue); }
.cm-edited { font-size:12px; color:#82510e; white-space:nowrap; }
.cm-heading { font-size:18px; font-weight:680; min-height:38px; }
.cm-count { color:var(--blue); font:600 14px var(--cm-mono); background:#e9efff;
    padding:3px 9px; border-radius:100px; }
.cm-code { border-radius:11px; overflow:auto; max-height:610px; min-height:400px; margin:0;
    background:#152037; color:#edf3ff; font:14px/1.8 var(--cm-mono); tab-size:4; }
.cm-code>div { padding:17px 0; width:max-content; min-width:100%; }
.cm-row { display:flex; align-items:stretch; position:relative; padding-right:19px; }
.cm-text { white-space:pre; }
.cm-lineno { width:50px; margin-right:14px; padding-right:13px; font-variant-numeric:tabular-nums;
    flex-shrink:0; color:#8d9fbd; text-align:right; user-select:none; border-right:1px solid #344360; }
.cm-code .k,.cm-code .kn,.cm-code .kc,.cm-code .ow { color:#d5b1ff; }
.cm-code .nc, .cm-code .nf { color:#87d4ff; }
.cm-code .s, .cm-code .s2, .cm-code .s1,.cm-code .sd,.cm-code .sa,.cm-code .si { color:#a1e4c9; }
.cm-code .c1,.cm-code .cm,.cm-more { color:#94a9c5; }
.cm-code .mi,.cm-code .mf,.cm-code .nb { color:#ffd28a; }
.cm-code .o,.cm-code .p { color:#b8c5e0; }
.cm-more { padding:12px 20px; font-size:13px; }
.CRITICAL { --fg:#b42640; --bg:#ffe8eb; --marker:#ff7f97; --shade:#fb718520; }
.HIGH { --fg:#a64b0b; --bg:#ffeddc; --marker:#ffb260; --shade:#fbbf2416; }
.MEDIUM { --fg:#815400; --bg:#fff4cd; --marker:#ffde76; --shade:#ffe57813; }
.LOW { --fg:#1551a1; --bg:#e6efff; --marker:#87baff; --shade:#60a5fa19; }
.cm-row { background:var(--shade,transparent); }
.cm-row .cm-lineno::before { content:""; position:absolute; top:10px; left:9px;
    background:var(--marker,transparent); width:6px; height:6px; border-radius:6px; }
.cm-row:hover { background:#9db6fc28; }
.cm-title { gap:9px; }
.cm-title strong { font-size:15px; line-height:1.5; font-weight:650; overflow-wrap:anywhere; }
.cm-severity { color:var(--fg); background:var(--bg); font-size:12px; font-weight:650;
    line-height:21px; padding:0 8px; border-radius:5px; flex-shrink:0; }
.cm-issue { padding:15px 0; border-top:1px solid #e7ecf4; }
.cm-issue code { display:block; font:13px/1.5 var(--cm-mono); color:#2f4668;
    background:#f4f6fa; overflow-x:auto; white-space:pre; border-radius:6px; margin:9px 0; padding:6px 10px; }
.cm-issue details>summary { color:#3f5f95; font-size:13px; cursor:pointer; padding-top:5px; }
.cm-issue details p,.cm-suggestion { font-size:14px; line-height:1.7; color:#465a76; overflow-wrap:anywhere; }
.cm-issue details p { margin:5px 0 0; }
.cm-trace { list-style:none; padding:0; margin:0; }
.cm-trace li { display:flex; justify-content:space-between; padding:6px 0;
    font-size:14px; color:#41536f; border-bottom:1px solid #e8edf5; }
.cm-trace code { font:13px var(--cm-mono); color:#3d5481; background:transparent; }
@media(max-width:760px){
    .stMainBlockContainer { padding:1rem .85rem 2rem; }
    .cm-subtitle { font-size:13px; } .cm-brand { gap:8px; }
    .cm-divider { margin:0 2px; } .cm-brand strong { font-size:21px; }
    .cm-code { font-size:13px; min-height:230px; max-height:420px; }
    .cm-code>div { width:100%; }
    .cm-row { padding-right:8px; }
    .cm-lineno { width:39px; padding-right:8px; margin-right:9px; }
    .cm-row .cm-lineno::before { left:5px; width:5px; height:5px; }
    .cm-text { min-width:0; white-space:pre-wrap; overflow-wrap:anywhere; }
    .cm-version { font-size:11px; }
    .cm-brand { flex-wrap:wrap; }
    .cm-title { gap:6px; }
    .cm-issue code { white-space:pre-wrap; overflow-wrap:anywhere; }
    .st-key-source, .st-key-findings, .st-key-online {padding:.85rem;}
}
</style>
"""
