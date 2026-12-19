const { VITE_API_URL: URL, VITE_REGION: REGION, VITE_CLIENT_ID: CLIENT } = import.meta.env;
export const demo = !URL;
let token = null;

export async function login(email, password) {
  const r = await fetch(`https://cognito-idp.${REGION}.amazonaws.com/`, {
    method: 'POST',
    headers: { 'content-type': 'application/x-amz-json-1.1', 'x-amz-target': 'AWSCognitoIdentityProviderService.InitiateAuth' },
    body: JSON.stringify({ AuthFlow: 'USER_PASSWORD_AUTH', ClientId: CLIENT, AuthParameters: { USERNAME: email, PASSWORD: password } }),
  });
  const data = await r.json();
  if (!data.AuthenticationResult) throw new Error(data.message || 'Sign-in needs another step (check the account).');
  token = data.AuthenticationResult.IdToken;
}

async function call(path, method = 'GET', body) {
  const r = await fetch(URL + path, {
    method, headers: { authorization: token, 'content-type': 'application/json' },
    body: body && JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || data.message || r.statusText);
  return data;
}

const now = Math.floor(Date.now() / 1000);
const sample = {
  incidents: [{ incidentId: 'sample-1', lat: 28.4595, lng: 77.0266, createdAt: now - 120, status: 'reported', tier: 'confirmed', summary: 'Possible accident reported (sample data).' }],
  cells: [{ geohash6: 'sample-a', lat: 28.4089, lng: 76.994, score: 74, level: 'high' }],
  hotspots: [{ geohash6: 'sample-a', count: 3 }],
};

export async function load() {
  if (demo) return sample;
  const [i, c, h] = await Promise.all([call('/incidents'), call('/risk-cells'), call('/analytics/hotspots')]);
  return { incidents: i.incidents, cells: c.cells, hotspots: h.hotspots };
}

export async function setStatus(id, status) {
  if (demo) { sample.incidents.find((i) => i.incidentId === id).status = status; return; }
  await call(`/incidents/${id}/status`, 'PATCH', { status });
}
