const BASE = '/admin-api/videos';

async function request(path: string, token: string, options: RequestInit = {}) {
	const response = await fetch(`${BASE}${path}`, {
		...options,
		headers: {
			Authorization: `Bearer ${token}`,
			Accept: 'application/json',
			...(options.body ? { 'Content-Type': 'application/json' } : {}),
			...(options.headers ?? {})
		}
	});
	if (!response.ok) {
		let message = `Video request failed (${response.status})`;
		try {
			const body = await response.json();
			message = Array.isArray(body.detail)
				? body.detail.map((item: any) => item.msg).join('; ')
				: (body.detail ?? message);
		} catch {}
		throw new Error(message);
	}
	return response.json();
}

export const getVideoConfig = (token: string) => request('/config', token);
export const listVideoJobs = (token: string) => request('/jobs', token);
export const submitVideoJob = (token: string, payload: object) =>
	request('/jobs', token, { method: 'POST', body: JSON.stringify(payload) });
export const pollVideoJob = (token: string, id: string) => request(`/jobs/${id}`, token);

export async function fetchVideoContent(token: string, id: string, download = false) {
	const response = await fetch(`${BASE}/jobs/${id}/content${download ? '?download=true' : ''}`, {
		headers: { Authorization: `Bearer ${token}` }
	});
	if (!response.ok) {
		throw new Error((await response.json().catch(() => ({}))).detail ?? `Video download failed (${response.status})`);
	}
	return response.blob();
}
