const BASE = '/admin-api/collaboration';
// Administrator-only collaboration analytics already exposed by the Admin API.
const ADMIN_BASE = '/admin-api/admin/collaboration';

async function request(path: string, token: string, options: RequestInit = {}) {
	const response = await fetch(`${BASE}${path}`, {
		...options,
		headers: {
			Authorization: `Bearer ${token}`,
			'Content-Type': 'application/json',
			...(options.headers ?? {})
		}
	});
	if (!response.ok) {
		let message = `Request failed (${response.status})`;
		try {
			message = (await response.json()).detail ?? message;
		} catch {}
		throw new Error(message);
	}
	return response.status === 204 ? null : response.json();
}

export const listProjects = (token: string) => request('/projects', token);
export const createProject = (token: string, name: string) =>
	request('/projects', token, { method: 'POST', body: JSON.stringify({ name }) });
export const getProject = (token: string, id: string) => request(`/projects/${id}`, token);
export const addMember = (token: string, projectId: string, member: object) =>
	request(`/projects/${projectId}/members`, token, { method: 'POST', body: JSON.stringify(member) });
export const updateMember = (token: string, projectId: string, email: string, role: string, expectedVersion: number) =>
	request(`/projects/${projectId}/members/${encodeURIComponent(email)}`, token, { method: 'PATCH', body: JSON.stringify({ role, expected_version: expectedVersion }) });
export const removeMember = (token: string, projectId: string, email: string) =>
	request(`/projects/${projectId}/members/${encodeURIComponent(email)}`, token, { method: 'DELETE' });
export const createChat = (token: string, projectId: string, title: string) =>
	request(`/projects/${projectId}/chats`, token, { method: 'POST', body: JSON.stringify({ title }) });
export const getChat = (token: string, chatId: string) => request(`/chats/${chatId}`, token);
export const getMessages = (token: string, chatId: string) => request(`/chats/${chatId}/messages`, token);
export const syncChat = (token: string, chatId: string, afterSequence = 0, updatedAfter?: string) => {
	const query = new URLSearchParams({ after_sequence: `${afterSequence}` });
	if (updatedAfter) query.set('updated_after', updatedAfter);
	return request(`/chats/${chatId}/sync?${query}`, token);
};
export const getActivity = (token: string, projectId: string) => request(`/projects/${projectId}/activity`, token);
export const sendMessage = (token: string, chatId: string, content: string) =>
	request(`/chats/${chatId}/messages`, token, { method: 'POST', body: JSON.stringify({ content }) });
export const cancelAiJob = (token: string, jobId: string) => request(`/ai-jobs/${jobId}/cancel`, token, { method: 'POST' });
export const retryAiJob = (token: string, jobId: string) => request(`/ai-jobs/${jobId}/retry`, token, { method: 'POST' });
export const renameProject = (token: string, projectId: string, name: string, expectedVersion: number) => request(`/projects/${projectId}`, token, { method: 'PATCH', body: JSON.stringify({ name, expected_version: expectedVersion }) });
export const archiveProject = (token: string, projectId: string, expectedVersion: number, restore = false) => request(`/projects/${projectId}/${restore ? 'restore' : 'archive'}`, token, { method: 'POST', body: JSON.stringify({ expected_version: expectedVersion }) });
export const transferOwnership = (token: string, projectId: string, memberEmail: string, expectedVersion: number) => request(`/projects/${projectId}/transfer-ownership`, token, { method: 'POST', body: JSON.stringify({ member_email: memberEmail, expected_version: expectedVersion }) });
export const listNotifications = (token: string) => request('/notifications', token);
export const readNotification = (token: string, id: string) => request(`/notifications/${id}/read`, token, { method: 'POST' });
export const getUnread = (token: string) => request('/unread', token);
export const markChatRead = (token: string, chatId: string) => request(`/chats/${chatId}/read`, token, { method: 'POST' });
export const getReactions = (token: string, messageId: string) => request(`/messages/${messageId}/reactions`, token);
export const addReaction = (token: string, messageId: string, emoji: string) => request(`/messages/${messageId}/reactions/${encodeURIComponent(emoji)}`, token, { method: 'PUT' });
export const removeReaction = (token: string, messageId: string, emoji: string) => request(`/messages/${messageId}/reactions/${encodeURIComponent(emoji)}`, token, { method: 'DELETE' });
export const listFiles = (token: string, projectId: string) => request(`/projects/${projectId}/files`, token);
export async function uploadProjectFile(token: string, projectId: string, file: File) {
	const body = new FormData(); body.append('upload', file);
	const response = await fetch(`${BASE}/projects/${projectId}/files`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body });
	if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail ?? `Upload failed (${response.status})`);
	return response.json();
}
export const deleteProjectFile = (token: string, id: string) => request(`/files/${id}`, token, { method: 'DELETE' });
export async function downloadProjectFile(token: string, item: any) {
	const response = await fetch(`${BASE}/files/${item.id}`, { headers: { Authorization: `Bearer ${token}` } });
	if (!response.ok) throw new Error(`Download failed (${response.status})`);
	const url = URL.createObjectURL(await response.blob()); const link = document.createElement('a');
	link.href = url; link.download = item.original_name; link.click(); URL.revokeObjectURL(url);
}

// Administrators only. The endpoint returns 403 for everyone else, which the
// collaboration page treats as "no insights tab" rather than an error.
export const getCollaborationAnalytics = async (token: string) => {
	const response = await fetch(`${ADMIN_BASE}/analytics`, {
		headers: { Authorization: `Bearer ${token}` }
	});
	if (!response.ok) {
		throw new Error(`Request failed (${response.status})`);
	}
	return response.json();
};

export function collaborationSocket() {
	const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
	return new WebSocket(`${protocol}//${location.host}/admin-api/collaboration/ws`);
}

export function projectSocket(projectId: string) {
	const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
	return new WebSocket(`${protocol}//${location.host}/admin-api/collaboration/projects/${projectId}/ws`);
}
