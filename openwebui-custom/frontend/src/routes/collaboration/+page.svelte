<script lang="ts">
	/**
	 * CTC-ARCH Shared Projects.
	 *
	 * Premium UI over the existing collaboration V1/V2/V3 backend. Every request,
	 * WebSocket message type, reconnect timing, optimistic-concurrency `version`
	 * and RBAC check below is unchanged from the previous implementation — only
	 * the information architecture and presentation are new.
	 */
	import { onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { user } from '$lib/stores';
	import Markdown from '$lib/components/chat/Messages/Markdown.svelte';
	import {
		addMember, addReaction, archiveProject, cancelAiJob, collaborationSocket, createChat, createProject,
		deleteProjectFile, downloadProjectFile, getActivity, getCollaborationAnalytics, getProject,
		getReactions, getUnread, listFiles, listNotifications, listProjects, markChatRead, projectSocket,
		readNotification, removeMember, removeReaction, renameProject, retryAiJob, sendMessage, syncChat, transferOwnership,
		updateMember, uploadProjectFile
	} from '$lib/apis/collaboration';

	let projects: any[] = [];
	let project: any = null;
	let selectedChat: any = null;
	let messages: any[] = [];
	let presence: any[] = [];
	let projectPresence: any[] = [];
	let typing: any[] = [];
	let activity: any[] = [];
	let notifications: any[] = [];
	let unread: any = { chats: {}, projects: {}, notifications: 0 };
	let files: any[] = [];
	let reactions: Record<string, any[]> = {};
	let analytics: any = null;
	let loading = true;
	let sending = false;
	let projectName = '';
	let chatTitle = '';
	let memberEmail = '';
	let memberRole = 'editor';
	let prompt = '';
	let socket: WebSocket | null = null;
	let projectUpdates: WebSocket | null = null;
	let heartbeat: ReturnType<typeof setInterval> | null = null;
	let reconnect: ReturnType<typeof setTimeout> | null = null;
	let projectHeartbeat: ReturnType<typeof setInterval> | null = null;
	let projectReconnect: ReturnType<typeof setTimeout> | null = null;
	let messageList: HTMLDivElement;
	let lastSequence = 0;
	let lastSyncAt: string | undefined;
	let typingSentAt = 0;
	let typingStop: ReturnType<typeof setTimeout> | null = null;
	let selfId = '';

	/* ---- presentation-only state ---- */
	let tab: 'chats' | 'files' | 'members' | 'activity' | 'insights' = 'chats';
	let chatConnection: 'online' | 'reconnecting' = 'online';
	let showNotifications = false;
	let showProjectMenu = false;
	let showNewProject = false;
	let showNewChat = false;
	let showAddMember = false;
	let railOpen = false;
	let dialog: any = null;
	let fileDragOver = false;

	const REACTIONS = ['❤️', '✅', '👍', '👀'];

	const token = () => localStorage.token ?? '';
	const canWrite = () => ['owner', 'editor'].includes(project?.current_user_role);
	const isOwner = () => project?.current_user_role === 'owner';
	$: isAdmin = $user?.role === 'admin';
	$: archived = Boolean(project?.archived_at);
	$: chats = project?.chats ?? [];
	$: members = project?.members ?? [];

	/* ------------------------------------------------------------------ *
	 * Formatting helpers (display only)
	 * ------------------------------------------------------------------ */

	function initials(name: string) {
		const parts = `${name ?? ''}`.trim().split(/\s+/).filter(Boolean);
		if (!parts.length) return '?';
		return (parts[0][0] + (parts[1]?.[0] ?? '')).toUpperCase();
	}

	function relativeTime(value: string) {
		if (!value) return '';
		const then = new Date(value).getTime();
		if (Number.isNaN(then)) return '';
		const seconds = Math.round((Date.now() - then) / 1000);
		if (seconds < 60) return 'just now';
		const minutes = Math.round(seconds / 60);
		if (minutes < 60) return `${minutes}m ago`;
		const hours = Math.round(minutes / 60);
		if (hours < 24) return `${hours}h ago`;
		const days = Math.round(hours / 24);
		if (days < 7) return `${days}d ago`;
		return new Date(value).toLocaleDateString();
	}

	function exactTime(value: string) {
		return value ? new Date(value).toLocaleString() : '';
	}

	function fileSize(bytes: number) {
		if (!Number.isFinite(bytes)) return '';
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
	}

	/** Turn backend audit actions into employee-facing sentences. */
	function activitySentence(event: any) {
		const name = event.details?.name;
		const title = event.details?.title;
		switch (event.action) {
			case 'project.created':
				return `created the project${name ? ` ${name}` : ''}`;
			case 'project.renamed':
				return `renamed the project${name ? ` to ${name}` : ''}`;
			case 'project.archived':
				return 'archived the project';
			case 'project.restored':
				return 'restored the project';
			case 'project.ownership_transferred':
				return 'transferred ownership of the project';
			case 'chat.created':
				return `started the shared chat${title ? ` ${title}` : ''}`;
			case 'message.sent':
				return 'sent a message';
			case 'ai.requested':
				return 'asked CTC-ARCH AI for a response';
			case 'ai.retried':
				return 'retried an AI response';
			case 'ai.cancel_requested':
				return 'cancelled an AI response';
			case 'member.added':
				return `added ${event.details?.email ?? 'a member'}${event.details?.role ? ` as ${event.details.role}` : ''}`;
			case 'member.removed':
				return `removed ${event.details?.email ?? 'a member'}`;
			case 'member.role_changed':
				return `changed ${event.details?.email ?? 'a member'}'s access${event.details?.role ? ` to ${event.details.role}` : ''}`;
			case 'file.added':
				return `uploaded ${name ?? 'a file'}`;
			case 'file.removed':
				return `removed ${name ?? 'a file'}`;
			default:
				return event.action.replaceAll('.', ' ');
		}
	}

	function activityTone(action: string) {
		if (action.startsWith('ai.')) return 'accent';
		if (action.startsWith('project.') || action.startsWith('member.')) return 'gold';
		return 'default';
	}

	function notificationSentence(item: any) {
		return item.title;
	}

	/* ------------------------------------------------------------------ *
	 * Data + realtime (unchanged behaviour)
	 * ------------------------------------------------------------------ */

	function upsertMessage(message: any) {
		const index = messages.findIndex((item) => item.id === message.id);
		messages = index < 0 ? [...messages, message] : messages.map((item, i) => i === index ? { ...item, ...message } : item);
		messages = [...messages].sort((a, b) => a.sequence - b.sequence);
		lastSequence = Math.max(lastSequence, Number(message.sequence) || 0);
		tick().then(() => { if (messageList) messageList.scrollTop = messageList.scrollHeight; });
	}

	async function loadProjects() {
		projects = await listProjects(token());
		[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => []), getUnread(token()).catch(() => unread)]);
		if (!project && projects.length) await selectProject(projects[0]);
	}

	async function selectProject(item: any) {
		closeSocket(); closeProjectSocket(); selectedChat = null; messages = []; presence = []; projectPresence = []; activity = [];
		railOpen = false;
		project = await getProject(token(), item.id);
		activity = await getActivity(token(), item.id).catch(() => []);
		files = await listFiles(token(), item.id).catch(() => []);
		connectProjectSocket(item.id);
	}

	function connectProjectSocket(projectId: string) {
		projectUpdates = projectSocket(projectId);
		projectUpdates.onopen = () => projectUpdates?.send(JSON.stringify({ type: 'authenticate', token: token() }));
		projectUpdates.onmessage = async ({ data }) => {
			const event = JSON.parse(data);
			if (event.type === 'project.presence') projectPresence = event.users;
			if (event.type === 'file.added') files = [event.file, ...files.filter((item) => item.id !== event.file.id)];
			if (event.type === 'file.removed') files = files.filter((item) => item.id !== event.file_id);
			if (['chat.created', 'project.members_changed'].includes(event.type) && project?.id === projectId) {
				project = await getProject(token(), projectId).catch(() => project);
				projects = await listProjects(token()).catch(() => projects);
			}
			if (event.type === 'project.updated' && project?.id === projectId) {
				project = await getProject(token(), projectId).catch(() => project);
				projects = await listProjects(token()).catch(() => projects);
			}
			if (['project.members_changed', 'project.updated'].includes(event.type)) {
				[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => notifications), getUnread(token()).catch(() => unread)]);
			}
			if (event.type !== 'heartbeat_ack' && project?.id === projectId) activity = await getActivity(token(), projectId).catch(() => activity);
		};
		projectUpdates.onclose = () => {
			if (projectHeartbeat) clearInterval(projectHeartbeat); projectHeartbeat = null;
			if (project?.id === projectId) projectReconnect = setTimeout(() => connectProjectSocket(projectId), 1500);
		};
		projectHeartbeat = setInterval(() => {
			if (projectUpdates?.readyState === WebSocket.OPEN) projectUpdates.send(JSON.stringify({ type: 'heartbeat' }));
		}, 20000);
	}

	async function selectChat(chat: any) {
		closeSocket(); selectedChat = chat; presence = []; typing = []; messages = []; lastSequence = 0; lastSyncAt = undefined;
		tab = 'chats';
		await recoverChat(chat.id);
		connectSocket(chat.id);
		await tick(); if (messageList) messageList.scrollTop = messageList.scrollHeight;
	}

	async function recoverChat(chatId: string) {
		const result = await syncChat(token(), chatId, lastSequence, lastSyncAt);
		for (const message of result.messages) upsertMessage(message);
		await Promise.all(result.messages.map(async (message: any) => reactions[message.id] = await getReactions(token(), message.id).catch(() => reactions[message.id] ?? [])));
		reactions = { ...reactions };
		lastSequence = Math.max(lastSequence, Number(result.cursor.max_sequence) || 0);
		lastSyncAt = result.cursor.server_time;
		await markChatRead(token(), chatId).catch(() => undefined);
		unread = await getUnread(token()).catch(() => unread);
	}

	function connectSocket(chatId: string) {
		socket = collaborationSocket();
		socket.onopen = async () => {
			chatConnection = 'online';
			await recoverChat(chatId).catch(() => undefined);
			socket?.send(JSON.stringify({ type: 'authenticate', token: token() }));
		};
		socket.onmessage = async ({ data }) => {
			const event = JSON.parse(data);
			if (event.type === 'authenticated') { selfId = event.user.id; socket?.send(JSON.stringify({ type: 'join_chat', chat_id: chatId })); }
			if (event.type === 'message.created') {
				upsertMessage(event.message);
				await markChatRead(token(), chatId).catch(() => undefined);
				[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => notifications), getUnread(token()).catch(() => unread)]);
			}
			if (event.type === 'message.state') {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: event.content, status: event.status });
			}
			if (event.type === 'message.delta') {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: current.content + event.delta, status: 'streaming' });
			}
			if (['message.completed', 'message.failed', 'message.cancelled'].includes(event.type)) {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: event.content, status: event.type.replace('message.', '') });
			}
			if (event.type === 'presence') presence = event.users;
			if (event.type === 'typing') typing = event.users.filter((item: any) => item.user_id !== selfId);
			if (event.type === 'reaction.changed') getReactions(token(), event.message_id).then((value) => reactions = { ...reactions, [event.message_id]: value });
		};
		socket.onclose = () => {
			if (heartbeat) clearInterval(heartbeat); heartbeat = null;
			if (selectedChat?.id === chatId) { chatConnection = 'reconnecting'; reconnect = setTimeout(() => connectSocket(chatId), 1500); }
		};
		heartbeat = setInterval(() => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'heartbeat' })); }, 20000);
	}

	async function toggleReaction(message: any, emoji: string) {
		try {
			const mine = (reactions[message.id] ?? []).some((item) => item.user_id === selfId && item.emoji === emoji);
			if (mine) await removeReaction(token(), message.id, emoji); else await addReaction(token(), message.id, emoji);
			reactions = { ...reactions, [message.id]: await getReactions(token(), message.id) };
		} catch (error) { toast.error(`${error}`); }
	}

	function reactionCount(messageId: string, emoji: string) {
		return (reactions[messageId] ?? []).filter((item) => item.emoji === emoji).length;
	}

	function reactedByMe(messageId: string, emoji: string) {
		return (reactions[messageId] ?? []).some((item) => item.user_id === selfId && item.emoji === emoji);
	}

	async function uploadFiles(list: FileList | null) {
		if (!list?.length || !project) return;
		for (const file of Array.from(list)) {
			try { await uploadProjectFile(token(), project.id, file); }
			catch (error) { toast.error(`${error}`); }
		}
		files = await listFiles(token(), project.id).catch(() => files);
	}

	async function upload(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		await uploadFiles(input.files);
		input.value = '';
	}

	async function onFileDrop(event: DragEvent) {
		fileDragOver = false;
		if (!canWrite() || archived) return;
		await uploadFiles(event.dataTransfer?.files ?? null);
	}

	function removeFile(item: any) {
		dialog = {
			kind: 'confirm',
			title: 'Remove file',
			message: `${item.original_name} will be removed from this project for everyone.`,
			confirmLabel: 'Remove',
			danger: true,
			run: async () => {
				await deleteProjectFile(token(), item.id);
				files = files.filter((file) => file.id !== item.id);
			}
		};
	}

	function editProject() {
		dialog = {
			kind: 'input',
			title: 'Rename project',
			label: 'Project name',
			value: project.name,
			confirmLabel: 'Save',
			run: async (value: string) => {
				await renameProject(token(), project.id, value, project.version);
				await selectProject(project);
			}
		};
	}

	function toggleArchive() {
		const restoring = archived;
		dialog = {
			kind: 'confirm',
			title: restoring ? 'Restore project' : 'Archive project',
			message: restoring
				? 'Members will be able to post and upload again.'
				: 'The project becomes read-only for everyone. You can restore it at any time.',
			confirmLabel: restoring ? 'Restore' : 'Archive',
			run: async () => {
				await archiveProject(token(), project.id, project.version, restoring);
				await loadProjects();
				await selectProject(project);
			}
		};
	}

	function transfer() {
		const candidates = members.filter((member: any) => member.role !== 'owner');
		dialog = {
			kind: 'select',
			title: 'Transfer ownership',
			label: 'New owner',
			message: 'You keep access to the project, but the new owner takes over its settings.',
			options: candidates.map((member: any) => ({
				value: member.email,
				label: `${member.display_name || member.email} · ${member.email}`
			})),
			value: candidates[0]?.email ?? '',
			confirmLabel: 'Transfer',
			run: async (value: string) => {
				await transferOwnership(token(), project.id, value, project.version);
				await selectProject(project);
			}
		};
	}

	function confirmRemoveMember(member: any) {
		dialog = {
			kind: 'confirm',
			title: 'Remove member',
			message: `${member.display_name || member.email} will lose access to this project.`,
			confirmLabel: 'Remove',
			danger: true,
			run: async () => {
				await removeMember(token(), project.id, member.email);
				await selectProject(project);
			}
		};
	}

	async function runDialog(value?: string) {
		const current = dialog;
		if (!current) return;
		try {
			await current.run(value ?? current.value);
			dialog = null;
		} catch (error) {
			toast.error(`${error}`);
		}
	}

	async function openNotification(item: any) {
		showNotifications = false;
		if (!item.read_at) await readNotification(token(), item.id).catch(() => undefined);
		notifications = await listNotifications(token()); unread = await getUnread(token());
		if (item.project_id) { const target = projects.find((value) => value.id === item.project_id); if (target) await selectProject(target); }
		if (item.chat_id && project) { const chat = project.chats.find((value: any) => value.id === item.chat_id); if (chat) await selectChat(chat); }
	}

	function mentionParts(content: string) {
		const aliases = new Set((project?.members ?? []).flatMap((member: any) => [member.email.toLowerCase(), member.email.split('@')[0].toLowerCase(), member.display_name?.split(' ')[0]?.toLowerCase()].filter(Boolean)));
		return content.split(/(@[A-Za-z0-9._+\-@]+)/g).map((text) => ({ text, mention: text.startsWith('@') && aliases.has(text.slice(1).toLowerCase()) }));
	}

	function sendTyping() {
		if (!socket || socket.readyState !== WebSocket.OPEN || !canWrite()) return;
		const now = Date.now();
		if (now - typingSentAt > 1500) { socket.send(JSON.stringify({ type: 'typing', active: true })); typingSentAt = now; }
		if (typingStop) clearTimeout(typingStop);
		typingStop = setTimeout(() => socket?.readyState === WebSocket.OPEN && socket.send(JSON.stringify({ type: 'typing', active: false })), 2500);
	}

	function closeSocket() {
		if (reconnect) clearTimeout(reconnect); reconnect = null;
		if (heartbeat) clearInterval(heartbeat); heartbeat = null;
		if (typingStop) clearTimeout(typingStop); typingStop = null;
		if (socket) { socket.onclose = null; socket.close(); } socket = null;
		chatConnection = 'online';
	}

	function closeProjectSocket() {
		if (projectReconnect) clearTimeout(projectReconnect); projectReconnect = null;
		if (projectHeartbeat) clearInterval(projectHeartbeat); projectHeartbeat = null;
		if (projectUpdates) { projectUpdates.onclose = null; projectUpdates.close(); }
		projectUpdates = null;
	}

	async function submitProject() {
		if (!projectName.trim()) return;
		try {
			const created = await createProject(token(), projectName);
			projectName = ''; showNewProject = false;
			await loadProjects(); await selectProject(created);
		} catch (error) { toast.error(`${error}`); }
	}

	async function submitChat() {
		if (!chatTitle.trim() || !project) return;
		try {
			const chat = await createChat(token(), project.id, chatTitle);
			chatTitle = ''; showNewChat = false;
			await selectProject(project); await selectChat(chat);
		} catch (error) { toast.error(`${error}`); }
	}

	async function submitMember() {
		if (!memberEmail.trim() || !project) return;
		try {
			await addMember(token(), project.id, { email: memberEmail, role: memberRole });
			memberEmail = ''; showAddMember = false;
			await selectProject(project);
		} catch (error) { toast.error(`${error}`); }
	}

	async function changeRole(member: any, role: string) {
		try { await updateMember(token(), project.id, member.email, role, member.version); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function submitMessage() {
		const content = prompt.trim(); if (!content || !selectedChat || sending) return;
		prompt = ''; sending = true;
		try {
			if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'typing', active: false }));
			const result = await sendMessage(token(), selectedChat.id, content);
			upsertMessage(result.message); if (result.assistant_message) upsertMessage({ ...result.assistant_message, ai_job_id: result.ai_job_id });
		} catch (error) { prompt = content; toast.error(`${error}`); }
		finally { sending = false; }
	}

	function composerKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			submitMessage();
		}
	}

	/** Grow the composer with its content, up to the CSS max-height. */
	function autosize(event: Event) {
		const element = event.currentTarget as HTMLTextAreaElement;
		element.style.height = 'auto';
		element.style.height = `${element.scrollHeight}px`;
	}

	$: if (!prompt && typeof document !== 'undefined') {
		const element = document.getElementById('ctc-shared-composer') as HTMLTextAreaElement | null;
		if (element) element.style.height = 'auto';
	}

	async function controlAi(message: any) {
		if (!message.ai_job_id) return;
		try {
			if (['pending', 'streaming'].includes(message.status)) await cancelAiJob(token(), message.ai_job_id);
			else await retryAiJob(token(), message.ai_job_id);
			await recoverChat(selectedChat.id);
		} catch (error) { toast.error(`${error}`); }
	}

	async function openTab(next: typeof tab) {
		tab = next;
		if (next === 'activity' && project) activity = await getActivity(token(), project.id).catch(() => activity);
		if (next === 'insights' && isAdmin && !analytics) analytics = await getCollaborationAnalytics(token()).catch(() => null);
	}

	function closeOverlays() {
		showNotifications = false;
		showProjectMenu = false;
	}

	onMount(() => {
		loadProjects().catch((error) => toast.error(`${error}`)).finally(() => loading = false);
		return () => { closeSocket(); closeProjectSocket(); };
	});
