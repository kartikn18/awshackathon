import { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './style.css';
import { demo, load, login, setStatus } from './api';

const NEXT = { reported: 'acknowledged', acknowledged: 'dispatched', dispatched: 'resolved' };
const COLORS = { low: '#2e9e5b', elevated: '#d9a400', high: '#e8720c', critical: '#d32f2f' };

function MapView({ incidents, cells }) {
  const el = useRef(null);
  const map = useRef(null);
  const layer = useRef(null);
  useEffect(() => {
    map.current = L.map(el.current).setView([28.43, 77.01], 12);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors' }).addTo(map.current);
    layer.current = L.layerGroup().addTo(map.current);
    return () => map.current.remove();
  }, []);
  useEffect(() => {
    layer.current.clearLayers();
    cells.forEach((c) => L.circle([c.lat, c.lng], { radius: 600, color: COLORS[c.level], fillOpacity: 0.25 })
      .bindTooltip(`Risk ${c.score} (${c.level})`).addTo(layer.current));
    incidents.filter((i) => !['resolved', 'cancelled'].includes(i.status))
      .forEach((i) => L.circleMarker([i.lat, i.lng], { radius: 9, color: '#b00020', fillOpacity: 0.9 })
        .bindTooltip(`${i.tier || 'new'}: ${i.status}`).addTo(layer.current));
  }, [incidents, cells]);
  return <div ref={el} className="map" />;
}

function Login({ onDone }) {
  const [error, setError] = useState('');
  const submit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try { await login(f.get('email'), f.get('password')); onDone(); } catch (err) { setError(err.message); }
  };
  return (
    <form className="login" onSubmit={submit}>
      <h1>CrashGrid authority sign-in</h1>
      <input name="email" type="email" placeholder="Email" required />
      <input name="password" type="password" placeholder="Password" required />
      <button>Sign in</button>
      <p className="error">{error}</p>
    </form>
  );
}

function Dashboard() {
  const [data, setData] = useState({ incidents: [], cells: [], hotspots: [] });
  const [error, setError] = useState('');
  const refresh = useCallback(() => load().then((d) => { setData({ ...d }); setError(''); }).catch((e) => setError(e.message)), []);
  useEffect(() => { refresh(); const t = setInterval(refresh, 10000); return () => clearInterval(t); }, [refresh]);
  const advance = async (i) => {
    try { await setStatus(i.incidentId, NEXT[i.status]); await refresh(); } catch (e) { setError(e.message); }
  };
  return (
    <main>
      <aside>
        <h1>CrashGrid</h1>
        {demo && <p className="demo">Sample data: no backend configured.</p>}
        <p className="error">{error}</p>
        <h2>Incidents</h2>
        {data.incidents.map((i) => (
          <article key={i.incidentId}>
            <strong>{i.tier || 'processing'} · {i.status}</strong>
            <p>{i.summary}</p>
            <small>{new Date(i.createdAt * 1000).toLocaleString()}</small>
            {NEXT[i.status] && <button onClick={() => advance(i)}>Mark {NEXT[i.status]}</button>}
          </article>
        ))}
        <h2>Hotspots</h2>
        <ol>{data.hotspots.map((h) => <li key={h.geohash6}>{h.geohash6}: {h.count}</li>)}</ol>
      </aside>
      <MapView incidents={data.incidents} cells={data.cells} />
    </main>
  );
}

function App() {
  const [signedIn, setSignedIn] = useState(demo);
  return signedIn ? <Dashboard /> : <Login onDone={() => setSignedIn(true)} />;
}

createRoot(document.getElementById('root')).render(<App />);
