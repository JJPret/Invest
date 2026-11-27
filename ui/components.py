"""HTML layout and browser refresh behavior."""

PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>BTC Market Structure</title>
<style>
*{box-sizing:border-box} body{font:16px 'Segoe UI',sans-serif;margin:0;background:#f1f5f8;color:#19283b}
main{max-width:1440px;margin:auto;padding:clamp(16px,4vw,48px)}
h1{font-size:clamp(28px,5vw,48px);margin:0 0 6px;letter-spacing:-.04em}
p{margin:0 0 22px} form{display:flex;align-items:end;gap:12px;flex-wrap:wrap;margin-bottom:12px}
label{display:grid;gap:6px;font-size:14px} input,button{font:inherit;padding:8px 12px;border:1px solid #8495a7;border-radius:6px}
button{background:#123653;color:white;cursor:pointer} #status{min-height:24px;margin:0 0 10px}
#chart{background:white;border-radius:12px;overflow:hidden;border:1px solid #dce5ed}
</style>
<main><h1>BTC Market Structure</h1><p>__VENUE__ BTCUSDT spot and USDT perpetual</p>
<p>Historical candles, open interest and settled funding are plotted by exchange time.</p>
<form><label>Start date (UTC)<input name="start" type="date"></label>
<label>End date (UTC)<input name="end" type="date"></label><button>Apply range</button></form>
<div id="status" role="status"></div><div id="chart"></div></main>
<script src="/plotly.js"></script>
<script>
const form = document.querySelector('form');
const status = document.querySelector('#status');
let range = '';
let revision = 0;
async function refresh() {
  const request = ++revision;
  try {
    const response = await fetch('/figure?' + range);
    if (!response.ok) throw new Error(await response.text());
    const payload = await response.json();
    if (request !== revision) return;
    await Plotly.react('chart', payload.data, payload.layout, {responsive:true,displaylogo:false});
    status.textContent = range ? 'Selected UTC range · refreshes every minute' :
      'Latest two UTC dates · refreshes every minute';
  } catch (error) {
    if (request === revision) status.textContent = error.message;
  }
}
form.addEventListener('submit', (event) => {
  event.preventDefault();
  range = new URLSearchParams([...new FormData(form)].filter(([, value]) => value)).toString();
  refresh();
});
refresh();
setInterval(refresh, 60000);
</script></html>
"""