</script>

<svelte:head><title>Shared Projects · CTC-ARCH AI</title></svelte:head>
<svelte:window on:keydown={(e) => { if (e.key === 'Escape') { closeOverlays(); dialog = null; } }} />

<div class="ctc-collab">
	<!-- ================= Top bar ================= -->
	<header class="ctc-collab-topbar">
		<div class="flex min-w-0 items-center gap-2">
			<button
				class="ctc-btn ctc-btn-ghost lg:hidden"
				aria-label="Show projects"
				on:click={() => (railOpen = !railOpen)}
			>
				<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
					<path stroke-linecap="round" d="M3.75 6.75h16.5M3.75 12h16.5M3.75 17.25h16.5" />
				</svg>
			</button>
			<div class="min-w-0">
				<div class="ctc-eyebrow">Collaboration</div>
				<h1 class="ctc-collab-title truncate">Shared Projects</h1>
			</div>
		</div>

		<div class="relative flex items-center gap-2">
			{#if selectedChat}
				<span class="ctc-connection hidden sm:inline-flex" data-state={chatConnection}>
					<span class="ctc-connection-dot"></span>
					{chatConnection === 'online' ? 'Live' : 'Reconnecting…'}
				</span>
			{/if}

			<button
				class="ctc-btn ctc-btn-ghost relative"
				aria-label="Notifications"
				aria-expanded={showNotifications}
				on:click={() => { showNotifications = !showNotifications; showProjectMenu = false; }}
			>
				<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
					<path stroke-linecap="round" stroke-linejoin="round" d="M14.857 17.082a24 24 0 0 0 5.454-1.31A8.97 8.97 0 0 1 18 9.75V9A6 6 0 0 0 6 9v.75a8.97 8.97 0 0 1-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24 24 0 0 1-5.714 0m5.714 0a3 3 0 1 1-5.714 0" />
				</svg>
				{#if unread.notifications}
					<span class="ctc-count ctc-count-alert absolute -right-0.5 -top-0.5">{unread.notifications}</span>
				{/if}
			</button>

			{#if showNotifications || showProjectMenu}
				<!-- Click-away layer for the header and project dropdowns. -->
				<div
					class="fixed inset-0 z-20"
					role="presentation"
					on:click={closeOverlays}
				></div>
			{/if}

			{#if showNotifications}
				<div class="ctc-notifications ctc-pop absolute right-0 top-full z-30 mt-2" role="menu">
					<div class="px-3 pb-2 pt-1.5 ctc-eyebrow">Notifications</div>
					{#if notifications.length}
						{#each notifications as item (item.id)}
							<button
								class="ctc-notification"
								data-unread={!item.read_at}
								on:click={() => openNotification(item)}
							>
								<div class="ctc-notification-title">{notificationSentence(item)}</div>
								<div class="ctc-notification-time" title={exactTime(item.created_at)}>
									{relativeTime(item.created_at)}
								</div>
							</button>
						{/each}
					{:else}
						<div class="px-3 py-6 text-center text-[13px] text-gray-500 dark:text-gray-400">
							You are all caught up.
						</div>
					{/if}
				</div>
			{/if}
		</div>
	</header>

	{#if loading}
		<!-- ================= Loading ================= -->
		<div class="ctc-collab-body">
			<aside class="ctc-collab-rail hidden lg:flex">
				<div class="ctc-rail-head"><div class="ctc-skeleton h-4 w-24"></div></div>
				<div class="ctc-rail-scroll space-y-2">
					{#each Array(5) as _}
						<div class="ctc-skeleton h-12 w-full"></div>
					{/each}
				</div>
			</aside>
			<div class="flex flex-col gap-4 p-6">
				<div class="ctc-skeleton h-7 w-56"></div>
				<div class="ctc-skeleton h-4 w-80"></div>
				<div class="ctc-skeleton h-40 w-full"></div>
			</div>
		</div>
	{:else}
		<div class="ctc-collab-body">
			<!-- ================= Project rail ================= -->
			<aside class="ctc-collab-rail {railOpen ? 'flex' : 'hidden lg:flex'}">
				<div class="ctc-rail-head">
					<span class="ctc-eyebrow">Projects</span>
					<button class="ctc-btn ctc-btn-ghost" on:click={() => (showNewProject = !showNewProject)}>
						<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
							<path stroke-linecap="round" d="M12 5v14M5 12h14" />
						</svg>
						New
					</button>
				</div>

				{#if showNewProject}
					<form class="px-3 pb-3" on:submit|preventDefault={submitProject}>
						<label class="ctc-label" for="new-project-name">Project name</label>
						<input
							id="new-project-name"
							class="ctc-field"
							bind:value={projectName}
							placeholder="e.g. Marina Tower — Fit-out"
						/>
						<div class="mt-2 flex gap-2">
							<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!projectName.trim()}>
								Create project
							</button>
							<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showNewProject = false)}>
								Cancel
							</button>
						</div>
					</form>
				{/if}

				<div class="ctc-rail-scroll">
					{#if projects.length}
						{#each projects as item (item.id)}
							<button
								class="ctc-project"
								data-active={project?.id === item.id}
								on:click={() => selectProject(item)}
							>
								<div class="flex items-start justify-between gap-2">
									<span class="ctc-project-name truncate">{item.name}</span>
									{#if unread.projects[item.id]}
										<span class="ctc-count mt-0.5">{unread.projects[item.id]}</span>
									{/if}
								</div>
								<div class="ctc-project-meta">
									<span class="capitalize">{item.current_user_role}</span>
									<span class="ctc-project-meta-dot"></span>
									<span title={exactTime(item.updated_at)}>{relativeTime(item.updated_at)}</span>
									{#if item.archived_at}
										<span class="ctc-project-meta-dot"></span>
										<span>Archived</span>
									{/if}
								</div>
							</button>
						{/each}
					{:else}
						<div class="ctc-empty ctc-empty-compact">
							<div class="ctc-empty-title">No projects yet</div>
							<p class="ctc-empty-text">Create a shared project to work with colleagues.</p>
						</div>
					{/if}
				</div>
			</aside>

			<!-- ================= Project workspace ================= -->
			<section class="flex min-h-0 min-w-0 flex-col">
				{#if !project}
					<div class="ctc-empty">
						<div class="ctc-empty-icon">
							<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
								<path stroke-linecap="round" stroke-linejoin="round" d="M3.75 9.75h16.5M3.75 6.75A1.5 1.5 0 0 1 5.25 5.25h4.19a1.5 1.5 0 0 1 1.06.44l1.06 1.06h7.19a1.5 1.5 0 0 1 1.5 1.5v9.75a1.5 1.5 0 0 1-1.5 1.5H5.25a1.5 1.5 0 0 1-1.5-1.5Z" />
							</svg>
						</div>
						<div class="ctc-empty-title">No shared project selected</div>
						<p class="ctc-empty-text">
							Shared projects give your team one place for chats, files and decisions —
							with owner, editor and viewer access.
						</p>
					</div>
				{:else}
					<!-- Project header -->
					<div class="ctc-project-header">
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0">
								<div class="flex flex-wrap items-center gap-2">
									<h2 class="ctc-project-heading truncate">{project.name}</h2>
									<span class="ctc-badge capitalize">{project.current_user_role}</span>
									{#if archived}
										<span class="ctc-badge ctc-badge-gold">Archived</span>
									{/if}
								</div>
								<p class="mt-1 text-[12px] text-gray-500 dark:text-gray-400">
									{members.length}
									{members.length === 1 ? 'member' : 'members'} ·
									{chats.length}
									{chats.length === 1 ? 'shared chat' : 'shared chats'} ·
									updated <span title={exactTime(project.updated_at)}>{relativeTime(project.updated_at)}</span>
								</p>
							</div>

							<div class="flex items-center gap-3">
								{#if projectPresence.length}
									<div class="flex -space-x-2" aria-label={`${projectPresence.length} viewing this project`}>
										{#each projectPresence.slice(0, 5) as person}
											<span class="ctc-avatar ctc-avatar-online" title={`${person.name} is viewing this project`}>
												{initials(person.name)}
											</span>
										{/each}
										{#if projectPresence.length > 5}
											<span class="ctc-avatar" title="More viewers">+{projectPresence.length - 5}</span>
										{/if}
									</div>
								{/if}

								{#if isOwner()}
									<div class="relative">
										<button
											class="ctc-btn ctc-btn-secondary"
											aria-label="Project actions"
											aria-expanded={showProjectMenu}
											on:click={() => { showProjectMenu = !showProjectMenu; showNotifications = false; }}
										>
											Manage
											<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
												<path stroke-linecap="round" stroke-linejoin="round" d="m6 9 6 6 6-6" />
											</svg>
										</button>
										{#if showProjectMenu}
											<div class="ctc-card ctc-pop absolute right-0 z-30 mt-1.5 w-56 p-1 shadow-lg" role="menu">
												<button class="ctc-btn ctc-btn-ghost ctc-menu-item" on:click={() => { showProjectMenu = false; editProject(); }}>
													Rename project
												</button>
												<button class="ctc-btn ctc-btn-ghost ctc-menu-item" on:click={() => { showProjectMenu = false; transfer(); }} disabled={members.length < 2}>
													Transfer ownership
												</button>
												<hr class="ctc-divider my-1" />
												<button class="ctc-btn ctc-btn-ghost ctc-menu-item" on:click={() => { showProjectMenu = false; toggleArchive(); }}>
													{archived ? 'Restore project' : 'Archive project'}
												</button>
											</div>
										{/if}
									</div>
								{/if}
							</div>
						</div>

						{#if archived}
							<div class="ctc-alert ctc-alert-warning mt-3">
								<span>
									This project is archived and read-only.
									{isOwner() ? 'Restore it from Manage to continue working.' : 'Ask the owner to restore it.'}
								</span>
							</div>
						{:else if !canWrite()}
							<div class="ctc-alert mt-3">
								<span>You have viewer access. You can read everything here but cannot post or upload.</span>
							</div>
						{/if}

						<!-- Project navigation -->
						<div class="ctc-tabs" role="tablist" aria-label="Project sections">
							<button class="ctc-tab" role="tab" aria-selected={tab === 'chats'} on:click={() => openTab('chats')}>
								Chats <span class="ctc-tab-count">{chats.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'files'} on:click={() => openTab('files')}>
								Files <span class="ctc-tab-count">{files.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'members'} on:click={() => openTab('members')}>
								Members <span class="ctc-tab-count">{members.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'activity'} on:click={() => openTab('activity')}>
								Activity
							</button>
							{#if isAdmin}
								<button class="ctc-tab" role="tab" aria-selected={tab === 'insights'} on:click={() => openTab('insights')}>
									Insights
								</button>
							{/if}
						</div>
					</div>

					<!-- ================= Chats ================= -->
					{#if tab === 'chats'}
						{#if selectedChat}
							<div class="flex items-center justify-between gap-3 border-b border-gray-100 px-5 py-2.5 dark:border-gray-850">
								<div class="flex min-w-0 items-center gap-2">
									<button class="ctc-btn ctc-btn-ghost" on:click={() => { closeSocket(); selectedChat = null; }}>
										<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
											<path stroke-linecap="round" stroke-linejoin="round" d="M15 6l-6 6 6 6" />
										</svg>
										All chats
									</button>
									<span class="truncate text-[14px] font-semibold">{selectedChat.title}</span>
								</div>
								<div class="flex items-center gap-3">
									<span class="ctc-connection sm:hidden" data-state={chatConnection}>
										<span class="ctc-connection-dot"></span>
									</span>
									<div class="flex -space-x-2" aria-label={`${presence.length} people in this chat`}>
										{#each presence.slice(0, 5) as person}
											<span class="ctc-avatar ctc-avatar-online" title={`${person.name} is online`}>
												{initials(person.name)}
											</span>
										{/each}
									</div>
								</div>
							</div>

							<div bind:this={messageList} class="min-h-0 flex-1 overflow-y-auto px-5 py-5">
								<div class="mx-auto flex max-w-3xl flex-col gap-4">
									{#if !messages.length}
										<div class="ctc-empty">
											<div class="ctc-empty-title">No messages yet</div>
											<p class="ctc-empty-text">
												Everyone in this project sees the same messages, in the same order.
											</p>
										</div>
									{/if}

									{#each messages as message (message.id)}
										<article class="ctc-msg">
											{#if message.role === 'assistant'}
												<span class="ctc-avatar" style="background: var(--ctc-accent);" title="CTC-ARCH AI">AI</span>
											{:else}
												<span class="ctc-avatar" title={message.sender_email ?? message.sender_name}>
													{initials(message.sender_name)}
												</span>
											{/if}

											<div class="ctc-msg-body">
												<div class="ctc-msg-head">
													<span class="ctc-msg-author">
														{message.role === 'assistant' ? 'CTC-ARCH AI' : message.sender_name}
													</span>
													<span class="ctc-msg-time" title={exactTime(message.created_at)}>
														{relativeTime(message.created_at)}
													</span>
													{#if message.role === 'assistant' && message.status === 'streaming'}
														<span class="ctc-typing">
															<span class="ctc-typing-dots"><span></span><span></span><span></span></span>
															Generating
														</span>
													{:else if message.role === 'assistant' && message.status === 'failed'}
														<span class="ctc-badge" style="color: var(--ctc-danger);">Failed</span>
													{:else if message.role === 'assistant' && message.status === 'cancelled'}
														<span class="ctc-badge">Cancelled</span>
													{/if}
												</div>

												{#if message.role === 'assistant'}
													{#if message.status === 'pending' && !message.content}
														<div class="flex flex-col gap-1.5 py-1">
															<div class="ctc-skeleton h-3 w-4/5"></div>
															<div class="ctc-skeleton h-3 w-3/5"></div>
														</div>
													{:else}
														<div class="markdown-prose">
															<Markdown id={message.id} content={message.content || ''} />
														</div>
													{/if}
												{:else}
													<div class="ctc-msg-text">
														{#each mentionParts(message.content) as part}
															{#if part.mention}
																<span class="ctc-mention">{part.text}</span>
															{:else}{part.text}{/if}
														{/each}
													</div>
												{/if}

												<div class="ctc-reactions">
													{#each REACTIONS as emoji}
														{@const count = reactionCount(message.id, emoji)}
														<button
															class="ctc-reaction"
															data-mine={reactedByMe(message.id, emoji)}
															data-empty={count === 0}
															aria-label={`React ${emoji}`}
															on:click={() => toggleReaction(message, emoji)}
														>
															<span aria-hidden="true">{emoji}</span>
															{#if count}<span>{count}</span>{/if}
														</button>
													{/each}
												</div>

												{#if message.role === 'assistant' && message.ai_job_id && canWrite() && ['pending', 'streaming', 'failed', 'cancelled'].includes(message.status)}
													<button class="ctc-btn ctc-btn-link mt-1" on:click={() => controlAi(message)}>
														{['pending', 'streaming'].includes(message.status) ? 'Cancel generation' : 'Retry generation'}
													</button>
												{/if}
											</div>
										</article>
									{/each}
								</div>
							</div>

							<div class="border-t border-gray-100 px-5 py-3 dark:border-gray-850">
								<div class="mx-auto max-w-3xl">
									<div class="mb-1.5 h-4">
										{#if typing.length}
											<span class="ctc-typing">
												<span class="ctc-typing-dots"><span></span><span></span><span></span></span>
												{typing.map((person) => person.name).join(', ')}
												{typing.length === 1 ? 'is' : 'are'} typing
											</span>
										{/if}
									</div>

									{#if canWrite() && !archived}
										<form class="ctc-composer" on:submit|preventDefault={submitMessage}>
											<textarea
												id="ctc-shared-composer"
												rows="1"
												bind:value={prompt}
												on:input={sendTyping}
												on:input={autosize}
												on:keydown={composerKeydown}
												placeholder="Message the shared chat — use @name to mention a colleague"
												aria-label="Shared chat message"
											></textarea>
											<button class="ctc-send" type="submit" disabled={sending || !prompt.trim()} aria-label="Send message">
												<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
													<path stroke-linecap="round" stroke-linejoin="round" d="M12 19V5m0 0-6 6m6-6 6 6" />
												</svg>
											</button>
										</form>
										<p class="mt-1.5 text-[11px] text-gray-400 dark:text-gray-600">
											Enter to send · Shift + Enter for a new line
										</p>
									{:else}
										<div class="ctc-alert">
											<span>
												{archived
													? 'This project is archived, so the chat is read-only.'
													: 'Viewers can read this chat but cannot send messages.'}
											</span>
										</div>
									{/if}
								</div>
							</div>
						{:else}
							<div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
								<div class="mx-auto max-w-3xl">
									{#if canWrite() && !archived}
										<div class="mb-4 flex justify-end">
											<button class="ctc-btn ctc-btn-primary" on:click={() => (showNewChat = !showNewChat)}>
												New shared chat
											</button>
										</div>
										{#if showNewChat}
											<form class="ctc-panel mb-4 p-4" on:submit|preventDefault={submitChat}>
												<label class="ctc-label" for="new-chat-title">Chat title</label>
												<input
													id="new-chat-title"
													class="ctc-field"
													bind:value={chatTitle}
													placeholder="e.g. BOQ review — Level 3"
												/>
												<div class="mt-3 flex gap-2">
													<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!chatTitle.trim()}>
														Create chat
													</button>
													<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showNewChat = false)}>
														Cancel
													</button>
												</div>
											</form>
										{/if}
									{/if}

									{#if chats.length}
										<div class="ctc-panel px-4">
											{#each chats as chat (chat.id)}
												<button class="ctc-row w-full text-start" on:click={() => selectChat(chat)}>
													<span class="ctc-avatar" style="background: var(--ctc-surface-sunken); color: var(--ctc-text-muted);">
														<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
															<path stroke-linecap="round" stroke-linejoin="round" d="M8 10h8M8 14h5m-6.5 6L4 21V6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v8a2.5 2.5 0 0 1-2.5 2.5H8.2Z" />
														</svg>
													</span>
													<span class="min-w-0 flex-1">
														<span class="ctc-row-title block truncate">{chat.title}</span>
														<span class="ctc-row-meta block" title={exactTime(chat.updated_at)}>
															Updated {relativeTime(chat.updated_at)}
														</span>
													</span>
													{#if unread.chats[chat.id]}
														<span class="ctc-count">{unread.chats[chat.id]}</span>
													{/if}
												</button>
											{/each}
										</div>
									{:else}
										<div class="ctc-empty">
											<div class="ctc-empty-icon">
												<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
													<path stroke-linecap="round" stroke-linejoin="round" d="M8 10h8M8 14h5m-6.5 6L4 21V6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v8a2.5 2.5 0 0 1-2.5 2.5H8.2Z" />
												</svg>
											</div>
											<div class="ctc-empty-title">No shared chats yet</div>
											<p class="ctc-empty-text">
												Start a shared chat so the whole project team sees the same conversation
												and the same AI answers.
											</p>
										</div>
									{/if}
								</div>
							</div>
						{/if}

					<!-- ================= Files ================= -->
					{:else if tab === 'files'}
						<div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
							<div
								class="mx-auto max-w-3xl"
								role="region"
								aria-label="Project files"
								on:dragover|preventDefault={() => (fileDragOver = true)}
								on:dragleave={() => (fileDragOver = false)}
								on:drop|preventDefault={onFileDrop}
							>
								{#if canWrite() && !archived}
									<label
										class="mb-4 flex cursor-pointer flex-col items-center justify-center rounded-[var(--ctc-radius-lg)] border border-dashed p-6 text-center transition"
										style="border-color: {fileDragOver ? 'var(--ctc-accent)' : 'var(--ctc-line-strong)'}; background: {fileDragOver ? 'var(--ctc-accent-tint)' : 'transparent'}"
									>
										<svg class="size-5 text-gray-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
											<path stroke-linecap="round" stroke-linejoin="round" d="M12 16.5V4.5m0 0L7.5 9M12 4.5 16.5 9M4.5 16.5v1.75A2.25 2.25 0 0 0 6.75 20.5h10.5a2.25 2.25 0 0 0 2.25-2.25V16.5" />
										</svg>
										<span class="mt-2 text-[13px] font-medium">Drop a file here, or browse</span>
										<span class="mt-0.5 text-[12px] text-gray-500 dark:text-gray-400">
											Files are shared with every member of this project. Up to 25 MB.
										</span>
										<input class="hidden" type="file" multiple on:change={upload} />
									</label>
								{/if}

								{#if files.length}
									<div class="ctc-panel px-4">
										{#each files as item (item.id)}
											<div class="ctc-row">
												<span class="ctc-avatar" style="background: var(--ctc-surface-sunken); color: var(--ctc-text-muted);">
													<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
														<path stroke-linecap="round" stroke-linejoin="round" d="M14 3.5v4a1 1 0 0 0 1 1h4M6 3.5h8L19.5 9v10.5a1.5 1.5 0 0 1-1.5 1.5H6a1.5 1.5 0 0 1-1.5-1.5V5A1.5 1.5 0 0 1 6 3.5Z" />
													</svg>
												</span>
												<div class="min-w-0 flex-1">
													<div class="ctc-row-title truncate">{item.original_name}</div>
													<div class="ctc-row-meta">
														{item.uploaded_by_name ?? 'Unknown'} ·
														<span title={exactTime(item.created_at)}>{relativeTime(item.created_at)}</span>
														{#if item.size_bytes} · {fileSize(item.size_bytes)}{/if}
													</div>
												</div>
												<div class="ctc-row-actions">
													<button
														class="ctc-btn ctc-btn-ghost"
														on:click={() => downloadProjectFile(token(), item).catch((error) => toast.error(`${error}`))}
													>
														Download
													</button>
													{#if canWrite() && !archived}
														<button class="ctc-btn ctc-btn-danger" on:click={() => removeFile(item)}>Remove</button>
													{/if}
												</div>
											</div>
										{/each}
									</div>
								{:else}
									<div class="ctc-empty">
										<div class="ctc-empty-icon">
											<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
												<path stroke-linecap="round" stroke-linejoin="round" d="M14 3.5v4a1 1 0 0 0 1 1h4M6 3.5h8L19.5 9v10.5a1.5 1.5 0 0 1-1.5 1.5H6a1.5 1.5 0 0 1-1.5-1.5V5A1.5 1.5 0 0 1 6 3.5Z" />
											</svg>
										</div>
										<div class="ctc-empty-title">No project files</div>
										<p class="ctc-empty-text">
											Drawings, specifications and reports uploaded here stay inside this project.
										</p>
									</div>
								{/if}
							</div>
						</div>

					<!-- ================= Members ================= -->
					{:else if tab === 'members'}
						<div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
							<div class="mx-auto max-w-3xl">
								{#if isOwner() && !archived}
									<div class="mb-4 flex justify-end">
										<button class="ctc-btn ctc-btn-primary" on:click={() => (showAddMember = !showAddMember)}>
											Add member
										</button>
									</div>
									{#if showAddMember}
										<form class="ctc-panel mb-4 p-4" on:submit|preventDefault={submitMember}>
											<div class="grid gap-3 sm:grid-cols-[minmax(0,1fr)_140px]">
												<div>
													<label class="ctc-label" for="member-email">Work email</label>
													<input
														id="member-email"
														class="ctc-field"
														type="email"
														bind:value={memberEmail}
														placeholder="colleague@ctc-arch.com"
													/>
												</div>
												<div>
													<label class="ctc-label" for="member-role">Access</label>
													<select id="member-role" class="ctc-field" bind:value={memberRole}>
														<option value="editor">Editor</option>
														<option value="viewer">Viewer</option>
													</select>
												</div>
											</div>
											<p class="mt-2 text-[12px] text-gray-500 dark:text-gray-400">
												Editors can post and upload. Viewers can read everything.
											</p>
											<div class="mt-3 flex gap-2">
												<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!memberEmail.trim()}>
													Add member
												</button>
												<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showAddMember = false)}>
													Cancel
												</button>
											</div>
										</form>
									{/if}
								{/if}

								<div class="ctc-panel px-4">
									{#each members as member (member.email)}
										<div class="ctc-row">
											<span class="ctc-avatar">{initials(member.display_name || member.email)}</span>
											<div class="min-w-0 flex-1">
												<div class="ctc-row-title truncate">{member.display_name || member.email}</div>
												<div class="ctc-row-meta truncate">{member.email}</div>
											</div>
											{#if isOwner() && member.role !== 'owner' && !archived}
												<select
													class="ctc-field ctc-field-inline"
													value={member.role}
													aria-label={`Access for ${member.email}`}
													on:change={(e) => changeRole(member, e.currentTarget.value)}
												>
													<option value="editor">Editor</option>
													<option value="viewer">Viewer</option>
												</select>
												<div class="ctc-row-actions">
													<button class="ctc-btn ctc-btn-danger" on:click={() => confirmRemoveMember(member)}>
														Remove
													</button>
												</div>
											{:else}
												<span class="ctc-badge capitalize">{member.role}</span>
											{/if}
										</div>
									{/each}
								</div>
							</div>
						</div>

					<!-- ================= Activity ================= -->
					{:else if tab === 'activity'}
						<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5">
							<div class="mx-auto max-w-3xl">
								{#if activity.length}
									<div class="ctc-timeline">
										{#each activity as event (event.id)}
											<div class="ctc-timeline-item" data-tone={activityTone(event.action)}>
												<div class="ctc-timeline-text">
													<span class="font-semibold">{event.actor_name}</span>
													{activitySentence(event)}
												</div>
												<div class="ctc-timeline-time" title={exactTime(event.created_at)}>
													{relativeTime(event.created_at)}
												</div>
											</div>
										{/each}
									</div>
								{:else}
									<div class="ctc-empty">
										<div class="ctc-empty-title">No activity yet</div>
										<p class="ctc-empty-text">
											Project changes, messages and AI requests will appear here.
										</p>
									</div>
								{/if}
							</div>
						</div>

					<!-- ================= Insights (administrators) ================= -->
					{:else if tab === 'insights'}
						<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5">
							<div class="mx-auto max-w-3xl">
								{#if analytics}
									<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
										<div class="ctc-stat">
											<div class="ctc-stat-label">Active projects</div>
											<div class="ctc-stat-value">{analytics.totals?.active_projects ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Archived projects</div>
											<div class="ctc-stat-value">{analytics.totals?.archived_projects ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Memberships</div>
											<div class="ctc-stat-value">{analytics.totals?.memberships ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Shared chats</div>
											<div class="ctc-stat-value">{analytics.totals?.shared_chats ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Shared messages</div>
											<div class="ctc-stat-value">{analytics.totals?.shared_messages ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">AI requests</div>
											<div class="ctc-stat-value">{analytics.totals?.ai_requests ?? 0}</div>
										</div>
									</div>

									{#if analytics.ai_by_employee?.length}
										<h3 class="ctc-eyebrow mt-6 mb-2">AI requests by employee</h3>
										<div class="ctc-panel px-4">
											{#each analytics.ai_by_employee as row}
												<div class="ctc-row">
													<span class="ctc-avatar">{initials(row.name)}</span>
													<div class="min-w-0 flex-1">
														<div class="ctc-row-title truncate">{row.name ?? 'Unknown'}</div>
													</div>
													<span class="text-[13px] font-semibold tabular-nums">{row.ai_requests}</span>
												</div>
											{/each}
										</div>
									{/if}

									{#if analytics.cost_note}
										<div class="ctc-alert mt-4">
											<span>{analytics.cost_note}</span>
										</div>
									{/if}
								{:else}
									<div class="ctc-empty">
										<div class="ctc-empty-title">Insights unavailable</div>
										<p class="ctc-empty-text">
											Collaboration insights need an administrator session. Try again from the
											Admin Dashboard if this keeps happening.
										</p>
									</div>
								{/if}
							</div>
						</div>
					{/if}
				{/if}
			</section>
		</div>
	{/if}

	<!-- ================= Dialog ================= -->
	{#if dialog}
		<div
			class="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4"
			role="presentation"
			on:click|self={() => (dialog = null)}
		>
			<div class="ctc-card ctc-pop w-full max-w-sm p-5 shadow-lg" role="dialog" aria-modal="true" aria-label={dialog.title}>
				<h2 class="text-[15px] font-semibold">{dialog.title}</h2>
				{#if dialog.message}
					<p class="mt-1.5 text-[13px] leading-relaxed text-gray-500 dark:text-gray-400">{dialog.message}</p>
				{/if}

				{#if dialog.kind === 'input'}
					<label class="ctc-label mt-4" for="dialog-input">{dialog.label}</label>
					<!-- svelte-ignore a11y-autofocus -->
					<input id="dialog-input" class="ctc-field" bind:value={dialog.value} autofocus />
				{:else if dialog.kind === 'select'}
					<label class="ctc-label mt-4" for="dialog-select">{dialog.label}</label>
					<select id="dialog-select" class="ctc-field" bind:value={dialog.value}>
						{#each dialog.options as option}
							<option value={option.value}>{option.label}</option>
						{/each}
					</select>
				{/if}

				<div class="mt-5 flex justify-end gap-2">
					<button class="ctc-btn ctc-btn-secondary" on:click={() => (dialog = null)}>Cancel</button>
					<button
						class="ctc-btn {dialog.danger ? 'ctc-btn-danger-solid' : 'ctc-btn-primary'}"
						disabled={dialog.kind !== 'confirm' && !dialog.value}
						on:click={() => runDialog()}
					>
						{dialog.confirmLabel}
					</button>
				</div>
			</div>
		</div>
	{/if}
</div>
